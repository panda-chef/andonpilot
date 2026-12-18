"""SP-01: measure a reproducible evidence-pack path (5 local HTTP sources + one LLM call).

This is a local synthetic benchmark, not a production SLO. Source delays are fixed
per endpoint to make the network profile comparable between runs. The LLM receives
already-computed facts and must only summarize them as schema-validated JSON.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, ValidationError

ROOT = Path(__file__).resolve().parents[1]
ENDPOINT = "https://api.deepseek.com/chat/completions"
TZ = timezone(timedelta(hours=8))

FIXTURES: dict[str, dict[str, Any]] = {
    "/mes/station-status": {
        "source": "MES",
        "line_id": "L1",
        "station_id": "S03",
        "material_id": "MAT-001",
        "work_order": "WO-20261218-001",
        "demand_qty": 1200,
        "uom": "件",
        "source_updated_at": "2026-12-18T08:29:00+08:00",
    },
    "/les/line-side-stock": {
        "source": "LES",
        "line_id": "L1",
        "station_id": "S03",
        "material_id": "MAT-001",
        "on_hand_qty": 140,
        "blocked_qty": 0,
        "reserved_qty": 20,
        "quality_status": "released",
        "uom": "件",
        "source_updated_at": "2026-12-18T08:30:00+08:00",
    },
    "/wms/stock": {
        "source": "WMS",
        "warehouse_id": "WH-01",
        "material_id": "MAT-001",
        "on_hand_qty": 680,
        "reserved_qty": 100,
        "blocked_qty": 0,
        "safety_stock": 200,
        "uom": "件",
        "source_updated_at": "2026-12-18T08:27:00+08:00",
    },
    "/tms/shipment": {
        "source": "TMS",
        "shipment_id": "SHP-20261218-042",
        "material_id": "MAT-001",
        "qty": 300,
        "uom": "件",
        "eta": "2026-12-18T10:15:00+08:00",
        "status": "in_transit",
        "source_updated_at": "2026-12-18T08:20:00+08:00",
    },
    "/erp/bom-and-parameters": {
        "source": "ERP",
        "material_id": "MAT-001",
        "bom_version": "BOM-3.2",
        "safety_stock": 200,
        "moq": 50,
        "uom": "件",
        "source_updated_at": "2026-12-18T08:00:00+08:00",
    },
}
SOURCE_DELAY_MS = {"/mes/station-status": 80, "/les/line-side-stock": 20,
                   "/wms/stock": 60, "/tms/shipment": 80,
                   "/erp/bom-and-parameters": 40}


class EvidenceBrief(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    line_id: str
    station_id: str
    material_id: str
    usable_line_side_qty: int
    net_shortage_qty: int
    risk_level: Literal["high", "medium", "low", "unknown"]
    summary: str
    unknowns: list[str]


SYSTEM_PROMPT = """你是 AndonPilot 的证据摘要器。证据包给出了已由确定性引擎算好的事实。
只根据证据包生成摘要，不改变数字，不新增事实，不批准或执行任何写操作。
输出必须是严格 JSON 对象，键恰好为：
line_id, station_id, material_id, usable_line_side_qty, net_shortage_qty,
risk_level, summary, unknowns。
risk_level 只能是 high/medium/low/unknown。unknowns 列出证据包里缺失、过期或冲突的信息。
只输出 JSON，不要 markdown。"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802
        route = urlparse(self.path).path
        fixture = FIXTURES.get(route)
        if fixture is None:
            self.send_response(404)
            self.end_headers()
            return
        time.sleep(SOURCE_DELAY_MS[route] / 1000)
        payload = json.dumps(fixture, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, _format: str, *_args: object) -> None:
        return


def _load_key() -> str:
    key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if key:
        return key
    cred = Path.home() / ".dsh" / ".credentials.yaml"
    if cred.exists():
        import yaml

        data = yaml.safe_load(cred.read_text(encoding="utf-8"))
        key = str(data.get("refs", {}).get("DEEPSEEK_API_KEY", "")).strip()
    if not key:
        raise SystemExit("No DeepSeek API key in DEEPSEEK_API_KEY or ~/.dsh/.credentials.yaml refs")
    return key


def _fetch_one(base_url: str, path: str) -> tuple[str, Any, float]:
    start = time.perf_counter()
    with urllib.request.urlopen(base_url + path, timeout=5) as response:
        data = json.load(response)
    return path, data, (time.perf_counter() - start) * 1000


def _fact_pack(sources: dict[str, dict[str, Any]]) -> dict[str, Any]:
    mes = sources["/mes/station-status"]
    les = sources["/les/line-side-stock"]
    wms = sources["/wms/stock"]
    tms = sources["/tms/shipment"]
    erp = sources["/erp/bom-and-parameters"]
    usable_ls = max(0, les["on_hand_qty"] - les["blocked_qty"] - les["reserved_qty"])
    alloc_wh = max(0, wms["on_hand_qty"] - wms["reserved_qty"] - wms["blocked_qty"] - wms["safety_stock"])
    net = max(0, mes["demand_qty"] - usable_ls - alloc_wh)
    return {
        "case_id": "SYN-SP01-001",
        "line_id": mes["line_id"],
        "station_id": mes["station_id"],
        "material_id": mes["material_id"],
        "demand_qty": mes["demand_qty"],
        "usable_line_side_qty": usable_ls,
        "allocatable_warehouse_qty": alloc_wh,
        "net_shortage_qty": net,
        "uom": mes["uom"],
        "quality_status": les["quality_status"],
        "in_transit": {"qty": tms["qty"], "eta": tms["eta"], "status": tms["status"]},
        "bom_version": erp["bom_version"],
        "unknowns": ["TMS 的 ETA 来源已 10 分钟未更新；非实时承诺", "运输单未确认到货"],
    }


