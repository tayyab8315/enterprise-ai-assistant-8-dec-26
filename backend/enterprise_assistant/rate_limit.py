"""Atomic Redis fixed-window limits. No raw IP or credential keys."""
import hashlib
import hmac
from contextlib import contextmanager
from uuid import uuid4
from fastapi import HTTPException
from redis.exceptions import RedisError

SCRIPT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


class RateLimiter:
    def __init__(self, client, secret):
        self.client=client
        self.secret=secret.encode()

    def check(self, category, subject, limit, seconds=60):
        digest=hmac.new(self.secret,subject.encode(),hashlib.sha256).hexdigest()
        try:
            count=self.client.eval(SCRIPT,1,"enterprise:limit:"+category+":"+digest,seconds)
        except RedisError:
            raise HTTPException(503,"Rate limiter unavailable") from None
        if count>limit:
            raise HTTPException(429,"Too many requests",headers={"Retry-After":str(seconds)})


# Redis server time avoids worker clock skew. Expired leases are removed atomically.
ACQUIRE = """
local t = redis.call('TIME')
local now = tonumber(t[1])*1000 + math.floor(tonumber(t[2])/1000)
redis.call('ZREMRANGEBYSCORE', KEYS[1], '-inf', now)
if redis.call('ZCARD', KEYS[1]) >= tonumber(ARGV[1]) then return 0 end
redis.call('ZADD', KEYS[1], now+tonumber(ARGV[2]), ARGV[3])
redis.call('PEXPIRE', KEYS[1], ARGV[2])
return 1
"""


@contextmanager
def concurrency_slot(limiter, category, subject, limit, lease_seconds):
    if limiter is None:
        yield
        return
    digest = hmac.new(limiter.secret, subject.encode(), hashlib.sha256).hexdigest()
    key = "enterprise:concurrency:" + category + ":" + digest
    member = uuid4().hex
    try:
        acquired = limiter.client.eval(ACQUIRE, 1, key, limit, lease_seconds * 1000, member)
    except RedisError:
        raise HTTPException(503, "Concurrency limiter unavailable") from None
    if acquired != 1:
        raise HTTPException(429, "Concurrent request limit reached", headers={"Retry-After": "5"})
    try:
        yield
    finally:
        try:
            limiter.client.zrem(key, member)
        except RedisError:
            # A failed release expires automatically. Never delete another lease.
            pass
