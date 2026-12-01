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


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class LegacyEventPayload(BaseModel):
    """旧灾害事件导入：建立稳定新号与换号对照联。"""
    source_county: str
    legacy_event_no: int
    disaster_name: str
    import_credential: str
    disaster_type: str | None = None
    location: str | None = None
    occurred_at: str | None = None
    impact_area: str | None = None
    warning_level: str | None = None


class LegacyDeployPayload(BaseModel):
    """旧队伍出动导入：来源确定则待迁移，来源不足则待核。"""
    source_county: str
    legacy_event_no: int
    队伍名称: str
    import_credential: str
    source_confirmed: bool = False
    出动人数: int | None = None
    装备清单: str | None = None
    出动时间: str | None = None
    目标区域: str | None = None
    负责人: str | None = None
    verify_note: str | None = None


class VerifyPendingPayload(BaseModel):
    """待核单补核：来源更正后继续办理。"""
    source_county: str
    legacy_event_no: int
    verify_note: str | None = None
