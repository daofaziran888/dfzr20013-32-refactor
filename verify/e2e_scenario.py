#!/usr/bin/env python3
"""端到端场景核验：14:00 规则切换、13:59 旧单恢复、补南区、续办许可、幂等对账。

只用标准库；对一个已启动的后端跑完整剧情。用法：
    python3 /workspace/verify/e2e_scenario.py http://127.0.0.1:8011
"""
from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8011"
PASS = 0
FAIL = 0


def call(method: str, path: str, body: dict | None = None, headers: dict | None = None,
         expect_status: int = 200):
    url = f"{BASE}{path}"
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    for key, value in (headers or {}).items():
        req.add_header(key, value)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            status = resp.status
    except urllib.error.HTTPError as exc:
        status = exc.code
        payload = json.loads(exc.read().decode("utf-8"))
    if status != expect_status:
        raise AssertionError(f"{method} {path} 期望 HTTP {expect_status}，实际 {status}：{payload}")
    return payload


def check(name: str, condition: bool, detail: str = "") -> None:
    global PASS, FAIL
    if condition:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}  {detail}")


def wait_health() -> None:
    for _ in range(60):
        try:
            payload = call("GET", "/api/health")
            if payload.get("ok"):
                return
        except Exception:
            time.sleep(0.5)
    raise RuntimeError("后端健康检查超时")


H1359 = {"X-Business-Now": "2026-12-02T13:59:00+08:00"}
H1405 = {"X-Business-Now": "2026-12-02T14:05:00+08:00"}
H1500 = {"X-Business-Now": "2026-12-02T15:00:00+08:00"}


