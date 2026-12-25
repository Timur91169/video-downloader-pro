from database.db import Database
from database.repo import Repo
from services.permissions import (
    PERMISSIONS,
    AdminContext,
    can_manage_admins,
    dump_permissions,
    parse_permissions,
    resolve_admin,
)


def test_parse_dump_permissions():
    assert parse_permissions("stats,users,bad") == frozenset({"stats", "users"})
    assert parse_permissions(None) == frozenset()
    dumped = dump_permissions(frozenset({"logs", "stats"}))
    assert dumped == "stats,logs"
    assert parse_permissions(dumped) == frozenset({"stats", "logs"})


async def test_resolve_admin(tmp_path):
    db = Database(tmp_path / "t.db")
    await db.connect()
    repo = Repo(db)
    try:
        owner = await resolve_admin(repo, 10, 10)
        assert owner is not None and owner.is_owner and owner.can("broadcast")
        assert await resolve_admin(repo, 10, 11) is None
        await repo.add_admin(11, "stats,logs", 10)
        admin = await resolve_admin(repo, 10, 11)
        assert admin is not None and not admin.is_owner
        assert admin.can("stats") and admin.can("logs")
        assert not admin.can("users") and not admin.can("broadcast")
        assert await resolve_admin(repo, 10, None) is None
        await repo.add_admin(12, "", 10)
        assert await resolve_admin(repo, 10, 12) is None
    finally:
        await db.close()


def test_can_manage_admins_only_owner():
    owner = AdminContext(1, True, frozenset(PERMISSIONS))
    admin = AdminContext(2, False, frozenset({"settings"}))
    assert can_manage_admins(owner)
    assert not can_manage_admins(admin)
    assert not can_manage_admins(None)
