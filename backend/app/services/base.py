"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from typing import Any

from app.service_results import ActionOutcome, RegistrationOutcome
from app.store import store


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    # 可选：富字段定义（app.entry_domain.FieldDef），用于向页面输出共同定义。
    FIELD_DEFS: list[Any] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    ACTION_HOLD = None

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
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        return store.find(self.MODULE, entry_id)

    # -- 登记 ----------------------------------------------------------------

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        """旧版登记入口（保留给脚本/兼容调用）：返回 ``(entry, missing)``。"""
        with store.edit(self.MODULE):
            return self._create_entry(values)

    def register(
        self,
        values: dict[str, Any],
        *,
        idempotency_key: str | None = None,
        accept_no: str | None = None,
    ) -> RegistrationOutcome:
        """通用登记流程；需要受理号/规则/幂等的模块在子类覆盖。"""
        with store.edit(self.MODULE):
            entry, missing = self._create_entry(values)
        if missing:
            return RegistrationOutcome(False, self.missing_message(missing), missing=missing)
        return RegistrationOutcome(
            True,
            self.created_message(entry),
            entry=entry,
            rule=self.rule_summary_for(entry),
            receipt=self.receipt_for(entry),
        )

    def missing_message(self, missing: list[str]) -> str:
        return f"缺少必填字段：{'、'.join(missing)}"

    def created_message(self, entry: dict[str, Any]) -> str:
        return f"{self.ENTITY}已登记"

    def rule_summary_for(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def receipt_for(self, entry: dict[str, Any]) -> dict[str, Any] | None:
        return None

    def _create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    # -- 动作 ----------------------------------------------------------------

    def run_action(self, entry_id: int, action: str) -> ActionOutcome:
        with store.edit(self.MODULE):
            entry, message = self._run_action(entry_id, action)
        if entry is None:
            return ActionOutcome(False, message)
        return ActionOutcome(
            True,
            message,
            entry=entry,
            verdict=entry.get("rule_verdict") if isinstance(entry.get("rule_verdict"), dict) else None,
            receipt=self.receipt_for(entry),
        )

    def _run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        hold = self.ACTION_HOLD
        if hold and action == hold['action']:
            field = hold['match_field']
            if not entry.get(field):
                return None, f"缺少{field}，无法核验"
            if any(row.get(field) == entry[field] and row['status'] == hold['source_status']
                   for row in store.rows(hold['source'])):
                return None, hold['message']
        message = self.transition(entry, action, target)
        return entry, message

    def transition(self, entry: dict[str, Any], action: str, target: str) -> str:
        """执行状态流转并写回条目（调用方已持有本模块写事务）。"""
        entry["status"] = target
        entry["pending"] = target not in ("已确认", self.STATUS_ORDER[-1])
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return f"{self.ENTITY}已{action}"

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
