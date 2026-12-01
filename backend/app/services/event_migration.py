"""灾害事件旧编号迁移（换号）领域服务。

背景：各县旧系统各自用库内数字编号（甲乙两县都有「1号事件」），跨县合并后
旧号必然重号。本服务把旧引用迁移到全局唯一的稳定事件编号，并出具「事件换号
对照联」，让历史调度可以回查来源，新派单一律使用稳定编号。

核心规则：
- 稳定编号全局唯一（EVT-000001 形式），同一「签发地 + 旧号」反复迁移只建一次对照；
- 存量队伍出动按确定来源迁移；来源不足的保留旧记录并置「待核」，不得并到同名灾害；
- 旧号查询保持兼容，必须带签发地，返回来源、原导入凭据、新号与出动回查；
- 待核单补核后才继续办理；切换期确认响应的联动保持幂等，不重复生成调度单。
"""
from __future__ import annotations

from typing import Any

from app.store import store

MAPPING_MODULE = "event_number_mapping"
LEGACY_MODULE = "legacy_team_deploy"
DEPLOY_MODULE = "team_deploy"
EVENT_MODULE = "disaster_event"

STABLE_PREFIX = "EVT-"

# 存量出动记录的迁移状态
STATUS_PENDING_MIGRATION = "待迁移"   # 来源已确定，等待按对照联迁移
STATUS_MIGRATED = "已迁移"           # 已生成关联稳定事件的新调度单
STATUS_PENDING_VERIFY = "待核"       # 来源不足，保留旧记录，禁止并入同名灾害


def _next_id(module: str) -> int:
    rows = store.rows(module)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _next_stable_event_no() -> str:
    """生成全局唯一、不复用的稳定事件编号。"""
    numbers: list[int] = []
    for row in store.rows(MAPPING_MODULE):
        no = str(row.get("stable_event_no", ""))
        if no.startswith(STABLE_PREFIX):
            try:
                numbers.append(int(no[len(STABLE_PREFIX):]))
            except ValueError:
                continue
    return f"{STABLE_PREFIX}{max(numbers, default=0) + 1:06d}"


def find_mapping(source_county: str, legacy_event_no: int) -> dict[str, Any] | None:
    """按「签发地 + 旧号」定位唯一一条换号对照。"""
    for row in store.rows(MAPPING_MODULE):
        if (
            row.get("source_county") == source_county
            and int(row.get("legacy_event_no", -1)) == int(legacy_event_no)
        ):
            return row
    return None


def _require(values: dict[str, Any], fields: list[str]) -> list[str]:
    return [f for f in fields if not str(values.get(f) or "").strip()]


# --------------------------------------------------------------------------- #
# 1. 旧事件导入：建立稳定新号与换号对照联（幂等）
# --------------------------------------------------------------------------- #
def import_legacy_event(payload: dict[str, Any]) -> dict[str, Any]:
    """导入一个县的旧灾害事件，分配稳定事件编号并登记对照联。

    同一签发地的同一旧号重复导入时，沿用既有对照，不重复建号、不重复建档。
    """
    source_county = str(payload.get("source_county") or "").strip()
    legacy_event_no = payload.get("legacy_event_no")
    disaster_name = str(payload.get("disaster_name") or "").strip()
    import_credential = str(payload.get("import_credential") or "").strip()

    missing = []
    if not source_county:
        missing.append("source_county")
    if legacy_event_no in (None, ""):
        missing.append("legacy_event_no")
    if not disaster_name:
        missing.append("disaster_name")
    if not import_credential:
        missing.append("import_credential")
    if missing:
        return {"error": f"缺少必填字段：{'、'.join(missing)}"}
    try:
        legacy_event_no = int(legacy_event_no)
    except (TypeError, ValueError):
        return {"error": "legacy_event_no 必须是旧系统的整数编号"}

    # 幂等：已有对照直接返回，绝不重复生成新号。
    existed = find_mapping(source_county, legacy_event_no)
    if existed is not None:
        return {
            "ok": True,
            "created": False,
            "message": f"{source_county}旧号{legacy_event_no}已迁移，沿用既有对照联，不重复建号",
            "mapping": dict(existed),
        }

    stable_event_no = _next_stable_event_no()
    events = store.rows(EVENT_MODULE)
    event_id = _next_id(EVENT_MODULE)
    event = {
        "id": event_id,
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "灾害名称": disaster_name,
        "灾害类型": str(payload.get("disaster_type") or "未分类灾害").strip(),
        "发生地点": str(payload.get("location") or source_county).strip(),
        "发生时间": str(payload.get("occurred_at") or "").strip(),
        "影响范围": str(payload.get("impact_area") or "").strip(),
        "预警等级": str(payload.get("warning_level") or "").strip(),
        "事件状态": "草稿",
        "备注说明": (
            f"跨县合并迁移建档：来源{source_county}旧号{legacy_event_no}，"
            f"原导入凭据「{import_credential}」"
        ),
        # 迁移治理字段：稳定编号与来源溯源
        "stable_event_no": stable_event_no,
        "source_county": source_county,
        "legacy_event_no": legacy_event_no,
        "import_credential": import_credential,
    }
    events.append(event)

    mapping = {
        "id": _next_id(MAPPING_MODULE),
        "stable_event_no": stable_event_no,
        "disaster_event_id": event_id,
        "source_county": source_county,
        "legacy_event_no": legacy_event_no,
        "disaster_name": disaster_name,
        "import_credential": import_credential,
        "status": "已换号",
    }
    store.rows(MAPPING_MODULE).append(mapping)
    return {
        "ok": True,
        "created": True,
        "message": f"{source_county}旧号{legacy_event_no}已换号为{stable_event_no}",
        "mapping": dict(mapping),
    }


