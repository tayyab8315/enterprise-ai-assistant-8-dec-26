from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError
from enterprise_assistant.rate_limit import concurrency_slot


class FakeRedis:
    def __init__(self):
        self.members = {}
        self.fail = False
    def eval(self, script, keys, key, limit, ttl, member):
        if self.fail:
            raise RedisError("private")
        members = self.members.setdefault(key, set())
        if len(members) >= limit:
            return 0
        members.add(member)
        return 1
    def zrem(self, key, member):
        self.members[key].discard(member)


def test_slot_is_released_on_exception():
    client = FakeRedis()
    limiter = SimpleNamespace(secret=b"fixture", client=client)
    with pytest.raises(RuntimeError):
        with concurrency_slot(limiter,"user","private-id",1,900):
            with pytest.raises(HTTPException) as exc:
                with concurrency_slot(limiter,"user","private-id",1,900):
                    pass
            assert exc.value.status_code == 429
            raise RuntimeError()
    with concurrency_slot(limiter,"user","private-id",1,900):
        assert all("private-id" not in key for key in client.members)


def test_redis_unavailable_blocks_work():
    client = FakeRedis()
    client.fail = True
    with pytest.raises(HTTPException) as exc:
        with concurrency_slot(SimpleNamespace(secret=b"fixture",client=client),"user","id",1,900):
            pytest.fail("work must not execute")
    assert exc.value.status_code == 503


def test_disabled_development_limiter():
    with concurrency_slot(None,"user","id",1,900):
        pass
