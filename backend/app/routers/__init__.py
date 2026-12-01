"""业务路由汇总：事件换号迁移路由 + 跨模块协同路由 + 通用资源路由。

迁移与跨模块路由含固定前缀，必须排在通用 /api/{module} 动态路由之前注册，
否则 /api/event-migration/... 会被 {module}/{entry_id} 抢先匹配。
"""
from __future__ import annotations

from app.routers import resource, cross_module, event_migration

ROUTERS = [event_migration, cross_module, resource]