# --------------------------------------------------------------------------- #
# 2. 旧队伍出动导入：确定来源待迁移，来源不足则待核
# --------------------------------------------------------------------------- #
def import_legacy_deploy(payload: dict[str, Any]) -> dict[str, Any]:
    """导入一笔县旧系统的存量队伍出动记录。

    source_confirmed 为真表示来源可确定（先挂「待迁移」）；为假表示来源不足，
    保留旧记录置「待核」，不关联任何灾害，更不能按同名灾害合并。
    """
    source_county = str(payload.get("source_county") or "").strip()
    legacy_event_no = payload.get("legacy_event_no")
    team_name = str(payload.get("队伍名称") or "").strip()
    import_credential = str(payload.get("import_credential") or "").strip()

    missing = []
    if not source_county:
        missing.append("source_county")
    if legacy_event_no in (None, ""):
        missing.append("legacy_event_no")
    if not team_name:
        missing.append("队伍名称")
    if not import_credential:
        missing.append("import_credential")
    if missing:
        return {"error": f"缺少必填字段：{'、'.join(missing)}"}
    try:
        legacy_event_no = int(legacy_event_no)
    except (TypeError, ValueError):
        return {"error": "legacy_event_no 必须是旧系统的整数编号"}

    source_confirmed = bool(payload.get("source_confirmed", False))
    status = STATUS_PENDING_MIGRATION if source_confirmed else STATUS_PENDING_VERIFY

    legacy = {
        "id": _next_id(LEGACY_MODULE),
        "source_county": source_county,
        "legacy_event_no": legacy_event_no,
        "队伍名称": team_name,
        "出动人数": payload.get("出动人数"),
        "装备清单": str(payload.get("装备清单") or "").strip(),
        "出动时间": str(payload.get("出动时间") or "").strip(),
        "目标区域": str(payload.get("目标区域") or "").strip(),
        "负责人": str(payload.get("负责人") or "").strip(),
        "import_credential": import_credential,
        "source_confirmed": source_confirmed,
        "status": status,
        # 迁移前不关联任何新事件，杜绝按同名灾害误并
        "disaster_event_id": None,
        "mapping_id": None,
        "migrated_at": None,
        "verify_note": str(payload.get("verify_note") or "").strip(),
    }
    store.rows(LEGACY_MODULE).append(legacy)
    return {
        "ok": True,
        "message": (
            f"旧出动记录已登记（{source_county}旧号{legacy_event_no}），状态：{status}"
            + ("" if source_confirmed else "，来源不足待核，暂不并入任何灾害")
        ),
        "legacy_deploy": dict(legacy),
    }


