from __future__ import annotations

from aiogram import Router

from admin import broadcast, cookies, limits, panel, security, subscription, support, users
from admin.guard import AdminFilter, create_public_admin_router

ADMIN_MODULES = (panel, users, subscription, limits, security, broadcast, support, cookies)


def create_admin_router() -> Router:
    root = Router(name="admin")
    for module in ADMIN_MODULES:
        root.include_router(module.router)
    return root


__all__ = ["AdminFilter", "create_admin_router", "create_public_admin_router"]
