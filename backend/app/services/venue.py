"""场地面审领域服务：字段与必填项来自共享业务定义，状态和动作来自业务配置。

场地同时是「进场规则」的发布方：规则版本与续办许可在
``app.entry_domain`` 中维护，婚车调度共用同一份判定。
"""
from __future__ import annotations

from app.entry_domain import VENUE_FIELDS
from app.services.base import BaseModuleService


class VenueService(BaseModuleService):
    MODULE = "venue"
    ENTITY = "场地记录"
    OPERATION_TERM = "确认场地"
    ACTION_HOLD = None
    # 页面与 API 共用的字段定义（必填标记只有这一处来源）。
    FIELD_DEFS = VENUE_FIELDS
    LIST_FIELDS = [field.key for field in VENUE_FIELDS]
    REQUIRED_FIELDS = [field.key for field in VENUE_FIELDS if field.required]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认场地": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]
