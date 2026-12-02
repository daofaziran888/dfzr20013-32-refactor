"""场地进场规则协作接口：共同字段定义、规则版本发布、续办许可、
司机补报卸车区、受理号恢复对账与规则判定。

路由同时挂在 ``/api/entry/...`` 与资源风格的
``/api/transport/{entry_id}/supplement-area`` 下，便于两页与脚本办理。
"""
from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query

from app import entry_domain as domain
from app.schemas import AreaSupplementPayload, PermitPayload, RulePublishPayload
from app.services import service_for

router = APIRouter(prefix="/api", tags=["场地进场规则"])


def _transport_service():
    service = service_for("transport")
    if service is None:  # pragma: no cover - 注册表恒定包含 transport
        raise HTTPException(status_code=404, detail="未知业务模块：transport")
    return service


# -- 共同登记定义（页面与 API 收拢后的唯一字段来源） ------------------------

@router.get("/entry/definition/{module}")
def get_registration_definition(module: str) -> dict:
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    rule = domain.current_rule() if module in domain.FIELD_CATALOGS else None
    return domain.field_definition_payload(
        module,
        service.LIST_FIELDS,
        service.REQUIRED_FIELDS,
        current_rule=domain.rule_summary(rule) if rule else None,
    )


@router.get("/entry/clock")
def get_business_clock() -> dict:
    now = domain.business_now()
    return {
        "now": domain.isoformat(now),
        "timezone": "Asia/Shanghai",
        "env_override": bool(os.environ.get("WORKBENCH_NOW", "").strip()),
        "header_override": domain.CLOCK_OVERRIDE.get() is not None,
        "switch_at": domain.RULE_SWITCH_AT,
    }


@router.get("/entry/scenario")
def get_recovery_scenario() -> dict:
    """剧情恢复总览：13:59 旧单此刻的判定、补南区需求与受理号车号对账。"""
    reconciliation = domain.reconcile_acceptance(domain.SCENARIO_ACCEPT_NO)
    return {
        "scenario_accept_no": domain.SCENARIO_ACCEPT_NO,
        "scenario_plate": "粤A·W5201",
        "accepted_at": "2026-12-02T13:59:00+08:00",
        "switch_at": domain.RULE_SWITCH_AT,
        "clock": get_business_clock(),
        "allowed_paths": [
            {
                "key": "continuation_permit",
                "label": "场地方按该受理号签发续办许可，按 VR-1 旧规则办完",
                "endpoint": "POST /api/entry/permits",
            },
            {
                "key": "supplement_area",
                "label": "保留原受理号，司机补报卸车区（南区）后按 VR-2 办理",
                "endpoint": "POST /api/transport/{entry_id}/supplement-area",
            },
        ],
        "reconciliation": reconciliation,
    }


# -- 场地规则版本：查询 / 场地方发布 ---------------------------------------

@router.get("/entry/rules")
def list_entry_rules() -> dict:
    versions = domain.list_rule_versions()
    current = domain.current_rule()
    return {
        "items": [domain.rule_summary(item) for item in versions],
        "current": domain.rule_summary(current),
        "switch_at": domain.RULE_SWITCH_AT,
        "now": domain.isoformat(domain.business_now()),
    }


@router.get("/entry/rules/{version}")
def get_entry_rule(version: str) -> dict:
    rule = domain.get_rule_version(version)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"未找到场地规则版本：{version}")
    return domain.rule_summary(rule)


@router.post("/entry/rules")
def publish_entry_rule(payload: RulePublishPayload) -> dict:
    # 只有场地方的规则发布口能写规则版本；司机补报走独立端点，无法触及此处。
    rule = domain.publish_rule(
        require_unload_area=payload.require_unload_area,
        required_area=payload.required_area,
        effective_at=payload.effective_at,
        name=payload.name,
        note=payload.note,
        published_by=payload.actor or "场地方",
    )
    return {
        "ok": True,
        "message": f"场地规则已发布为 {rule['version']}（{rule['name']}），"
                   f"自 {rule['effective_at']} 起对新受理车辆生效",
        "rule": domain.rule_summary(rule),
        "items": [domain.rule_summary(item) for item in domain.list_rule_versions()],
    }


# -- 续办许可：场地方按受理号发给在途旧单 ---------------------------------

@router.post("/entry/permits")
def issue_permit(payload: PermitPayload) -> dict:
    try:
        permit = domain.issue_continuation_permit(
            payload.accept_no,
            reason=payload.reason or "",
            issued_by=payload.actor or "场地方",
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc).strip("'")) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "ok": True,
        "message": f"已为受理号 {permit['accept_no']} 签发续办许可 {permit['permit_no']}，"
                   f"该车可按旧规则 {permit['rule_version']} 办完",
        "permit": permit,
    }


@router.get("/entry/permits/{accept_no}")
def list_permits(accept_no: str) -> dict:
    return {"accept_no": accept_no, "items": domain.list_permits(accept_no)}


# -- 受理号恢复对账：先前相同登记是否成功、对应几个车号 ----------------------

@router.get("/entry/acceptance/{accept_no}")
def get_acceptance_reconciliation(accept_no: str) -> dict:
    return domain.reconcile_acceptance(accept_no)


# -- 规则判定只读查询（接待点排车前核对） -----------------------------------

@router.get("/entry/verdict/transport/{entry_id}")
def get_transport_verdict(
    entry_id: int,
    as_of: str | None = Query(default=None, description="可选：判定时刻 ISO 时间"),
) -> dict:
    service = _transport_service()
    verdict = service.verdict_for(entry_id, as_of=as_of)
    if verdict is None:
        raise HTTPException(status_code=404, detail=f"车辆安排 {entry_id} 不存在或已归档")
    return verdict


# -- 司机补报卸车区（资源风格路径 + /entry 别名，同一处理函数） --------------

async def _supplement_area(entry_id: int, payload: AreaSupplementPayload) -> dict:
    service = _transport_service()
    outcome = service.supplement_area(entry_id, payload.area, note=payload.note or "")
    return {
        "ok": outcome.ok,
        "message": outcome.message,
        "entry": outcome.entry,
        "verdict": outcome.verdict,
    }


router.post("/transport/{entry_id}/supplement-area")(_supplement_area)
router.post("/entry/transport/{entry_id}/supplement-area")(_supplement_area)
