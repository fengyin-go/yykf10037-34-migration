"""灾害事件换号迁移路由：旧号导入、对照联、迁移、补核与旧号兼容查询。

路由层只做参数接收与错误码转换，全部业务判断在 event_migration 领域服务内。
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.schemas import LegacyDeployPayload, LegacyEventPayload, VerifyPendingPayload
from app.services import event_migration as migration

router = APIRouter(prefix="/api/event-migration", tags=["事件换号迁移"])


def _require_ok(result: dict) -> dict:
    if "error" in result:
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.post("/legacy-events")
def import_legacy_event(payload: LegacyEventPayload) -> dict:
    """导入县旧灾害事件，分配稳定事件编号并登记换号对照联（幂等）。"""
    return _require_ok(migration.import_legacy_event(payload.model_dump()))


@router.post("/legacy-deploys")
def import_legacy_deploy(payload: LegacyDeployPayload) -> dict:
    """导入旧队伍出动记录：来源确定待迁移，来源不足则待核保留。"""
    return _require_ok(migration.import_legacy_deploy(payload.model_dump()))


@router.post("/migrate")
def migrate_records(
    source_county: str | None = Query(default=None),
    legacy_event_no: int | None = Query(default=None),
) -> dict:
    """按换号对照联迁移确定来源的存量出动；待核记录跳过、不并同名灾害。"""
    return migration.migrate_legacy_records(source_county, legacy_event_no)


@router.post("/legacy-deploys/{legacy_deploy_id}/verify")
def verify_pending(legacy_deploy_id: int, payload: VerifyPendingPayload) -> dict:
    """待核单来源补核后继续办理。"""
    return _require_ok(
        migration.verify_pending_deploy(
            legacy_deploy_id,
            payload.source_county.strip(),
            payload.legacy_event_no,
            (payload.verify_note or "").strip(),
        )
    )


@router.get("/legacy-lookup")
def lookup_legacy(
    source_county: str = Query(..., description="旧号签发地，必带，避免重号歧义"),
    legacy_event_no: int = Query(..., description="旧系统事件编号"),
) -> dict:
    """旧编号兼容查询：带签发地回查来源、新号、凭据与历史出动。"""
    return _require_ok(migration.lookup_legacy_event(source_county, legacy_event_no))


@router.get("/mappings")
def list_mappings() -> dict:
    """出具完整事件换号对照联。"""
    return {"items": migration.list_mappings(), "total": len(migration.list_mappings())}


@router.get("/legacy-deploys")
def list_legacy_deploys(status: str | None = Query(default=None)) -> dict:
    """列出存量旧出动记录，可按 待迁移/已迁移/待核 过滤。"""
    items = migration.list_legacy_deploys(status)
    return {"items": items, "total": len(items)}
