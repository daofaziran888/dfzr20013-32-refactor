"""婚庆策划执行平台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.entry_domain import CLOCK_OVERRIDE, parse_business_time
from app.routers import ROUTERS
from app.store import store

app = FastAPI(title="婚庆策划执行平台", version="1.0.0")


class BusinessClockMiddleware:
    """把 ``X-Business-Now`` 请求头注入业务时钟上下文。

    规则按 14:00 切换的时间相关场景可用该头（或 ``WORKBENCH_NOW`` 环境变量）
    把请求时刻拨到 13:59 / 14:00 之后；不传时使用真实上海时区时间。
    纯 ASGI 中间件在同一任务内设置 ContextVar，服务层与路由都能读到。
    """

    def __init__(self, inner_app):
        self.app = inner_app

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http":
            headers = {
                key.decode("latin1").lower(): value.decode("latin1")
                for key, value in scope.get("headers", [])
            }
            raw = headers.get("x-business-now")
            token = CLOCK_OVERRIDE.set(parse_business_time(raw) if raw else None)
            try:
                await self.app(scope, receive, send)
            finally:
                CLOCK_OVERRIDE.reset(token)
        else:
            await self.app(scope, receive, send)


app.add_middleware(BusinessClockMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。entry 路由在 ROUTERS 中排在 resource 前。
for module in ROUTERS:
    app.include_router(module.router)