def _a_llm_summary(key: str, facts: dict[str, Any], max_tokens: int) -> tuple[str, float, dict[str, Any]]:
    body = {
        "model": "deepseek-flash",
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
        ],
        "temperature": 0,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    request = urllib.request.Request(
        ENDPOINT,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    start = time.perf_counter()
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.load(response)
    elapsed_ms = (time.perf_counter() - start) * 1000
    content = data["choices"][0]["message"].get("content") or ""
    return content, elapsed_ms, data.get("usage", {})


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.95 * len(ordered)) - 1)]


def _stats(values: list[float]) -> dict[str, float]:
    return {
        "p50_ms": round(statistics.median(values), 1),
        "p95_ms": round(_p95(values), 1),
        "mean_ms": round(statistics.mean(values), 1),
        "max_ms": round(max(values), 1),
    }


def run(n: int, warmup: int, out_path: Path, max_tokens: int) -> dict[str, Any]:
    key = _load_key()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    rows: list[dict[str, Any]] = []
    try:
        for iteration in range(warmup + n):
            measured = iteration >= warmup
            start = time.perf_counter()
            sources: dict[str, dict[str, Any]] = {}
            path_ms: dict[str, float] = {}
            try:
                with ThreadPoolExecutor(max_workers=5) as pool:
                    futures = [pool.submit(_fetch_one, base_url, p) for p in FIXTURES]
                    for future in as_completed(futures):
                        path, data, elapsed_ms = future.result()
                        sources[path] = data
                        path_ms[path] = elapsed_ms
                source_ms = (time.perf_counter() - start) * 1000
                facts = _fact_pack(sources)
                llm_start = time.perf_counter()
                content, llm_ms, usage = _a_llm_summary(key, facts, max_tokens)
                valid = False
                error: str | None = None
                try:
                    brief = EvidenceBrief.model_validate(json.loads(content))
                    valid = True
                    parsed = brief.model_dump(mode="json")
                except (json.JSONDecodeError, ValidationError) as exc:
                    parsed = None
                    error = str(exc)[:400]
                total_ms = (time.perf_counter() - start) * 1000
                if measured:
                    rows.append({
                        "iteration": len(rows) + 1,
                        "source_wall_ms": round(source_ms, 1),
                        "source_sum_ms": round(sum(path_ms.values()), 1),
                        "source_path_ms": {k: round(v, 1) for k, v in sorted(path_ms.items())},
                        "llm_ms": round(llm_ms, 1),
                        "total_ms": round(total_ms, 1),
                        "schema_valid": valid,
                        "parsed": parsed,
                        "raw": content,
                        "error": error,
                        "usage": usage,
                    })
            except Exception as exc:  # measured failure must be reported, not hidden
                if measured:
                    rows.append({
                        "iteration": len(rows) + 1,
                        "schema_valid": False,
                        "error": f"{type(exc).__name__}: {exc}"[:400],
                        "total_ms": round((time.perf_counter() - start) * 1000, 1),
                    })
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)

    ok = [r for r in rows if r.get("schema_valid")]
    latencies = [r["total_ms"] for r in rows]
    sources_lat = [r["source_wall_ms"] for r in ok if "source_wall_ms" in r]
    llm_lat = [r["llm_ms"] for r in ok if "llm_ms" in r]
    summary: dict[str, Any] = {
        "run_at": datetime.now(TZ).isoformat(timespec="seconds"),
        "model": "deepseek-flash",
        "warmup": warmup,
        "n_measured": n,
        "schema_valid": len(ok),
        "schema_valid_rate": round(len(ok) / len(rows), 2) if rows else 0,
        "threshold_p95_ms": 5000,
        "total_latency": _stats(latencies) if latencies else {},
        "schema_valid_total_latency": _stats([r["total_ms"] for r in ok]) if ok else {},
        "sources_wall": _stats(sources_lat) if sources_lat else {},
        "llm": _stats(llm_lat) if llm_lat else {},
        "p95_criterion_met_all_runs": bool(latencies) and _p95(latencies) <= 5000 and len(ok) == len(rows),
        "source_delays_configured_ms": SOURCE_DELAY_MS,
        "note": "本地回环 mock、固定延迟、单日单机；不是客户生产网络或 SLA 证据。",
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps({"summary": summary, "samples": rows}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"summary": summary}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--n", type=int, default=20)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--max-tokens", type=int, default=1200)
    parser.add_argument("--output", default=str(ROOT / "docs/validation/sp-01-results.json"))
    args = parser.parse_args()
    result = run(args.n, args.warmup, Path(args.output), args.max_tokens)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