# --------------------------------------------------------------------------- #
# 3. 迁移：按对照联把确定来源的存量出动生成新调度单（幂等）
# --------------------------------------------------------------------------- #
def _migrate_one(legacy: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    """把单笔待迁移旧出动落成关联稳定事件的新调度单。"""
    event_id = int(mapping["disaster_event_id"])
    deploy = {
        "id": _next_id(DEPLOY_MODULE),
        # 新派单一律挂稳定事件的主键，唯一归属一个事件
        "disaster_event_id": event_id,
        "队伍名称": legacy.get("队伍名称"),
        "出动人数": legacy.get("出动人数"),
        "装备清单": legacy.get("装备清单"),
        "出动时间": legacy.get("出动时间"),
        "目标区域": legacy.get("目标区域"),
        "负责人": legacy.get("负责人"),
        "调度状态": "草稿",
        "status": "草稿",
        "pending": True,
        "abnormal": False,
        "备注说明": (
            f"旧号迁移：来源{legacy['source_county']}旧号{legacy['legacy_event_no']}"
            f"→{mapping['stable_event_no']}；原导入凭据「{legacy['import_credential']}」"
        ),
        # 溯源字段，保证新号仍能核对过去的出动与凭据
        "stable_event_no": mapping["stable_event_no"],
        "legacy_source_county": legacy["source_county"],
        "legacy_event_no": legacy["legacy_event_no"],
        "legacy_credential": legacy["import_credential"],
        "legacy_deploy_id": legacy["id"],
    }
    store.rows(DEPLOY_MODULE).append(deploy)

    legacy["status"] = STATUS_MIGRATED
    legacy["disaster_event_id"] = event_id
    legacy["mapping_id"] = mapping["id"]
    legacy["migrated_at"] = mapping["stable_event_no"]
    return deploy


def migrate_legacy_records(
    source_county: str | None = None,
    legacy_event_no: int | None = None,
) -> dict[str, Any]:
    """把「待迁移」的存量出动按换号对照联落成新调度单。

    - 只处理来源确定的待迁移记录；「待核」记录一律跳过、保留旧记录；
    - 已迁移记录不重复生成（对照联复用、调度单只生成一次）；
    - 可按签发地+旧号限定范围，不带条件则全量迁移。
    """
    migrated: list[dict[str, Any]] = []
    skipped_pending: list[dict[str, Any]] = []
    missing_mapping: list[dict[str, Any]] = []
    mappings_used: set[int] = set()

    for legacy in store.rows(LEGACY_MODULE):
        if source_county and legacy.get("source_county") != source_county:
            continue
        if legacy_event_no is not None and int(legacy.get("legacy_event_no", -1)) != int(legacy_event_no):
            continue
        if legacy.get("status") == STATUS_MIGRATED:
            # 幂等：已迁移的不重复出单，仅登记复用的对照联。
            if legacy.get("mapping_id") is not None:
                mappings_used.add(int(legacy["mapping_id"]))
            continue
        if legacy.get("status") == STATUS_PENDING_VERIFY:
            skipped_pending.append({"id": legacy["id"], "reason": "来源待核，保留旧记录"})
            continue
        if legacy.get("status") != STATUS_PENDING_MIGRATION:
            continue

        mapping = find_mapping(
            str(legacy["source_county"]), int(legacy["legacy_event_no"]))
        if mapping is None:
            # 来源虽自称确定，但系统里没有对照联，不能猜并，转待核。
            legacy["status"] = STATUS_PENDING_VERIFY
            legacy["verify_note"] = "缺少事件换号对照联，转待核"
            missing_mapping.append({"id": legacy["id"], "reason": "无换号对照联，转待核"})
            skipped_pending.append({"id": legacy["id"], "reason": "无换号对照联，转待核"})
            continue

        deploy = _migrate_one(legacy, mapping)
        mappings_used.add(int(mapping["id"]))
        migrated.append({
            "legacy_deploy_id": legacy["id"],
            "team_deploy_id": deploy["id"],
            "stable_event_no": mapping["stable_event_no"],
            "disaster_event_id": deploy["disaster_event_id"],
        })

    return {
        "ok": True,
        "migrated_deploys": len(migrated),
        "migrated": migrated,
        "mappings_used": len(mappings_used),
        "skipped_pending": skipped_pending,
        "missing_mapping": missing_mapping,
        "message": (
            f"迁移完成：新生成调度单{len(migrated)}笔，"
            f"复用对照联{len(mappings_used)}条，待核跳过{len(skipped_pending)}笔"
        ),
    }


# --------------------------------------------------------------------------- #
# 4. 待核补核：来源更正后继续办理
# --------------------------------------------------------------------------- #
def verify_pending_deploy(
    legacy_deploy_id: int,
    source_county: str,
    legacy_event_no: int,
    verify_note: str = "",
) -> dict[str, Any]:
    """对来源待核的旧出动补核来源，随后继续办理（落新调度单）。"""
    legacy = store.find(LEGACY_MODULE, legacy_deploy_id)
    if legacy is None:
        return {"error": f"旧出动记录 {legacy_deploy_id} 不存在"}
    if legacy.get("status") != STATUS_PENDING_VERIFY:
        return {"error": f"记录 {legacy_deploy_id} 状态为{legacy.get('status')}，无需补核"}

    mapping = find_mapping(source_county, int(legacy_event_no))
    if mapping is None:
        return {
            "error": (
                f"补核失败：{source_county}旧号{legacy_event_no}尚无换号对照联，"
                "请先导入旧事件建立对照，记录继续保留待核"
            )
        }

    # 来源更正：更新为确定来源，仍只归属对照联指向的唯一事件。
    legacy["source_county"] = source_county
    legacy["legacy_event_no"] = int(legacy_event_no)
    legacy["source_confirmed"] = True
    legacy["verify_note"] = verify_note or "来源补核确认"
    legacy["status"] = STATUS_PENDING_MIGRATION

    deploy = _migrate_one(legacy, mapping)
    return {
        "ok": True,
        "message": (
            f"记录 {legacy_deploy_id} 已补核并继续办理，归属"
            f"{mapping['stable_event_no']}，生成调度单{deploy['id']}"
        ),
        "legacy_deploy": dict(legacy),
        "team_deploy_id": deploy["id"],
        "stable_event_no": mapping["stable_event_no"],
    }


# --------------------------------------------------------------------------- #
# 5. 旧号兼容查询：带签发地回查来源、新号、凭据与出动记录
# --------------------------------------------------------------------------- #
def lookup_legacy_event(source_county: str, legacy_event_no: int) -> dict[str, Any]:
    """旧编号兼容查询：凭「签发地 + 旧号」回查唯一事件的换号结果。"""
    mapping = find_mapping(source_county, int(legacy_event_no))
    if mapping is None:
        return {
            "error": (
                f"未找到{source_county}旧号{legacy_event_no}的换号对照联，"
                "无法定位来源事件"
            )
        }

    deploys = []
    migrated_count = 0
    pending_count = 0
    for legacy in store.rows(LEGACY_MODULE):
        if (
            legacy.get("source_county") == source_county
            and int(legacy.get("legacy_event_no", -1)) == int(legacy_event_no)
        ):
            deploys.append({
                "legacy_deploy_id": legacy.get("id"),
                "队伍名称": legacy.get("队伍名称"),
                "status": legacy.get("status"),
                "disaster_event_id": legacy.get("disaster_event_id"),
                "import_credential": legacy.get("import_credential"),
            })
            if legacy.get("status") == STATUS_MIGRATED:
                migrated_count += 1
            if legacy.get("status") == STATUS_PENDING_VERIFY:
                pending_count += 1

    # 新系统里实际生成的调度单（含历史迁移单与切换后新派单）
    current_deploys = [
        {
            "team_deploy_id": row.get("id"),
            "队伍名称": row.get("队伍名称"),
            "status": row.get("status"),
            "stable_event_no": row.get("stable_event_no", mapping["stable_event_no"]),
        }
        for row in store.rows(DEPLOY_MODULE)
        if row.get("disaster_event_id") == mapping["disaster_event_id"]
    ]

    return {
        "ok": True,
        "query": {"source_county": source_county, "legacy_event_no": int(legacy_event_no)},
        "来源签发地": source_county,
        "legacy_event_no": int(legacy_event_no),
        "stable_event_no": mapping["stable_event_no"],
        "disaster_event_id": mapping["disaster_event_id"],
        "disaster_name": mapping["disaster_name"],
        "import_credential": mapping["import_credential"],
        "legacy_deploys": deploys,
        "migrated_count": migrated_count,
        "pending_count": pending_count,
        "current_team_deploys": current_deploys,
        "message": (
            f"{source_county}旧号{legacy_event_no} → 稳定编号{mapping['stable_event_no']}，"
            f"原导入凭据「{mapping['import_credential']}」"
        ),
    }


# --------------------------------------------------------------------------- #
# 6. 列表与对照联读取
# --------------------------------------------------------------------------- #
def list_mappings() -> list[dict[str, Any]]:
    """出具完整事件换号对照联。"""
    return [dict(row) for row in store.rows(MAPPING_MODULE)]


def list_legacy_deploys(status: str | None = None) -> list[dict[str, Any]]:
    rows = store.rows(LEGACY_MODULE)
    if status:
        rows = [row for row in rows if row.get("status") == status]
    return [dict(row) for row in rows]
