"""场地进场规则的唯一业务定义（页面与 API 共用）。

职责收拢：

1. ``FIELD_CATALOGS`` 是场地面审 / 婚车调度登记表的字段与基线必填定义，
   后端服务据此做服务端校验，``GET /api/entry/definition/{module}`` 据此
   向页面输出同一份定义，前端不再用 ``fields.slice(0, 3)`` 各写一遍必填判断。
2. 场地负责发布、排车共用的进场规则是**版本化**的（``RULES_STATE_KEY``）：
   每个版本带生效时间与动态必填字段（如 14:00 起要求 ``卸车区``）。
   登记时锁定当时版本写入回执；排车确认时由 :func:`adjudicate_transport`
   给出“此时能否进场 / 还缺什么”的规则判定。
3. 13:59 已受理的旧单有两条合规出路：场地方按单签发的续办许可
   （按旧版本办完），或保留原受理号由司机补报卸车区（按新版本补齐）。

本模块只依赖 store，不依赖 FastAPI / 路由，便于服务层与脚本直接复用。
"""
from __future__ import annotations

import os
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.store import store

SHANGHAI_TZ = timezone(timedelta(hours=8))

# 请求级业务时钟覆盖：由 ASGI 中间件从 ``X-Business-Now`` 头注入，
# 测试/演练可以把“现在”拨到 13:59 或 14:00 之后；未设置时读
# ``WORKBENCH_NOW`` 环境变量，再回落到上海时区真实时钟。
CLOCK_OVERRIDE: ContextVar[datetime | None] = ContextVar(
    "business_clock_override", default=None
)

RULES_STATE_KEY = "entry_rule_versions_v1"
PERMITS_STATE_KEY = "entry_continuation_permits_v1"
ACCEPT_SEQ_STATE_KEY = "accept_number_seq_v1"

UNLOAD_FIELD = "卸车区"
PLATE_FIELD = "车号"
ACCEPT_NO_FIELD = "受理号"

# 故事中的固定切换点与 13:59 旧单受理号，供种子数据与演练脚本对齐。
RULE_SWITCH_AT = "2026-12-02T14:00:00+08:00"
SCENARIO_ACCEPT_NO = "SL-20261202-1359-01"
SOUTH_AREA = "南区"

# 婚车登记的基线必填项（重构前 TransportService.REQUIRED_FIELDS 的同一份定义）。
TRANSPORT_BASE_REQUIRED = ["车辆型号", "司机安排", "接送路线"]
VENUE_BASE_REQUIRED = ["场地名称", "可用档期", "容纳人数"]


# ---------------------------------------------------------------------------
# 时间
# ---------------------------------------------------------------------------

