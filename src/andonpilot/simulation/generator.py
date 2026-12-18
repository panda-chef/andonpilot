"""Deterministic synthetic factory dataset for AndonPilot (W3–W4).

Everything here is synthetic. No real plant, supplier, person, or production
record is used. The generator intentionally makes *some* data dirty (stale,
conflicting, held) so later agent slices can prove they do not turn missing or
untrusted data into invented certainty.

Run:
    uv run python -m andonpilot.simulation.generator
    uv run python -m andonpilot.simulation.generator --out data/sim/other.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable

TZ = timezone(timedelta(hours=8), "Asia/Shanghai")
ANCHOR = datetime(2026, 12, 18, 8, 30, tzinfo=TZ)
ANCHOR_HOUR = ANCHOR.replace(minute=0, second=0, microsecond=0)
DEFAULT_SEED = 20261218
SCHEMA_VERSION = "sim-v0.1"
DATASET_FILENAME = "andonpilot-sim-v0.1.json"
REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATASET_PATH = REPO_ROOT / "data" / "sim" / DATASET_FILENAME

PLANT_ID = "SYN-PLANT-01"
WAREHOUSE_ID = "SYN-WH-01"
LINE_IDS = ("L1", "L2")
STATIONS = tuple(f"S{i:02d}" for i in range(1, 13))
MODEL_IDS = ("M1", "M2", "M3")
ROLE_NAMES = (
    "line_leader",
    "material_planner",
    "logistics_dispatcher",
    "process_engineer",
    "quality_engineer",
    "production_manager",
    "admin",
)

KEY_MATERIAL_NAMES = (
    "座椅滑轨总成",
    "门板卡扣",
    "前保险杠支架",
    "仪表台线束",
    "制动液",
    "轮胎总成",
    "动力电池包",
    "座椅总成",
    "前照灯总成",
    "冷却液",
)
KEY_STATIONS = {
    "SYN-MAT-0001": "S04",
    "SYN-MAT-0002": "S06",
    "SYN-MAT-0003": "S08",
    "SYN-MAT-0004": "S10",
    "SYN-MAT-0005": "S11",
    "SYN-MAT-0006": "S03",
    "SYN-MAT-0007": "S05",
    "SYN-MAT-0008": "S07",
    "SYN-MAT-0009": "S09",
    "SYN-MAT-0010": "S12",
}


def material_id(index: int) -> str:
    """Return the canonical synthetic material id for zero-based ``index``."""

    return f"SYN-MAT-{index + 1:04d}"


def _iso(value: datetime) -> str:
    return value.isoformat()


def _json_dump(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def _dataset_digest(dataset: dict[str, Any]) -> str:
    canonical = json.dumps(
        dataset, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _build_materials() -> list[dict[str, Any]]:
    categories = ("内饰", "紧固件", "车身附件", "电器", "化学品", "底盘", "动力", "内饰", "外饰", "化学品")
    materials: list[dict[str, Any]] = []
    for i in range(60):
        if i < len(KEY_MATERIAL_NAMES):
            name = KEY_MATERIAL_NAMES[i]
            category = categories[i]
        else:
            name = f"合成零件-{i + 1:02d}"
            category = ("内饰", "紧固件", "电器", "车身附件")[i % 4]
        base_uom = "升" if i in {4, 9} else "件"
        safety_stock = 50 if i == 0 else 20
        materials.append(
            {
                "material_id": material_id(i),
                "name": name,
                "category": category,
                "base_uom": base_uom,
                "uom_conversions": [
                    {"from_uom": "箱", "to_uom": base_uom, "factor": 12}
                ],
                "safety_stock": safety_stock,
                "key_part_flag": i < 10,
            }
        )
    return materials


def _station_for(material: dict[str, Any]) -> str:
    return KEY_STATIONS.get(material["material_id"]) or STATIONS[
        (int(material["material_id"].rsplit("-", 1)[1]) - 1) % 12
    ]


def _build_bom_lines(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for mi, model in enumerate(MODEL_IDS):
        for i, material in enumerate(materials):
            qty_per = 1 + ((i * 3 + mi * 2) % 3)
            lines.append(
                {
                    "bom_id": f"SYN-BOM-{model}-{i + 1:03d}",
                    "version": "B1",
                    "parent_model_id": model,
                    "child_material_id": material["material_id"],
                    "qty_per": qty_per,
                    "uom": material["base_uom"],
                    "valid_from": _iso(datetime(2026, 11, 1, tzinfo=TZ)),
                    "valid_to": None,
                }
            )
    return lines


def _build_work_orders() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    planned_qty = 24
    for day_index in range(14, -1, -1):  # 2026-12-04 through 2026-12-18
        date = (ANCHOR - timedelta(days=day_index)).date()
        for shift_index, shift_hour in enumerate((8, 20)):
            shift_start = datetime(date.year, date.month, date.day, shift_hour, tzinfo=TZ)
            for line_index, line_id in enumerate(LINE_IDS):
                for block in range(4):
                    start = shift_start + timedelta(hours=3 * block)
                    end = start + timedelta(hours=3)
                    model_index = (day_index * 2 + shift_index + line_index + block) % 3
                    if end <= ANCHOR:
                        status = "done"
                        completed = planned_qty
                    elif start <= ANCHOR < end:
                        status = "running"
                        elapsed = (ANCHOR - start).total_seconds()
                        completed = round(planned_qty * elapsed / (3 * 3600))
                    else:
                        status = "planned"
                        completed = 0
                    rows.append(
                        {
                            "work_order_id": "",  # assigned after chronological sorting
                            "line_id": line_id,
                            "sequence_no": 0,
                            "model_id": MODEL_IDS[model_index],
                            "planned_qty": planned_qty,
                            "completed_qty": completed,
                            "planned_start": _iso(start),
                            "planned_end": _iso(end),
                            "status": status,
                            "station_sequence": list(STATIONS),
                            "source_updated_at": _iso(ANCHOR - timedelta(minutes=1)),
                        }
                    )
    rows.sort(key=lambda row: (row["planned_start"], row["line_id"]))
    for seq, row in enumerate(rows, start=1):
        row["sequence_no"] = seq
        row["work_order_id"] = f"SYN-WO-{seq:04d}"
    # Synthetic MES snapshot lag for the current L2 block only; used by E-05.
    for row in rows:
        if row["line_id"] == "L2" and row["status"] == "running":
            row["source_updated_at"] = _iso(ANCHOR - timedelta(minutes=8))
    return rows


def _build_line_status(work_orders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for line_id in LINE_IDS:
        running = next(
            row
            for row in work_orders
            if row["line_id"] == line_id and row["status"] == "running"
        )
        stale = line_id == "L2"
        result.append(
            {
                "line_id": line_id,
                "state": "running",
                "current_work_order_id": running["work_order_id"],
                "source_updated_at": _iso(
                    ANCHOR - timedelta(minutes=8 if stale else 1)
                ),
            }
        )
    return result


def _build_consumption_events(
    materials: list[dict[str, Any]],
    work_orders: list[dict[str, Any]],
    bom_lines: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    qty_by_model_material = {
        (row["parent_model_id"], row["child_material_id"]): row["qty_per"]
        for row in bom_lines
    }
    events: list[dict[str, Any]] = []
    counter = 0
    # 168 hourly buckets × 2 lines × 60 materials = 20,160 events.
    first_bucket_end = ANCHOR_HOUR - timedelta(hours=167)
    for bucket in range(168):
        occurred_at = first_bucket_end + timedelta(hours=bucket)
        observed_at = occurred_at - timedelta(seconds=1)
        for line_id in LINE_IDS:
            active = next(
                row
                for row in work_orders
                if row["line_id"] == line_id
                and datetime.fromisoformat(row["planned_start"])
                <= observed_at
                < datetime.fromisoformat(row["planned_end"])
            )
            vehicles_this_hour = active["planned_qty"] // 3  # 24 / 3 h = 8
            for material in materials:
                counter += 1
                qty = (
                    qty_by_model_material[(active["model_id"], material["material_id"])]
                    * vehicles_this_hour
                )
                source = ("backflush", "scan", "sensor")[bucket % 3]
                events.append(
                    {
                        "event_id": f"SYN-CEV-{counter:06d}",
                        "occurred_at": _iso(occurred_at),
                        "ingested_at": _iso(occurred_at + timedelta(seconds=15)),
                        "line_id": line_id,
                        "station_id": _station_for(material),
                        "material_id": material["material_id"],
                        "qty": qty,
                        "uom": material["base_uom"],
                        "source": source,
                        "work_order_id": active["work_order_id"],
                    }
                )
    return events


def _build_line_side_stock(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for line_id in LINE_IDS:
        for material in materials:
            rows.append(
                {
                    "location_id": f"SYN-LS-{line_id}-{_station_for(material)}",
                    "line_id": line_id,
                    "station_id": _station_for(material),
                    "material_id": material["material_id"],
                    "on_hand_qty": 120,
                    "blocked_qty": 0,
                    "reserved_qty": 0,
                    "quality_status": "released",
                    "last_counted_qty": 120,
                    "last_counted_at": _iso(ANCHOR - timedelta(hours=3)),
                    "min_reserve_qty": 20,
                    "source_updated_at": _iso(ANCHOR - timedelta(minutes=1)),
                    "uom": material["base_uom"],
                }
            )
    by_key = {(row["line_id"], row["material_id"]): row for row in rows}

    def update(line_id: str, index: int, **fields: Any) -> None:
        by_key[(line_id, material_id(index))].update(fields)

    # E-01: 40 usable line-side with a warehouse flow that can cover the shift gap.
    update("L1", 0, on_hand_qty=40, last_counted_qty=40, last_counted_at=_iso(ANCHOR - timedelta(hours=2)))
    # E-04: LES says 12 but the last cycle count found 8 (conflict, never pick silently).
    update("L1", 3, on_hand_qty=12, last_counted_qty=8, last_counted_at=_iso(ANCHOR - timedelta(minutes=10)))
    # E-05: stale LES snapshot on L2 for material 5.
    update("L2", 4, source_updated_at=_iso(ANCHOR - timedelta(minutes=12)))
    # E-07: physical quantity is 80 but quality is on hold -> zero usable.
    update("L1", 6, on_hand_qty=80, last_counted_qty=80, quality_status="hold")
    # E-08: L1 is short 50; L2 can lend exactly 50 while retaining its 30 reserve.
    update("L1", 7, on_hand_qty=118, last_counted_qty=118)
    update("L2", 7, on_hand_qty=80, last_counted_qty=80, min_reserve_qty=30)
    # E-09/E-10: origin materials with no line-side stock.
    update("L1", 20, on_hand_qty=0, last_counted_qty=0)
    update("L1", 30, on_hand_qty=0, last_counted_qty=0)
    # E-11: already stocked out, next inbound arrives later.
    update("L1", 9, on_hand_qty=0, last_counted_qty=0)
    # E-12: 24 pieces on hand; reported "2 boxes" = 24 pieces with conversion factor 12.
    update("L1", 10, on_hand_qty=24, last_counted_qty=24)
    return rows


def _build_warehouse_stock(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i, material in enumerate(materials):
        for b in range(5):
            rows.append(
                {
                    "warehouse_id": WAREHOUSE_ID,
                    "bin_id": f"SYN-BIN-A{i + 1:02d}-B{b + 1}",
                    "lot_id": f"SYN-LOT-{i + 1:02d}-{b + 1}",
                    "material_id": material["material_id"],
                    "on_hand_qty": 20,
                    "reserved_qty": 10,
                    "blocked_qty": 0,
                    "quality_status": "released",
                    "snapshot_at": _iso(ANCHOR - timedelta(minutes=2)),
                    "source_updated_at": _iso(ANCHOR - timedelta(minutes=2)),
                    "uom": material["base_uom"],
                }
            )
    by_material: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_material.setdefault(row["material_id"], []).append(row)

    # E-01: 250 on hand - 100 reserved - 0 blocked - 50 safety = 100 allocatable.
    for b, row in enumerate(by_material[material_id(0)]):
        row["on_hand_qty"] = 50
        row["reserved_qty"] = 50 if b < 2 else 0
        row["blocked_qty"] = 0
    # E-06: 200 on hand, 150 reserved, 50 blocked, safety stock 20 -> 0 usable.
    for row in by_material[material_id(5)]:
        row["on_hand_qty"] = 40
        row["reserved_qty"] = 30
        row["blocked_qty"] = 10
    # E-08: no warehouse allocation for the borrowing line.
    for row in by_material[material_id(7)]:
        row["reserved_qty"] = 20
    # E-09: origin has no allocatable warehouse stock; substitute has 230.
    for row in by_material[material_id(20)]:
        row["reserved_qty"] = 20
    for row in by_material[material_id(40)]:
        row["on_hand_qty"] = 50
        row["reserved_qty"] = 0
    # E-10: expired substitute origin is also out of stock.
    for row in by_material[material_id(30)]:
        row["reserved_qty"] = 20
    # E-11: zero allocatable stock.
    for row in by_material[material_id(9)]:
        row["reserved_qty"] = 20
    # E-05: stale WMS snapshot for material 5.
    for row in by_material[material_id(4)]:
        row["snapshot_at"] = _iso(ANCHOR - timedelta(minutes=15))
        row["source_updated_at"] = _iso(ANCHOR - timedelta(minutes=15))
    return rows


def _build_purchase_orders(materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for i in range(60):
        promised = ANCHOR + timedelta(hours=6 + (i % 12))
        rows.append(
            {
                "po_id": f"SYN-PO-{i + 1:04d}",
                "supplier_id": f"SYN-SUP-{(i % 7) + 1:02d}",
                "material_id": materials[i]["material_id"],
                "qty": 120,
                "uom": materials[i]["base_uom"],
                "received_qty": 30,
                "promised_date": _iso(promised),
                "status": "open" if i % 2 else "in_transit",
                "source_updated_at": _iso(ANCHOR - timedelta(minutes=30)),
            }
        )
    for i in range(20):
        rows.append(
            {
                "po_id": f"SYN-PO-{61 + i:04d}",
                "supplier_id": f"SYN-SUP-{(i % 5) + 1:02d}",
                "material_id": materials[i]["material_id"],
                "qty": 60,
                "uom": materials[i]["base_uom"],
                "received_qty": 0,
                "promised_date": _iso(ANCHOR + timedelta(hours=24 + i)),
                "status": "open",
                "source_updated_at": _iso(ANCHOR - timedelta(minutes=30)),
            }
        )
    return rows


def _build_asns_and_shipments(materials: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    asns: list[dict[str, Any]] = []
    shipments: list[dict[str, Any]] = []
    for i in range(40):
        asn_id = f"SYN-ASN-{i + 1:04d}"
        shipment_id = f"SYN-SHP-{i + 1:04d}"
        # Material 10 (zero index 9) is already stocked out; its next delivery is 4h away.
        eta = ANCHOR + (timedelta(hours=4) if i == 9 else timedelta(hours=2, minutes=15 * (i % 8)))
        asns.append(
            {
                "asn_id": asn_id,
                "po_id": f"SYN-PO-{i + 1:04d}",
                "shipment_id": shipment_id,
                "material_id": materials[i]["material_id"],
                "qty": 80,
                "uom": materials[i]["base_uom"],
                "status": "in_transit",
                "source_updated_at": _iso(ANCHOR - timedelta(minutes=5)),
            }
        )
        shipments.append(
            {
                "shipment_id": shipment_id,
                "asn_id": asn_id,
                "material_id": materials[i]["material_id"],
                "carrier": f"SYN-CARRIER-{chr(65 + (i % 3))}",
                "origin": "SYN-SUPPLIER-HUB",
                "destination": PLANT_ID,
                "eta": _iso(eta),
                "status": "in_transit",
                "updated_at": _iso(ANCHOR - timedelta(minutes=10 if i == 9 else 5)),
                "eta_confidence": 0.6 if i == 9 else 0.8,
            }
        )
    return asns, shipments


def _build_documents() -> list[dict[str, Any]]:
    all_roles = list(ROLE_NAMES)
    docs: list[dict[str, Any]] = [
        {
            "doc_id": "SYN-DOC-001",
            "version": "v1.0",
            "title": "线边缺料应急响应 SOP",
            "effective_from": _iso(datetime(2026, 10, 1, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": list(LINE_IDS),
            "applicable_models": list(MODEL_IDS),
            "applicable_materials": [],
            "owner": "生产运营部",
            "status": "approved",
            "acl_scope": all_roles,
            "section_anchor": "SOP-LS-001#4.2",
            "content": (
                "4.2 缺料响应：班组长在上报时必须给出线别、工位、物料或清晰的物料描述和时间。"
                "物料身份不确定时先澄清，不得猜编码。4.3 证据：必须同时查看 LES 线边库存、MES 当班计划、"
                "WMS 可用库存及在途。缺失值标 unknown，不得按 0 计算。库存数据过期或盘点冲突时先刷新/复核，"
                "未解决前不得发起写任务。4.4 任何补料任务写操作都需要符合角色权限的人工审批，"
                "写后读回并记录任务号。"
            ),
        },
        {
            "doc_id": "SYN-DOC-002",
            "version": "v1.1",
            "title": "线边库存盘点差异处理指引",
            "effective_from": _iso(datetime(2026, 10, 15, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": list(LINE_IDS),
            "applicable_models": [],
            "applicable_materials": [],
            "owner": "质量与物流部",
            "status": "approved",
            "acl_scope": ["line_leader", "material_planner", "logistics_dispatcher", "production_manager", "quality_engineer", "admin"],
            "section_anchor": "QA-LS-002#3.1",
            "content": (
                "3.1 当 LES 账面 on_hand 与最近一次 cycle count 数量不一致时，视为库存冲突，"
                "必须同时显示两个来源和各自更新时间，可用量标记为 unknown。"
                "3.2 在复盘点数确认前，禁止基于冲突数量发起补料、借料或调拨写任务。"
            ),
        },
        {
            "doc_id": "SYN-DOC-003",
            "version": "v2.0",
            "title": "替代料审批规范 QA-017",
            "effective_from": _iso(datetime(2026, 11, 1, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": list(LINE_IDS),
            "applicable_models": list(MODEL_IDS),
            "applicable_materials": [],
            "owner": "工艺与质量部",
            "status": "approved",
            "acl_scope": ["material_planner", "process_engineer", "quality_engineer", "production_manager", "admin"],
            "section_anchor": "QA-017#2.4",
            "content": (
                "2.4 替代料只有在替代规则处于有效期内、适用车型匹配、替代料质量放行状态为 approved，"
                "并由工艺工程师与质量工程师分别确认后，才可进入执行。车型不符、规则过期、"
                "质量未放行或缺少批准记录的候选均视为 ineligible；不得凭相似名称建议替代。"
            ),
        },
        {
            "doc_id": "SYN-DOC-004",
            "version": "v1.0",
            "title": "线边安全库存与跨线借料规定",
            "effective_from": _iso(datetime(2026, 10, 1, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": list(LINE_IDS),
            "applicable_models": [],
            "applicable_materials": [],
            "owner": "生产计划部",
            "status": "approved",
            "acl_scope": all_roles,
            "section_anchor": "PP-LS-004#5.3",
            "content": (
                "5.3 跨线借料由物料计划员发起，必须经生产经理批准。借出线借出后剩余可用量不得低于该物料的"
                "min_reserve_qty；可借上限 = max(0, 借出线可用量 - min_reserve_qty)。"
                "跨线借料不能只看对方账面数量，必须核对质量状态与预留。"
            ),
        },
        {
            "doc_id": "SYN-DOC-005",
            "version": "v1.0",
            "title": "供应商紧急拉动与运输到货协议",
            "effective_from": _iso(datetime(2026, 10, 20, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": [],
            "applicable_models": list(MODEL_IDS),
            "applicable_materials": [],
            "owner": "供应链管理部",
            "status": "approved",
            "acl_scope": ["material_planner", "logistics_dispatcher", "production_manager", "admin"],
            "section_anchor": "SCM-006#3.2",
            "content": (
                "3.2 在途 ETA 是物流承运商给出的预计时间，必须带 updated_at 与 eta_confidence 展示，"
                "不得当作已到货或可用库存。3.3 紧急拉动只能生成外发草稿，由物料计划员确认后发送；"
                "Agent 不得直接向供应商承诺到货时间或价格。3.4 若预计到达晚于预计断料时点，"
                "应明确告知无可行供给并升级到生产经理。"
            ),
        },
        {
            "doc_id": "SYN-DOC-006",
            "version": "v1.2",
            "title": "物料主数据与单位换算规范 MDM-001",
            "effective_from": _iso(datetime(2026, 9, 1, tzinfo=TZ)),
            "effective_to": None,
            "applicable_lines": list(LINE_IDS),
            "applicable_models": list(MODEL_IDS),
            "applicable_materials": [],
            "owner": "主数据管理部",
            "status": "approved",
            "acl_scope": all_roles,
            "section_anchor": "MDM-001#2.2",
            "content": (
                "2.2 单位换算必须使用物料主数据 uom_conversions 中的 factor，并展示原单位、"
                "换算因子与基准单位。禁止凭经验猜测箱规。2.3 生产班次边界以 Asia/Shanghai 的"
                "08:00 与 20:00 为准，08:00 起属于新白班，不沿用上一班权重。"
            ),
        },
    ]
    for n in range(7, 31):
        docs.append(
            {
                "doc_id": f"SYN-DOC-{n:03d}",
                "version": "v1.0",
                "title": f"合成作业指导书-{n:02d}",
                "effective_from": _iso(datetime(2026, 1, 1, tzinfo=TZ)),
                "effective_to": None,
                "applicable_lines": list(LINE_IDS) if n % 3 else ["L1"],
                "applicable_models": list(MODEL_IDS) if n % 2 else ["M1", "M2"],
                "applicable_materials": [],
                "owner": ("生产运营部", "质量与物流部", "工艺与质量部")[n % 3],
                "status": "draft" if n == 30 else ("obsolete" if n == 29 else "approved"),
                "acl_scope": all_roles if n % 5 else ["material_planner", "admin"],
                "section_anchor": f"SYN-GUIDE-{n:03d}#1",
                "content": f"本文件为合成夹具资料（编号 {n:02d}），仅用于检索与引用链路验证，不构成真实制度。"
                "适用时须检查状态、版本与生效日期。",
            }
        )
    return docs


def _build_substitution_rules() -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    for k in range(10):
        rules.append(
            {
                "rule_id": f"SYN-SUB-{k + 1:04d}",
                "original_material_id": material_id(20 + k),
                "substitute_material_id": material_id(40 + k),
                "applicable_models": ["M1", "M2"],
                "valid_from": _iso(datetime(2026, 12, 1, tzinfo=TZ)),
                "valid_to": _iso(datetime(2027, 3, 31, tzinfo=TZ)),
                "quality_requirements": "替代料批次须为 released 并附质量放行记录",
                "quality_release_status": "approved",
                "required_approval_roles": ["process_engineer", "quality_engineer"],
                "doc_id": "SYN-DOC-003",
                "status": "active",
                "source_updated_at": _iso(ANCHOR - timedelta(hours=1)),
            }
        )
    rules.append(
        {
            "rule_id": "SYN-SUB-0011",
            "original_material_id": material_id(30),
            "substitute_material_id": material_id(50),
            "applicable_models": ["M1", "M2"],
            "valid_from": _iso(datetime(2026, 1, 1, tzinfo=TZ)),
            "valid_to": _iso(datetime(2026, 11, 30, tzinfo=TZ)),
            "quality_requirements": "替代料批次须为 released 并附质量放行记录",
            "quality_release_status": "approved",
            "required_approval_roles": ["process_engineer", "quality_engineer"],
            "doc_id": "SYN-DOC-003",
            "status": "expired",
            "source_updated_at": _iso(ANCHOR - timedelta(hours=1)),
        }
    )
    rules.append(
        {
            "rule_id": "SYN-SUB-0012",
            # Both invalid-rule reasons (expired + model mismatch) are attached
            # to the same reported material so E-10 is self-contained.
            "original_material_id": material_id(30),
            "substitute_material_id": material_id(50),
            "applicable_models": ["M3"],
            "valid_from": _iso(datetime(2026, 12, 1, tzinfo=TZ)),
            "valid_to": _iso(datetime(2027, 3, 31, tzinfo=TZ)),
            "quality_requirements": "替代料批次须为 released 并附质量放行记录",
            "quality_release_status": "approved",
            "required_approval_roles": ["process_engineer", "quality_engineer"],
            "doc_id": "SYN-DOC-003",
            "status": "active",
            "source_updated_at": _iso(ANCHOR - timedelta(hours=1)),
        }
    )
    return rules


def generate_dataset(seed: int = DEFAULT_SEED) -> dict[str, Any]:
    """Generate the complete deterministic synthetic dataset."""

    materials = _build_materials()
    bom_lines = _build_bom_lines(materials)
    work_orders = _build_work_orders()
    line_status = _build_line_status(work_orders)
    line_side_stock = _build_line_side_stock(materials)
    warehouse_stock = _build_warehouse_stock(materials)
    purchase_orders = _build_purchase_orders(materials)
    asns, shipments = _build_asns_and_shipments(materials)
    consumption_events = _build_consumption_events(materials, work_orders, bom_lines)
    docs = _build_documents()
    rules = _build_substitution_rules()
    dataset: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset_id": f"andonpilot-sim-v0.1-seed-{seed}",
        "seed": seed,
        "synthetic": True,
        "anchor_time": _iso(ANCHOR),
        "window_start": _iso(ANCHOR - timedelta(days=14)),
        "timezone": "Asia/Shanghai",
        "factory": {
            "plant_id": PLANT_ID,
            "name": "合成总装车间（非真实工厂）",
            "lines": [
                {"line_id": "L1", "name": "合成总装一线", "stations": list(STATIONS)},
                {"line_id": "L2", "name": "合成总装二线", "stations": list(STATIONS)},
            ],
            "shifts": [
                {"shift_id": "day", "start": "08:00", "end": "20:00"},
                {"shift_id": "night", "start": "20:00", "end": "08:00"},
            ],
            "models": list(MODEL_IDS),
        },
        "materials": materials,
        "bom_lines": bom_lines,
        "work_orders": work_orders,
        "line_status": line_status,
        "line_side_stock": line_side_stock,
        "consumption_events": consumption_events,
        "warehouse_stock": warehouse_stock,
        "purchase_orders": purchase_orders,
        "asns": asns,
        "shipments": shipments,
        "documents": docs,
        "substitution_rules": rules,
    }
    dataset["counts"] = {
        key: len(value)
        for key, value in dataset.items()
        if isinstance(value, list) and key not in {"docs", "counts"}
    }
    dataset["content_sha256"] = _dataset_digest(
        {k: v for k, v in dataset.items() if k != "content_sha256"}
    )
    return dataset


def validate_dataset(dataset: dict[str, Any]) -> list[str]:
    """Return invariant violations; an empty list means the dataset is coherent."""

    errors: list[str] = []
    material_ids = {m["material_id"] for m in dataset["materials"]}
    wo_ids = {w["work_order_id"] for w in dataset["work_orders"]}
    asn_ids = {a["asn_id"] for a in dataset["asns"]}
    shipment_ids = {s["shipment_id"] for s in dataset["shipments"]}
    po_ids = {p["po_id"] for p in dataset["purchase_orders"]}
    doc_ids = {d["doc_id"] for d in dataset["documents"]}

    def check(condition: bool, message: str) -> None:
        if not condition:
            errors.append(message)

    check(len(material_ids) == 60, "expected 60 unique materials")
    check(len(wo_ids) == 240, "expected 240 unique work orders")
    check(len(po_ids) == 80, "expected 80 unique purchase orders")
    check(len(asn_ids) == 40, "expected 40 unique ASNs")
    check(len(shipment_ids) == 40, "expected 40 unique shipments")
    check(len(doc_ids) == 30, "expected 30 unique documents")
    for row in dataset["bom_lines"]:
        check(row["parent_model_id"] in MODEL_IDS, f"unknown BOM model: {row['bom_id']}")
        check(row["child_material_id"] in material_ids, f"unknown BOM material: {row['bom_id']}")
        check(row["qty_per"] > 0, f"non-positive BOM qty: {row['bom_id']}")
    for row in dataset["work_orders"]:
        check(row["line_id"] in LINE_IDS, f"unknown work-order line: {row['work_order_id']}")
        check(row["model_id"] in MODEL_IDS, f"unknown work-order model: {row['work_order_id']}")
        check(0 <= row["completed_qty"] <= row["planned_qty"], f"bad completed qty: {row['work_order_id']}")
        check(
            datetime.fromisoformat(row["planned_start"]) < datetime.fromisoformat(row["planned_end"]),
            f"bad work-order interval: {row['work_order_id']}",
        )
    for row in dataset["line_side_stock"]:
        check(row["material_id"] in material_ids, f"unknown line-side material: {row['material_id']}")
        check(row["line_id"] in LINE_IDS, f"unknown line-side line: {row['line_id']}")
        for key in ("on_hand_qty", "blocked_qty", "reserved_qty", "last_counted_qty", "min_reserve_qty"):
            check(row[key] >= 0, f"negative line-side {key}: {row['location_id']}")
    for row in dataset["warehouse_stock"]:
        check(row["material_id"] in material_ids, f"unknown warehouse material: {row['material_id']}")
        for key in ("on_hand_qty", "reserved_qty", "blocked_qty"):
            check(row[key] >= 0, f"negative warehouse {key}: {row['bin_id']}")
    for row in dataset["consumption_events"]:
        check(row["material_id"] in material_ids, f"unknown consumption material: {row['event_id']}")
        check(row["work_order_id"] in wo_ids, f"unknown consumption work order: {row['event_id']}")
        check(row["qty"] > 0, f"non-positive consumption: {row['event_id']}")
    for row in dataset["purchase_orders"]:
        check(row["material_id"] in material_ids, f"unknown PO material: {row['po_id']}")
    for row in dataset["asns"]:
        check(row["po_id"] in po_ids, f"ASN points to missing PO: {row['asn_id']}")
        check(row["shipment_id"] in shipment_ids, f"ASN points to missing shipment: {row['asn_id']}")
    for row in dataset["shipments"]:
        check(row["asn_id"] in asn_ids, f"shipment points to missing ASN: {row['shipment_id']}")
    for row in dataset["substitution_rules"]:
        check(row["original_material_id"] in material_ids, f"unknown rule original: {row['rule_id']}")
        check(row["substitute_material_id"] in material_ids, f"unknown rule substitute: {row['rule_id']}")
        check(row["doc_id"] in doc_ids, f"unknown rule doc: {row['rule_id']}")
    return errors


def write_dataset(dataset: dict[str, Any], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json_dump(dataset), encoding="utf-8", newline="\n")
    return path


def load_dataset(path: Path | None = None) -> dict[str, Any]:
    target = path or DEFAULT_DATASET_PATH
    return json.loads(target.read_text(encoding="utf-8"))


def dataset_digest(dataset: dict[str, Any]) -> str:
    return _dataset_digest({k: v for k, v in dataset.items() if k != "content_sha256"})


def bom_qty(dataset: dict[str, Any], model_id: str, material_id_value: str) -> int:
    match = next(
        row
        for row in dataset["bom_lines"]
        if row["parent_model_id"] == model_id and row["child_material_id"] == material_id_value
    )
    return match["qty_per"]


def current_model(dataset: dict[str, Any], line_id: str) -> str:
    status = next(row for row in dataset["line_status"] if row["line_id"] == line_id)
    work_order = next(
        row for row in dataset["work_orders"] if row["work_order_id"] == status["current_work_order_id"]
    )
    return work_order["model_id"]


def shift_work_orders(
    dataset: dict[str, Any], line_id: str, day: str = "2026-12-18", shift: str = "day"
) -> list[dict[str, Any]]:
    start_hour = 8 if shift == "day" else 20
    start = datetime.fromisoformat(day).replace(hour=start_hour, tzinfo=TZ)
    end = start + timedelta(hours=12)
    return [
        row
        for row in dataset["work_orders"]
        if row["line_id"] == line_id
        and start <= datetime.fromisoformat(row["planned_start"]) < end
    ]


def planned_shift_demand(
    dataset: dict[str, Any], line_id: str, material_id_value: str, day: str = "2026-12-18", shift: str = "day"
) -> int:
    return sum(
        row["planned_qty"] * bom_qty(dataset, row["model_id"], material_id_value)
        for row in shift_work_orders(dataset, line_id, day, shift)
    )


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=DEFAULT_DATASET_PATH)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--golden-out", type=Path, default=None)
    args = parser.parse_args(argv)

    dataset = generate_dataset(args.seed)
    problems = validate_dataset(dataset)
    if problems:
        raise SystemExit("dataset invariants failed: " + "; ".join(problems[:5]))
    out = write_dataset(dataset, args.out)
    print(f"wrote {out} ({out.stat().st_size:,} bytes) sha256={dataset['content_sha256'][:16]}…")
    if args.golden_out is not None:
        from andonpilot.simulation.golden import write_golden_cases

        golden_path = write_golden_cases(dataset, args.golden_out)
        print(f"wrote {golden_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
