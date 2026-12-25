import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from handlers import _owner_only


def test_owner_guard_allows_configured_owner():
    handler = AsyncMock(return_value="ok")
    wrapped = _owner_only(handler, owner_id=111)
    update = SimpleNamespace(effective_user=SimpleNamespace(id=111), callback_query=None)
    result = asyncio.run(wrapped(update, object()))
    assert result == "ok"
    handler.assert_awaited_once()


def test_owner_guard_rejects_everyone_else():
    handler = AsyncMock(return_value="ok")
    wrapped = _owner_only(handler, owner_id=111)
    update = SimpleNamespace(effective_user=SimpleNamespace(id=222), callback_query=None)
    result = asyncio.run(wrapped(update, object()))
    assert result is None
    handler.assert_not_awaited()
