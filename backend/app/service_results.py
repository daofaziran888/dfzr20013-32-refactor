"""服务层动作结果：在原 ``(entry, message)`` 约定上扩展规则判定与回执。

路由层仍统一序列化为 ``ActionResult``；旧模块不填 ``verdict/receipt/rule``，
响应字段保持原有 ``ok/message/entry`` 语义。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class RegistrationOutcome:
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    missing: list[str] = field(default_factory=list)
    rule: dict[str, Any] | None = None
    receipt: dict[str, Any] | None = None
    replay: bool = False


@dataclass
class ActionOutcome:
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    verdict: dict[str, Any] | None = None
    receipt: dict[str, Any] | None = None
