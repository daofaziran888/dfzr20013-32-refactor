"""业务路由汇总：进场规则协作路由先注册，通用资源路由按模块 key 分派。"""
from __future__ import annotations

from app.routers import entry, resource

# 元素为路由模块，main 中以 ``module.router`` 挂载。
# entry 提供 /api/entry/* 与 /api/transport/{id}/supplement-area 等固定路径，
# 必须先于 resource 的 /api/{module}/{entry_id} 动态路由注册。
ROUTERS = [entry, resource]
