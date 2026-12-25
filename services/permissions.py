"""Права доступа: владелец, администраторы и разделы админ-панели."""

from __future__ import annotations

from dataclasses import dataclass

from database.repo import Repo

PERMISSIONS: dict[str, str] = {
    "stats": "Статистика",
    "users": "Пользователи",
    "subscription": "Обязательная подписка",
    "limits": "Лимиты",
    "security": "Защита и техработы",
    "broadcast": "Рассылки",
    "logs": "Журнал событий",
    "settings": "Настройки бота",
    "support": "Поддержка",
}
ALL_PERMISSIONS = frozenset(PERMISSIONS)


@dataclass(frozen=True)
class AdminContext:
    user_id: int
    is_owner: bool
    permissions: frozenset[str]

    def can(self, perm: str) -> bool:
        return self.is_owner or perm in self.permissions

    def has_any(self) -> bool:
        return self.is_owner or bool(self.permissions)


def parse_permissions(raw: str | None) -> frozenset[str]:
    if not raw:
        return frozenset()
    return frozenset(p.strip() for p in raw.split(",") if p.strip() in PERMISSIONS)


def dump_permissions(perms: frozenset[str]) -> str:
    return ",".join(p for p in PERMISSIONS if p in perms)


async def resolve_admin(repo: Repo, owner_id: int, user_id: int | None) -> AdminContext | None:
    """Возвращает контекст администратора или None, если прав нет."""
    if user_id is None:
        return None
    if user_id == owner_id:
        return AdminContext(user_id, True, ALL_PERMISSIONS)
    row = await repo.get_admin(user_id)
    if row is None:
        return None
    perms = parse_permissions(row.get("permissions"))
    if not perms:
        return None
    return AdminContext(user_id, False, perms)


def can_manage_admins(ctx: AdminContext | None) -> bool:
    """Назначать и снимать администраторов может только владелец."""
    return bool(ctx and ctx.is_owner)
