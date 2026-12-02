#!/usr/bin/env python3
"""全模块回归：18 个服务的列表 / 登记 / 全部动作在重构后仍可用。"""
from __future__ import annotations

import os
import sys
import tempfile

db_path = os.path.join(tempfile.mkdtemp(prefix="regress-"), "regress.sqlite3")
os.environ["WORKBENCH_DB"] = db_path

from app.services import SERVICES  # noqa: E402

failures: list[str] = []

for key, service in SERVICES.items():
    try:
        rows, total = service.list_entries(page=1, size=5)
        assert total >= 3, f"{key} 种子数据不足: {total}"
        required = service.REQUIRED_FIELDS
        values = {field: f"回归-{field}" for field in service.LIST_FIELDS}
        for field in required:
            values[field] = f"回归必填-{field}"
        if key == "transport":
            # 当前真实时间已过 14:00，新登记需满足 VR-2 卸车区规则。
            values["卸车区"] = "南区"
            values["车号"] = "粤A·REG01"
        outcome = service.register(values)
        if not outcome.ok or outcome.entry is None:
            failures.append(f"{key}: 登记失败 {outcome.message}")
            continue
        new_id = outcome.entry["id"]
        for action in service.ACTION_RULES:
            result = service.run_action(new_id, action)
            if not result.ok:
                failures.append(f"{key}: 动作 {action} 失败: {result.message}")
        # 未知动作仍应失败
        bad = service.run_action(new_id, "不存在的动作")
        if bad.ok:
            failures.append(f"{key}: 未知动作未被拒绝")
        print(f"OK  {key:22s} rows={total:2d} new_id={new_id} actions={list(service.ACTION_RULES)}")
    except Exception as exc:  # noqa: BLE001
        failures.append(f"{key}: 异常 {type(exc).__name__}: {exc}")
        print(f"ERR {key}: {exc}")

# 兼容旧的元组登记入口
venue = SERVICES["venue"]
entry, missing = venue.create_entry({"场地名称": "旧入口", "可用档期": "x", "容纳人数": "1"})
if entry is None or missing:
    failures.append("venue: 旧 create_entry 元组入口失效")

print()
if failures:
    print("回归失败：")
    for item in failures:
        print(" -", item)
    sys.exit(1)
print(f"全部 {len(SERVICES)} 个模块回归通过；DB={db_path}")
