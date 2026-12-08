"""Atomic Redis fixed-window limits. No raw IP or credential keys."""
import hashlib
import hmac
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
