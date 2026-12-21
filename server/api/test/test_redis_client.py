from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import pytest
from redis_client import RedisClient


def make_client() -> RedisClient:
    return RedisClient("redis", 6379, 0, lock_prefix="TEST-")


# ID: API-REDIS-001
@pytest.mark.asyncio
async def test_connect_reuses_client_and_close_resets_it() -> None:
    client = make_client()
    redis = Mock(close=AsyncMock())

    with patch("redis_client.Redis", return_value=redis) as redis_class:
        assert await client.connect() is redis
        assert await client.connect() is redis
        await client.close()

    redis_class.assert_called_once()
    redis.close.assert_awaited_once()
    with pytest.raises(RuntimeError, match="not connected"):
        _ = client.client


# ID: API-REDIS-002
@pytest.mark.asyncio
async def test_redis_operations_delegate_to_client() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.get.return_value = b"value"
    client._client.set.return_value = True
    client._client.setex.return_value = True
    client._client.delete.return_value = 1
    client._client.ping.return_value = True

    assert await client.get("key") == b"value"
    assert await client.set("key", b"value") is True
    assert await client.setex("key", 10, b"value") is True
    assert await client.delete("key") == 1
    assert await client.ping() is True
    client._client.get.assert_awaited_once_with("key")
    client._client.set.assert_awaited_once_with("key", b"value")
    client._client.setex.assert_awaited_once_with("key", 10, b"value")
    client._client.delete.assert_awaited_once_with("key")
    client._client.ping.assert_awaited_once_with()


# ID: API-REDIS-003
@pytest.mark.asyncio
async def test_acquire_lock_succeeds_after_retry() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.set.side_effect = [False, True]

    acquired, value = await client.acquire_lock(
        "key", retry_count=1, retry_interval=0)

    assert acquired is True
    assert value
    assert client._client.set.await_count == 2


# ID: API-REDIS-004
@pytest.mark.asyncio
async def test_acquire_lock_returns_failure_after_retries() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.set.return_value = False
    client.logger = Mock()

    acquired, value = await client.acquire_lock(
        "key", retry_count=1, retry_interval=0)

    assert acquired is False
    assert value == ""
    client.logger.warning.assert_called_once()


# ID: API-REDIS-005
@pytest.mark.asyncio
async def test_release_lock_returns_eval_result() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.eval.side_effect = [1, 0, RuntimeError("failed")]

    assert await client.release_lock("key", "value") is True
    assert await client.release_lock("key", "value") is False
    assert await client.release_lock("key", "value") is False


# ID: API-REDIS-006
@pytest.mark.asyncio
async def test_ping_logs_error_and_reraises_on_connection_failure() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.ping.side_effect = ConnectionError("redis down")
    client.logger = Mock()

    with pytest.raises(ConnectionError, match="redis down"):
        await client.ping()

    client.logger.error.assert_called_once()
    fmt, arg = client.logger.error.call_args.args
    assert "{}" in fmt
    assert "redis down" in arg


# ID: API-REDIS-007
@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("method_name", "call_args"),
    [
        ("get", ("k",)),
        ("set", ("k", b"v")),
        ("setex", ("k", 10, b"v")),
        ("delete", ("k",)),
    ],
)
async def test_redis_client_propagates_errors(
    method_name: str, call_args: tuple[Any, ...]
) -> None:
    """Propagate Redis errors after logging on basic operations."""
    client = make_client()
    client._client = AsyncMock()
    getattr(client._client, method_name).side_effect = RuntimeError("boom")
    client.logger = Mock()

    with pytest.raises(RuntimeError, match="boom"):
        await getattr(client, method_name)(*call_args)
    client.logger.error.assert_called_once()


# ID: API-REDIS-008
# New test: verifies owner-checked extend_lock returns True/False/False.
@pytest.mark.asyncio
async def test_extend_lock_returns_eval_result() -> None:
    client = make_client()
    client._client = AsyncMock()
    client._client.eval.side_effect = [1, 0, RuntimeError("failed")]

    assert await client.extend_lock("key", "owner-val", ttl=15) is True
    assert await client.extend_lock("key", "wrong-val", ttl=15) is False
    assert await client.extend_lock("key", "owner-val", ttl=15) is False

    # Callers that must tell an error from a lost lock can receive the error.
    client._client.eval.side_effect = [0, RuntimeError("failed")]
    assert (
        await client.extend_lock("key", "wrong-val", ttl=15, raise_on_error=True)
        is False
    )
    with pytest.raises(RuntimeError, match="failed"):
        await client.extend_lock("key", "owner-val", ttl=15, raise_on_error=True)

    script = " ".join(client._client.eval.call_args_list[0].args[0].lower().split())
    assert 'redis.call("get", keys[1]) == argv[1]' in script or (
        "redis.call('get', keys[1]) == argv[1]" in script
    )
    assert "expire" in script
