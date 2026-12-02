"""婚车调度领域服务：车辆登记消费场地发布的进场规则，排车确认执行规则判定。

字段与基线必填来自 ``app.entry_domain.TRANSPORT_FIELDS``（与场地面审共用
同一份业务定义）；本服务额外负责：

* 登记时按当时生效的场地规则锁定版本、生成受理号与原回执；
* 幂等恢复：相同幂等键 / 相同受理号的重复提交返回原登记，绝不建第二辆车；
* 排车确认前调用 :func:`adjudicate_transport` 消费场地规则判定，
  未取得有效登记（或缺卸车区且无续办许可）一律不得确认进场；
* 司机补报卸车区只更新车辆字段，不改写登记时锁定的规则版本。
"""
from __future__ import annotations

from typing import Any

from app import entry_domain as domain
from app.entry_domain import (
    ACCEPT_NO_FIELD,
    TRANSPORT_FIELDS,
    UNLOAD_FIELD,
    adjudicate_transport,
    allocate_accept_no,
    build_registration_receipt,
    business_now,
    isoformat,
    rule_for_time,
    rule_summary,
)
from app.service_results import ActionOutcome, RegistrationOutcome
from app.services.base import BaseModuleService
from app.store import store


class TransportService(BaseModuleService):
    MODULE = "transport"
    ENTITY = "车辆安排"
    OPERATION_TERM = "排车确认"
    CONFIRM_ACTION = "排车确认"
    ACTION_HOLD = None

    FIELD_DEFS = TRANSPORT_FIELDS
    LIST_FIELDS = [field.key for field in TRANSPORT_FIELDS]
    REQUIRED_FIELDS = [field.key for field in TRANSPORT_FIELDS if field.required]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"排车确认": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 婚车登记的关键字检索覆盖受理号 / 车号等对账身份字段。
    KEYWORD_FIELDS = [
        "车辆型号", "司机安排", "接送路线", "到达时间",
        "车号", "登记编号", ACCEPT_NO_FIELD, "负责人",
    ]

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            needle = keyword.casefold()
            rows = [
                row for row in rows
                if any(
                    needle in str(row.get(field, "")).casefold()
                    for field in self.KEYWORD_FIELDS
                )
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    # -- 登记（受理） --------------------------------------------------------

    def register(
        self,
        values: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        accept_no: str | None = None,
    ) -> RegistrationOutcome:
        key = (idempotency_key or "").strip()
        wanted_accept = (accept_no or values.get(ACCEPT_NO_FIELD) or "").strip()

        # 断线恢复 / 重复提交：先按幂等键或受理号查原登记。
        # 这一步必须早于新规则校验——13:59 的旧单载荷没有卸车区，
        # 14:00 后重放时也必须拿到原回执，而不是被新规则拦下或重建。
        existing = self._find_duplicate(key=key, accept_no=wanted_accept)
        if existing is not None:
            receipt = existing.get("registration_receipt")
            rule = self._rule_snapshot_of(existing)
            return RegistrationOutcome(
                True,
                f"相同登记已受理（受理号 {existing.get(ACCEPT_NO_FIELD) or wanted_accept}），"
                "沿用原登记回执，未生成第二辆相同登记编号的车",
                entry=existing,
                rule=rule,
                receipt=receipt,
                replay=True,
            )

        baseline_missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if baseline_missing:
            return RegistrationOutcome(
                False, self.missing_message(baseline_missing), missing=baseline_missing
            )

        now = business_now()
        rule = rule_for_time(now)
        dynamic_missing = [
            field for field in rule.get("required_fields", [])
            if not str(values.get(field) or "").strip()
        ]
        if dynamic_missing:
            hint = ""
            if UNLOAD_FIELD in dynamic_missing and rule.get("required_area"):
                hint = f"（本场临时指定区域：{rule['required_area']}）"
            return RegistrationOutcome(
                False,
                f"当前场地规则 {rule['version']}（{rule['name']}，"
                f"{rule['effective_at'][:16].replace('T', ' ')} 起生效）"
                f"要求新受理车辆填写：{'、'.join(dynamic_missing)}{hint}",
                missing=baseline_missing + dynamic_missing,
                rule=rule_summary(rule),
            )

        # 受理号在写事务外分配（序号状态独立落盘，避免跨连接写锁）。
        new_accept_no = wanted_accept or allocate_accept_no(now)

        with store.edit(self.MODULE):
            # 事务内二次去重，防止并发/重试竞态产生第二条同号车。
            existing = self._find_duplicate_locked(key=key, accept_no=new_accept_no)
            if existing is not None:
                return RegistrationOutcome(
                    True,
                    f"相同登记已受理（受理号 {existing.get(ACCEPT_NO_FIELD)}），沿用原回执",
                    entry=existing,
                    rule=self._rule_snapshot_of(existing),
                    receipt=existing.get("registration_receipt"),
                    replay=True,
                )

            rows = store.rows(self.MODULE)
            entry: dict[str, Any] = {
                "id": max((int(row.get("id", 0)) for row in rows), default=0) + 1,
            }
            entry.update({field: values.get(field) for field in self.LIST_FIELDS})
            entry["status"] = self.STATUS_ORDER[0]
            entry["pending"] = True
            entry["abnormal"] = False
            # 受理与规则留痕：每次登记都能说明当时所用的场地规则版本。
            entry[ACCEPT_NO_FIELD] = new_accept_no
            entry["受理时间"] = isoformat(now)
            entry["accepted_at"] = isoformat(now)
            entry["rule_version"] = rule["version"]
            entry["rule_name"] = rule["name"]
            entry["idempotency_key"] = key or None
            entry["area_history"] = []
            entry["continuation_permit"] = None
            entry["生效版本"] = rule["version"]
            receipt = build_registration_receipt(entry, rule)
            entry["registration_receipt"] = receipt
            rows.append(entry)

        return RegistrationOutcome(
            True,
            f"{self.ENTITY}已登记，受理号 {new_accept_no}；"
            f"当时适用场地规则 {rule['version']}（{rule['name']}）",
            entry=entry,
            rule=rule_summary(rule),
            receipt=receipt,
        )

    def _find_duplicate(self, *, key: str, accept_no: str) -> dict[str, Any] | None:
        rows = store.rows(self.MODULE)
        return self._match_duplicate(rows, key=key, accept_no=accept_no)

    def _find_duplicate_locked(self, *, key: str, accept_no: str) -> dict[str, Any] | None:
        return self._match_duplicate(store.rows(self.MODULE), key=key, accept_no=accept_no)

    @staticmethod
    def _match_duplicate(
        rows: list[dict[str, Any]], *, key: str, accept_no: str
    ) -> dict[str, Any] | None:
        if key:
            matched = next((row for row in rows if row.get("idempotency_key") == key), None)
            if matched is not None:
                return matched
        if accept_no:
            return next(
                (
                    row for row in rows
                    if str(row.get(ACCEPT_NO_FIELD) or "") == accept_no
                    or str(row.get("登记编号") or "") == accept_no
                ),
                None,
            )
        return None

    @staticmethod
    def _rule_snapshot_of(entry: dict[str, Any]) -> dict[str, Any] | None:
        rule = domain.get_rule_version(entry.get("rule_version"))
        return rule_summary(rule) if rule else None

    # -- 排车确认：消费场地规则判定与登记原回执 ------------------------------

    def run_action(self, entry_id: int, action: str) -> ActionOutcome:
        if action != self.CONFIRM_ACTION:
            return super().run_action(entry_id, action)

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return ActionOutcome(
                    False, f"{self.ENTITY} {entry_id} 不存在或已归档"
                )

            verdict = adjudicate_transport(entry)
            # 判定快照随条目留痕，列表/详情/前端都能读到最近一次判定。
            entry["rule_verdict"] = verdict
            if not verdict["can_enter"]:
                return ActionOutcome(
                    False,
                    verdict["block_reason"],
                    entry=entry,
                    verdict=verdict,
                )

            target = self.ACTION_RULES[action]
            message = self.transition(entry, action, target)
            final_verdict = adjudicate_transport(entry)
            entry["rule_verdict"] = final_verdict
            receipt = entry.get("registration_receipt")
            return ActionOutcome(
                True,
                f"{message}；{final_verdict['summary']}",
                entry=entry,
                verdict=final_verdict,
                receipt=receipt,
            )

    # -- 司机补报卸车区（只补字段，不动规则版本） ----------------------------

    def supplement_area(self, entry_id: int, area: str, note: str = "") -> ActionOutcome:
        area = (area or "").strip()
        if not area:
            return ActionOutcome(False, "卸车区不能为空，请补报具体区域（如：南区）")

        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, entry_id)
            if entry is None:
                return ActionOutcome(
                    False, f"{self.ENTITY} {entry_id} 不存在或已归档"
                )
            entry[UNLOAD_FIELD] = area
            history = entry.setdefault("area_history", [])
            history.append(
                {
                    "area": area,
                    "note": note or "",
                    "at": isoformat(business_now()),
                    "by": "司机",
                }
            )
            entry["area_supplemented_at"] = isoformat(business_now())
            verdict = adjudicate_transport(entry)
            entry["rule_verdict"] = verdict

        message = f"卸车区已补报为「{area}」；{verdict['summary']}"
        return ActionOutcome(
            verdict["can_enter"], message, entry=entry, verdict=verdict
        )

    def verdict_for(self, entry_id: int, as_of: str | None = None) -> dict[str, Any] | None:
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        return adjudicate_transport(entry, as_of=as_of)
