"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    # 场地进场规则判定（排车确认 / 补报后返回）。
    verdict: dict[str, Any] | None = None
    # 登记动作原回执的业务附件（受理号 + 当时规则版本快照）。
    receipt: dict[str, Any] | None = None
    # 登记时适用的规则定义（登记接口返回）。
    rule: dict[str, Any] | None = None
    # 幂等重放：命中已有受理登记时为 True，回执沿用原登记。
    replay: bool = False


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None
    # 断线重放幂等键：同一键的重复登记返回原回执，不重复建车。
    idempotency_key: str | None = None
    # 调用方已知的受理号（恢复 / 留原号场景）；命中已有登记时原样回执。
    accept_no: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class RulePublishPayload(BaseModel):
    """场地方发布 / 更新必填区域规则（只有场地方的规则写入口）。"""

    require_unload_area: bool = False
    required_area: str | None = None
    effective_at: str | None = None
    name: str | None = None
    note: str | None = None
    actor: str = "场地方"


class PermitPayload(BaseModel):
    """场地方按受理号签发旧单续办许可。"""

    accept_no: str
    reason: str | None = None
    actor: str = "场地方"


class AreaSupplementPayload(BaseModel):
    """司机补报卸车区；该入口不接受任何规则版本字段。"""

    area: str
    note: str | None = None
    actor: str = "司机"