def main() -> int:
    wait_health()
    print(f"== 后端 {BASE} 场景核验 ==")

    # 1. 共同登记定义 -------------------------------------------------------
    print("[1] 页面与 API 的共同字段定义")
    definition = call("GET", "/api/entry/definition/transport")
    keys = [f["key"] for f in definition["fields"]]
    check("transport 定义包含车号与卸车区", {"车号", "卸车区"} <= set(keys), str(keys))
    unload = next(f for f in definition["fields"] if f["key"] == "卸车区")
    check("14 点后卸车区在定义中为必填（服务端统一计算）", unload["required"] is True, str(unload))
    check("基线必填仍是原三项", definition["base_required_fields"] == ["车辆型号", "司机安排", "接送路线"],
          str(definition["base_required_fields"]))
    check("定义携带当前规则 VR-2/南区",
          definition["rule"]["version"] == "VR-2" and definition["rule"]["required_area"] == "南区",
          str(definition.get("rule")))
    venue_def = call("GET", "/api/entry/definition/venue")
    vkeys = [f["key"] for f in venue_def["fields"]]
    check("venue 定义保持原八字段、前三项必填且无卸车区",
          vkeys == ["场地名称", "可用档期", "容纳人数", "设施清单", "登记编号", "负责人", "生效版本", "备注说明"]
          and venue_def["required_fields"] == ["场地名称", "可用档期", "容纳人数"]
          and "卸车区" not in vkeys, str(vkeys))

    rules = call("GET", "/api/entry/rules")
    versions = [r["version"] for r in rules["items"]]
    check("规则版本包含 VR-1 与 VR-2 且当前为 VR-2",
          versions == ["VR-1", "VR-2"] and rules["current"]["version"] == "VR-2", str(versions))
    old_rule = call("GET", "/api/entry/rules/VR-1")
    check("旧规则 VR-1 可查且不要求卸车区",
          old_rule["required_fields"] == [] and old_rule["require_unload_area"] is False, str(old_rule))

    # 2. 13:59 旧单通过 API 受理（时间拨到 13:59） --------------------------
    print("[2] 13:59 旧表单受理并拿到受理号")
    old_values = {
        "车辆型号": "旧规则头车·红旗 H9",
        "司机安排": "赵师傅 13900001359",
        "接送路线": "老宾馆 → 老礼堂",
        "到达时间": "2026-12-02 13:50",
        "车号": "粤B·OLD01",
    }
    created = call("POST", "/api/transport",
                   {"values": old_values, "idempotency_key": "idem-old-1359-001"}, H1359)
    check("13:59 登记成功", created["ok"] is True, str(created))
    old_accept = (created.get("entry") or {}).get("受理号")
    old_id = (created.get("entry") or {}).get("id")
    check("回执含自动受理号 SL-20261202-1359", bool(old_accept) and old_accept.startswith("SL-20261202-1359"),
          str(old_accept))
    check("登记锁定规则 VR-1", (created.get("entry") or {}).get("rule_version") == "VR-1",
          str(created.get("entry", {}).get("rule_version")))
    check("原回执结构保留 ok/message/entry",
          set(["ok", "message", "entry"]).issubset(created.keys()) and "已登记" in created["message"],
          created["message"])
    check("回执附件含当时规则快照",
          (created.get("receipt") or {}).get("rule_version") == "VR-1", str(created.get("receipt")))

    # 3. 断线重放：14:05 用同一幂等键重发旧载荷（无卸车区） ----------------
    print("[3] 切换后断线重放：幂等返回原回执，不重建")
    replay = call("POST", "/api/transport",
                  {"values": old_values, "idempotency_key": "idem-old-1359-001"}, H1405)
    check("重放成功且标记 replay", replay["ok"] is True and replay.get("replay") is True, str(replay)[:300])
    check("重放返回同一车辆 id", (replay.get("entry") or {}).get("id") == old_id,
          f"{(replay.get('entry') or {}).get('id')} != {old_id}")
    check("重放沿用同一受理号", (replay.get("entry") or {}).get("受理号") == old_accept, "")
    recon_old = call("GET", f"/api/entry/acceptance/{old_accept}")
    check("恢复查询：先前登记成功且只对应 1 个车号",
          recon_old["found"] and recon_old["vehicle_count"] == 1
          and recon_old["plate_numbers"] == ["粤B·OLD01"], str(recon_old))
    check("该旧单当前判定缺卸车区（无许可未补报）",
          recon_old["verdict"]["can_enter"] is False
          and recon_old["verdict"]["missing_fields"] == ["卸车区"]
          and recon_old["verdict"]["required_area"] == "南区", str(recon_old["verdict"]))

    # 4. 种子剧情车 SL-20261202-1359-01（id=4）14 点后恢复核对 --------------
    print("[4] 14 点后恢复已获受理号未办结的原车辆（id=4）")
    verdict4 = call("GET", "/api/entry/verdict/transport/4")
    check("剧情车此时不能进场", verdict4["can_enter"] is False, str(verdict4))
    check("需要补南区（卸车区缺失、指定区域南区）",
          "卸车区" in verdict4["missing_fields"] and verdict4["required_area"] == "南区"
          and verdict4["accepted_rule"]["version"] == "VR-1"
          and verdict4["current_rule"]["version"] == "VR-2", str(verdict4))
    confirm_blocked = call("POST", "/api/transport/4/actions", {"action": "排车确认"})
    check("排车确认被规则判定拦截（ok=false）", confirm_blocked["ok"] is False, str(confirm_blocked))
    check("拦截响应携带 verdict 且指出补南区",
          (confirm_blocked.get("verdict") or {}).get("can_enter") is False
          and "南区" in confirm_blocked["message"], confirm_blocked["message"])
    row4 = call("GET", "/api/transport/4")
    check("被拦截后状态仍为待确认", row4["status"] == "待确认", row4["status"])
    recon4 = call("GET", "/api/entry/acceptance/SL-20261202-1359-01")
    check("受理号 SL-20261202-1359-01 最后对应 1 个车号 粤A·W5201",
          recon4["vehicle_count"] == 1 and recon4["plate_numbers"] == ["粤A·W5201"],
          str((recon4["vehicle_count"], recon4["plate_numbers"])))

    # 5. 路径 B：司机保留原号补报南区，再排车确认 ---------------------------
    print("[5] 司机补报卸车区=南区，继续办理")
    supp = call("POST", "/api/transport/4/supplement-area", {"area": "南区", "actor": "司机"})
    check("补报成功且判定可进场", supp["ok"] is True and (supp.get("verdict") or {}).get("can_enter") is True,
          str(supp)[:300])
    check("补报后卸车区=南区", (supp.get("entry") or {}).get("卸车区") == "南区", "")
    check("登记时锁定的规则版本仍是 VR-1（司机不能恢复/改写版本）",
          (supp.get("entry") or {}).get("rule_version") == "VR-1", "")
    supp2 = call("POST", "/api/transport/4/supplement-area", {"area": "南区"})
    check("重复补报不新建车辆（仍为 id=4）", (supp2.get("entry") or {}).get("id") == 4
          and len((supp2.get("entry") or {}).get("area_history", [])) == 2, "")
    confirm4 = call("POST", "/api/transport/4/actions", {"action": "排车确认"})
    check("补区后排车确认成功", confirm4["ok"] is True, str(confirm4))
    check("确认后状态=已确认", (confirm4.get("entry") or {}).get("status") == "已确认", "")
    check("确认消费了规则判定与登记原回执",
          (confirm4.get("verdict") or {}).get("can_enter") is True
          and (confirm4.get("receipt") or {}).get("accept_no") == "SL-20261202-1359-01",
          str(confirm4)[:400])
    recon4b = call("GET", "/api/entry/acceptance/SL-20261202-1359-01")
    check("办结后受理号仍只对应 1 个车号、状态已确认",
          recon4b["vehicle_count"] == 1 and recon4b["plate_numbers"] == ["粤A·W5201"]
          and recon4b["registrations"][0]["status"] == "已确认", str(recon4b)[:300])
    row4b = call("GET", "/api/transport/4")
    check("已确认旧车仍可查原规则 VR-1 回执",
          row4b["registration_receipt"]["rule_version"] == "VR-1"
          and row4b["rule_version"] == "VR-1", "")

    # 6. 路径 A：场地方为 13:59 旧单签发续办许可，按旧规则办完 ---------------
    print("[6] 续办许可路径：旧单凭许可按 VR-1 办完")
    permit = call("POST", "/api/entry/permits",
                  {"accept_no": old_accept, "reason": "断线在途，准予按旧规则续办", "actor": "场地方"})
    check("续办许可签发成功并载明 VR-1",
          permit["ok"] and permit["permit"]["rule_version"] == "VR-1"
          and permit["permit"]["permit_no"].startswith("XK-"), str(permit))
    verdict_old_permit = call("GET", f"/api/entry/verdict/transport/{old_id}")
    check("许可后判定依据=continuation_permit 且可进场（不要求卸车区）",
          verdict_old_permit["can_enter"] is True
          and verdict_old_permit["basis"] == "continuation_permit"
          and verdict_old_permit["missing_fields"] == [], str(verdict_old_permit))
    confirm_old = call("POST", f"/api/transport/{old_id}/actions", {"action": "排车确认"})
    check("许可旧单排车确认成功", confirm_old["ok"] is True, str(confirm_old))
    check("确认回执判定来自许可路径",
          (confirm_old.get("verdict") or {}).get("basis") == "continuation_permit",
          str(confirm_old.get("verdict")))
    permits_list = call("GET", f"/api/entry/permits/{old_accept}")
    check("许可台账可按受理号查询", len(permits_list["items"]) == 1, str(permits_list))
    missing_permit = call("POST", "/api/entry/permits", {"accept_no": "SL-NO-SUCH-9999"},
                          expect_status=404)
    check("为不存在受理号签发许可返回 404",
          "未找到" in json.dumps(missing_permit, ensure_ascii=False), str(missing_permit))

    # 7. 14 点后新车必须填卸车区 -------------------------------------------
    print("[7] 新规则接入新车")
    before = call("GET", "/api/transport?page=1&size=200")
    count_before = before["total"]
    new_no_area = call("POST", "/api/transport",
                       {"values": {"车辆型号": "新车 X", "司机安排": "钱师傅", "接送路线": "路线 X"}},
                       H1500)
    check("14 点后无卸车区的新车被拒", new_no_area["ok"] is False and "卸车区" in new_no_area["message"],
          str(new_no_area))
    after = call("GET", "/api/transport?page=1&size=200")
    check("被拒登记没有产生记录", after["total"] == count_before, f"{after['total']} vs {count_before}")
    new_ok = call("POST", "/api/transport",
                  {"values": {"车辆型号": "新车 Y", "司机安排": "孙师傅", "接送路线": "路线 Y",
                              "车号": "粤A·NEWY", "卸车区": "南区"},
                   "idempotency_key": "idem-new-1500-001"}, H1500)
    check("填了南区的新车受理成功且适用 VR-2",
          new_ok["ok"] and new_ok["entry"]["rule_version"] == "VR-2", str(new_ok)[:300])
    new_id = new_ok["entry"]["id"]
    confirm_new = call("POST", f"/api/transport/{new_id}/actions", {"action": "排车确认"})
    check("新车排车确认成功", confirm_new["ok"] is True, str(confirm_new))

    # 8. 场地方更新必填区域 → 追加新版本；历史版本与旧车规则不变 -------------
    print("[8] 只有场地方能更新必填区域（版本追加、历史可查）")
    published = call("POST", "/api/entry/rules",
                     {"require_unload_area": True, "required_area": "北区",
                      "effective_at": "2026-12-03T12:00:00+08:00",
                      "note": "次日午间起北区轮值"}, {"X-Business-Now": "2026-12-03T08:00:00+08:00"})
    check("发布 VR-3（预约生效）", published["ok"] and published["rule"]["version"] == "VR-3"
          and published["rule"]["required_area"] == "北区", str(published)[:300])
    rules_after = call("GET", "/api/entry/rules")
    check("版本只追加不改写：VR-1/VR-2 仍在且当前仍是 VR-2（VR-3 未到生效点）",
          [r["version"] for r in rules_after["items"]] == ["VR-1", "VR-2", "VR-3"]
          and rules_after["current"]["version"] == "VR-2", str([r['version'] for r in rules_after['items']]))
    # 司机补报接口无法携带/改写规则：补报后版本列表不变
    supp_again = call("POST", f"/api/transport/{new_id}/supplement-area",
                      {"area": "南区", "actor": "司机", "rule_version": "VR-9"})
    rules_after2 = call("GET", "/api/entry/rules")
    check("司机补报不能恢复/篡改规则版本",
          [r["version"] for r in rules_after2["items"]] == ["VR-1", "VR-2", "VR-3"]
          and supp_again["entry"]["rule_version"] == "VR-2", "")

    # 9. 通用模块原行为保留 --------------------------------------------------
    print("[9] 未启用额外规则的模块沿用原字段与原回执")
    venue_create = call("POST", "/api/venue",
                        {"values": {"场地名称": "核验场地", "可用档期": "2026-12-02", "容纳人数": "120"}})
    check("场地面审登记成功且回执文案不变",
          venue_create["ok"] is True and venue_create["message"] == "场地记录已登记"
          and venue_create.get("rule") is None, str(venue_create))
    proposal_bad = call("POST", "/api/proposal", {"values": {"婚礼主题": ""}})
    check("其他模块必填校验仍是原三项判断",
          proposal_bad["ok"] is False
          and proposal_bad["message"] == "缺少必填字段：婚礼主题、场地类型、宾客规模",
          str(proposal_bad))
    health = call("GET", "/api/health")
    check("健康检查模块数仍为 18", health.get("modules") == 18, str(health))
    clock = call("GET", "/api/entry/clock")
    check("时钟端点可读", bool(clock.get("now")) and clock.get("switch_at") == "2026-12-02T14:00:00+08:00",
          str(clock))

    print(f"\n== 结果：{PASS} 通过，{FAIL} 失败 ==")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