def parse_business_time(value: str | datetime | None) -> datetime | None:
    """把 ISO 字符串 / ``YYYY-MM-DD HH:MM`` 解析为上海时区aware时间。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M"):
                try:
                    dt = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            else:
                raise ValueError(f"无法解析业务时间：{value!r}")
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=SHANGHAI_TZ)
    return dt.astimezone(SHANGHAI_TZ)


def business_now() -> datetime:
    override = CLOCK_OVERRIDE.get()
    if override is not None:
        return override.astimezone(SHANGHAI_TZ)
    env_value = os.environ.get("WORKBENCH_NOW", "").strip()
    if env_value:
        parsed = parse_business_time(env_value)
        if parsed is not None:
            return parsed
    return datetime.now(SHANGHAI_TZ)


def isoformat(dt: datetime) -> str:
    return dt.astimezone(SHANGHAI_TZ).isoformat(timespec="seconds")


# ---------------------------------------------------------------------------
# 登记表字段定义（页面与 API 的共同定义）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class FieldDef:
    key: str
    label: str
    required: bool = False
    # rule_controlled=True 表示该字段是否必填由场地规则版本动态决定，
    # 基线定义里先保持非必填，规则启用后由判定结果升级为必填。
    rule_controlled: bool = False
    placeholder: str = ""
    help_text: str = ""
    # 系统生成字段（如受理号）：页面只读展示，服务端在受理时落值。
    readonly: bool = False

    def to_dict(self, *, required_now: bool | None = None) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "required": self.required if required_now is None else required_now,
            "base_required": self.required,
            "rule_controlled": self.rule_controlled,
            "placeholder": self.placeholder,
            "help": self.help_text,
            "readonly": self.readonly,
        }


# 场地面审登记字段：顺序与重构前 LIST_FIELDS 完全一致，前三项为基线必填。
VENUE_FIELDS: list[FieldDef] = [
    FieldDef("场地名称", "场地名称", True, placeholder="如：云栖宴会厅"),
    FieldDef("可用档期", "可用档期", True, placeholder="如：2026-12-02 全天"),
    FieldDef("容纳人数", "容纳人数", True, placeholder="如：300 人"),
    FieldDef("设施清单", "设施清单", placeholder="如：舞台、音响、停车区"),
    FieldDef("登记编号", "登记编号", placeholder="留空则沿用平台编号"),
    FieldDef("负责人", "负责人", placeholder="场地对接人"),
    FieldDef("生效版本", "生效版本", placeholder="如：VR-1"),
    FieldDef("备注说明", "备注说明", placeholder="面审备注"),
]

# 婚车调度（车辆进场登记）字段：保留原八项与原前三项必填，
# 新增「车号」（受理号对账用）与规则受控的「卸车区」。
TRANSPORT_FIELDS: list[FieldDef] = [
    FieldDef("车辆型号", "车辆型号", True, placeholder="如：奔驰 S600 头车"),
    FieldDef("司机安排", "司机安排", True, placeholder="如：王师傅 138****1359"),
    FieldDef("接送路线", "接送路线", True, placeholder="如：锦江宾馆 → 婚礼现场"),
    FieldDef("到达时间", "到达时间", placeholder="如：2026-12-02 13:55"),
    FieldDef(PLATE_FIELD, "车号", placeholder="如：粤A·W5201（车牌号码）"),
    FieldDef(
        UNLOAD_FIELD,
        "卸车区",
        rule_controlled=True,
        placeholder="如：南区",
        help_text="场地方发布进场规则后，新受理车辆必须填写卸车区",
    ),
    FieldDef("登记编号", "登记编号", placeholder="留空则沿用平台编号"),
    FieldDef(
        ACCEPT_NO_FIELD,
        ACCEPT_NO_FIELD,
        readonly=True,
        placeholder="提交登记后自动生成受理号",
        help_text="受理回执编号，断线恢复与车号对账都按它查询",
    ),
    FieldDef("负责人", "负责人", placeholder="调度负责人"),
    FieldDef("生效版本", "生效版本", placeholder="登记时所用场地规则版本"),
    FieldDef("备注说明", "备注说明", placeholder="调度备注"),
]

FIELD_CATALOGS: dict[str, list[FieldDef]] = {
    "venue": VENUE_FIELDS,
    "transport": TRANSPORT_FIELDS,
}


def field_definition_payload(
    module: str,
    list_fields: list[str],
    required_fields: list[str],
    *,
    current_rule: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """组装给页面的登记字段定义。

    有富目录的模块使用 :data:`FIELD_CATALOGS`；其余 16 个模块由服务的
    ``LIST_FIELDS / REQUIRED_FIELDS`` 合成，保证全平台只有一份必填定义来源。
    """
    catalog = FIELD_CATALOGS.get(module)
    dynamic_required = set((current_rule or {}).get("required_fields", []))
    if catalog is not None:
        fields = []
        for spec in catalog:
            required_now = spec.required or (
                spec.rule_controlled and spec.key in dynamic_required
            )
            fields.append(spec.to_dict(required_now=required_now))
    else:
        fields = [
            FieldDef(key=name, label=name, required=name in required_fields).to_dict()
            for name in list_fields
        ]
    return {
        "module": module,
        "fields": fields,
        "required_fields": [f["key"] for f in fields if f["required"]],
        "base_required_fields": list(required_fields),
        "rule": current_rule,
    }


# ---------------------------------------------------------------------------
# 场地进场规则版本（场地方发布，排车共用；只追加，不改写历史版本）
# ---------------------------------------------------------------------------

def _default_rule_versions() -> list[dict[str, Any]]:
    return [
        {
            "version": "VR-1",
            "name": "基础进场规则（旧版）",
            "effective_at": "2026-01-01T00:00:00+08:00",
            "require_unload_area": False,
            "required_area": None,
            "required_fields": [],
            "published_by": "场地方",
            "note": "切换前的进场规则：车辆登记沿用原字段与原回执，不要求卸车区。",
        },
        {
            "version": "VR-2",
            "name": "临时卸车区规则（南区）",
            "effective_at": RULE_SWITCH_AT,
            "require_unload_area": True,
            "required_area": SOUTH_AREA,
            "required_fields": [UNLOAD_FIELD],
            "published_by": "场地方",
            "note": (
                "场地方临时要求：2026-12-02 14:00 起新受理的进场车辆必须填写卸车区，"
                "本场临时指定卸车区为南区。13:59 及以前已受理的旧单，"
                "可凭按单签发的续办许可按 VR-1 办完，也可保留原受理号补报南区。"
            ),
        },
    ]


def ensure_rule_versions() -> list[dict[str, Any]]:
    versions = store.get_state(RULES_STATE_KEY)
    if not versions:
        versions = _default_rule_versions()
        store.set_state(RULES_STATE_KEY, versions)
    return sorted(versions, key=lambda item: item["effective_at"])


def list_rule_versions() -> list[dict[str, Any]]:
    return ensure_rule_versions()


def get_rule_version(version: str | None) -> dict[str, Any] | None:
    if not version:
        return None
    return next((item for item in list_rule_versions() if item["version"] == version), None)


def rule_for_time(moment: datetime | None) -> dict[str, Any]:
    """返回某一时刻适用的规则版本（生效时间 <= moment 的最新版本）。"""
    versions = list_rule_versions()
    if moment is None:
        moment = business_now()
    applicable = [
        item for item in versions
        if parse_business_time(item["effective_at"]) <= moment
    ]
    if not applicable:
        return versions[0]
    return max(applicable, key=lambda item: (item["effective_at"], item["version"]))


def current_rule() -> dict[str, Any]:
    return rule_for_time(business_now())


def rule_summary(rule: dict[str, Any]) -> dict[str, Any]:
    """规则的对外精简快照（写入回执 / 判定 / 页面定义）。"""
    return {
        "version": rule["version"],
        "name": rule["name"],
        "effective_at": rule["effective_at"],
        "require_unload_area": bool(rule.get("require_unload_area")),
        "required_area": rule.get("required_area"),
        "required_fields": list(rule.get("required_fields", [])),
        "published_by": rule.get("published_by", "场地方"),
        "note": rule.get("note", ""),
    }


def publish_rule(
    *,
    require_unload_area: bool,
    required_area: str | None = None,
    effective_at: str | datetime | None = None,
    name: str | None = None,
    note: str | None = None,
    published_by: str = "场地方",
) -> dict[str, Any]:
    """场地方发布（或更新）必填区域规则；始终追加为不可变新版本。

    司机侧接口没有任何调用本函数的路径——只有场地方能更新必填区域。
    """
    versions = list_rule_versions()
    numeric = [
        int(item["version"].removeprefix("VR-"))
        for item in versions
        if item.get("version", "").startswith("VR-")
        and item["version"].removeprefix("VR-").isdigit()
    ]
    next_no = (max(numeric, default=0) + 1)
    moment = parse_business_time(effective_at) or business_now()
    area = (required_area or "").strip() or None
    required_fields = [UNLOAD_FIELD] if require_unload_area else []
    if require_unload_area and area:
        default_name = f"卸车区规则（{area}）"
    elif require_unload_area:
        default_name = "卸车区规则（区域待指定）"
    else:
        default_name = "基础进场规则（不要求卸车区）"
    rule = {
        "version": f"VR-{next_no}",
        "name": (name or default_name).strip(),
        "effective_at": isoformat(moment),
        "require_unload_area": bool(require_unload_area),
        "required_area": area,
        "required_fields": required_fields,
        "published_by": published_by or "场地方",
        "note": (note or "").strip(),
        "published_at": isoformat(business_now()),
    }
    versions.append(rule)
    store.set_state(RULES_STATE_KEY, versions)
    return rule


# ---------------------------------------------------------------------------
# 续办许可：场地方按“受理号”发给在途旧单，允许按旧规则办完
# ---------------------------------------------------------------------------

def list_permits(accept_no: str | None = None) -> list[dict[str, Any]]:
    permits = store.get_state(PERMITS_STATE_KEY) or []
    if accept_no:
        return [item for item in permits if item.get("accept_no") == accept_no]
    return permits


def find_active_permit(accept_no: str) -> dict[str, Any] | None:
    active = [
        item for item in list_permits(accept_no)
        if item.get("status") == "有效"
    ]
    return active[-1] if active else None


def _find_transport_by_accept(accept_no: str) -> dict[str, Any] | None:
    for row in store.rows("transport"):
        if str(row.get(ACCEPT_NO_FIELD) or "") == accept_no:
            return row
        if str(row.get("登记编号") or "") == accept_no:
            return row
    return None


def issue_continuation_permit(
    accept_no: str,
    reason: str = "",
    issued_by: str = "场地方",
) -> dict[str, Any]:
    """为指定受理号的旧单签发续办许可，并把许可号回写到车辆记录。"""
    accept_no = accept_no.strip()
    if not accept_no:
        raise ValueError("续办许可必须指定受理号")
    entry = _find_transport_by_accept(accept_no)
    if entry is None:
        raise KeyError(f"未找到受理号为 {accept_no} 的车辆登记")

    accepted_at = parse_business_time(
        entry.get("accepted_at") or entry.get("受理时间")
    )
    rule_version = entry.get("rule_version") or (
        rule_for_time(accepted_at)["version"] if accepted_at else "VR-1"
    )
    now = business_now()
    permits = list_permits()
    seq = len(permits) + 1
    permit = {
        "permit_no": f"XK-{now.strftime('%Y%m%d')}-{seq:03d}",
        "accept_no": accept_no,
        "entry_id": entry.get("id"),
        "rule_version": rule_version,
        "reason": (reason or "在规则切换时已受理、尚未办结，准予按原规则续办").strip(),
        "issued_by": issued_by or "场地方",
        "issued_at": isoformat(now),
        "status": "有效",
    }
    permits.append(permit)
    store.set_state(PERMITS_STATE_KEY, permits)

    # 回写车辆行，使列表/详情与判定都能看到该单的续办许可。
    with store.edit("transport"):
        current = store.find("transport", entry["id"])
        if current is not None:
            current["continuation_permit"] = permit["permit_no"]
            current["continuation_permit_detail"] = permit
    return permit


# ---------------------------------------------------------------------------
# 受理号 / 回执
# ---------------------------------------------------------------------------

def allocate_accept_no(moment: datetime | None = None) -> str:
    """生成可读且单调的受理号：SL-YYYYMMDD-HHMM-序号。"""
    moment = moment or business_now()
    seq = int(store.get_state(ACCEPT_SEQ_STATE_KEY, 0) or 0) + 1
    store.set_state(ACCEPT_SEQ_STATE_KEY, seq)
    return f"SL-{moment.strftime('%Y%m%d-%H%M')}-{seq:03d}"


def build_registration_receipt(entry: dict[str, Any], rule: dict[str, Any]) -> dict[str, Any]:
    """登记动作原回执的业务附件：受理号 + 当时所用场地规则快照。"""
    return {
        "accept_no": entry.get(ACCEPT_NO_FIELD),
        "entry_id": entry.get("id"),
        "module": "transport",
        "entity": "车辆安排",
        "registered_at": entry.get("受理时间"),
        "rule_version": rule["version"],
        "rule_name": rule["name"],
        "rule_effective_at": rule["effective_at"],
        "required_fields_at_registration": list(rule.get("required_fields", [])),
        "replay": bool(entry.get("_replay")),
    }


# ---------------------------------------------------------------------------
# 规则判定：排车确认消费的场地规则判定
# ---------------------------------------------------------------------------

def _is_blank(value: Any) -> bool:
    return value is None or str(value).strip() == ""


def adjudicate_transport(
    entry: dict[str, Any],
    as_of: datetime | str | None = None,
) -> dict[str, Any]:
    """判定一辆车在某个时刻能否进场（供排车确认与只读判定接口共用）。

    判定优先级：

    * 该受理号持有场地方签发的有效续办许可 → 按许可载明的旧规则版本核验；
    * 无受理元数据的历史示例行 → 视为旧规则登记（保持原行为）；
    * 其余新登记 → 按确认时刻当前生效的场地规则核验，
      司机补报卸车区后即满足新版本。
    """
    moment = parse_business_time(as_of) if isinstance(as_of, str) else (as_of or business_now())
    if moment is None:
        moment = business_now()

    accept_no = str(entry.get(ACCEPT_NO_FIELD) or entry.get("accept_no") or "").strip()
    accepted_at = parse_business_time(entry.get("accepted_at") or entry.get("受理时间"))
    accepted_rule = get_rule_version(entry.get("rule_version"))
    if accepted_rule is None and accepted_at is not None:
        accepted_rule = rule_for_time(accepted_at)
    if accepted_rule is None:
        accepted_rule = get_rule_version("VR-1")

    current = rule_for_time(moment)
    permit = find_active_permit(accept_no) if accept_no else None

    has_acceptance_meta = bool(accept_no or entry.get("accepted_at") or entry.get("rule_version"))
    if permit is not None:
        basis = "continuation_permit"
        applicable = get_rule_version(permit.get("rule_version")) or accepted_rule or current
    elif not has_acceptance_meta:
        basis = "legacy_original"
        applicable = accepted_rule or get_rule_version("VR-1") or current
    else:
        basis = "current_rule"
        applicable = current

    baseline_missing = [
        field for field in TRANSPORT_BASE_REQUIRED if _is_blank(entry.get(field))
    ]
    dynamic_missing = [
        field for field in applicable.get("required_fields", [])
        if _is_blank(entry.get(field))
    ]
    missing_fields = baseline_missing + dynamic_missing

    required_area = applicable.get("required_area")
    area_value = entry.get(UNLOAD_FIELD)
    warnings: list[str] = []
    if (
        applicable.get("require_unload_area")
        and required_area
        and not _is_blank(area_value)
        and str(area_value).strip() != str(required_area).strip()
    ):
        warnings.append(
            f"卸车区填报为「{str(area_value).strip()}」，"
            f"场地当前指定区域为「{required_area}」，请接待点核对"
        )

    can_enter = not missing_fields
    if can_enter and basis == "current_rule" and current.get("require_unload_area"):
        summary = (
            f"按当前场地规则 {current['version']}（{current['name']}）核验通过，"
            f"卸车区已报：{str(area_value).strip() or '—'}"
        )
    elif can_enter and basis == "continuation_permit":
        summary = (
            f"凭续办许可 {permit['permit_no']} 按旧规则 "
            f"{applicable['version']} 办完，无需补报卸车区"
        )
    elif can_enter and basis == "legacy_original":
        summary = "历史登记按原规则核验通过，保留原有办理行为"
    else:
        hints = "、".join(missing_fields)
        if UNLOAD_FIELD in dynamic_missing and required_area:
            summary = (
                f"当前场地规则 {current['version']} 要求新进场车辆填写卸车区"
                f"（临时指定 {required_area}），该车尚未补报，需补「{required_area}」"
            )
        else:
            summary = f"场地规则核验未通过，缺少：{hints}"

    block_reason = "" if can_enter else summary

    return {
        "module": "transport",
        "entry_id": entry.get("id"),
        "accept_no": accept_no or None,
        "as_of": isoformat(moment),
        "basis": basis,
        "can_enter": can_enter,
        "block_reason": block_reason,
        "summary": summary,
        "missing_fields": missing_fields,
        "baseline_missing": baseline_missing,
        "dynamic_missing": dynamic_missing,
        "supplement_fields": dynamic_missing,
        "required_area": required_area,
        "area_value": (str(area_value).strip() if not _is_blank(area_value) else ""),
        "current_rule": rule_summary(current),
        "accepted_rule": rule_summary(accepted_rule) if accepted_rule else None,
        "applicable_rule": rule_summary(applicable),
        "permit": permit,
        "warnings": warnings,
    }


def reconcile_acceptance(accept_no: str) -> dict[str, Any]:
    """断线恢复对账：查同一受理号下的登记是否成功、对应几个车号。"""
    accept_no = accept_no.strip()
    rows = [
        row for row in store.rows("transport")
        if str(row.get(ACCEPT_NO_FIELD) or "") == accept_no
        or str(row.get("登记编号") or "") == accept_no
        or str((row.get("registration_receipt") or {}).get("accept_no") or "") == accept_no
    ]
    plates = sorted({
        str(row.get(PLATE_FIELD)).strip()
        for row in rows
        if not _is_blank(row.get(PLATE_FIELD))
    })
    permits = list_permits(accept_no)
    primary = rows[0] if rows else None
    verdict = adjudicate_transport(primary) if primary is not None else None
    return {
        "accept_no": accept_no,
        "found": bool(rows),
        "vehicle_count": len(rows),
        "plate_numbers": plates,
        "permit_count": len(permits),
        "permits": permits,
        "registrations": [
            {
                "id": row.get("id"),
                "status": row.get("status"),
                "车号": row.get(PLATE_FIELD, ""),
                "车辆型号": row.get("车辆型号", ""),
                "司机安排": row.get("司机安排", ""),
                "卸车区": row.get(UNLOAD_FIELD, ""),
                "受理时间": row.get("受理时间", ""),
                "rule_version": row.get("rule_version", ""),
                "continuation_permit": row.get("continuation_permit"),
                "idempotency_key": row.get("idempotency_key", ""),
            }
            for row in rows
        ],
        "verdict": verdict,
    }
