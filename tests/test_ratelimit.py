import fakeredis
import pytest

from pamfilico_python_magic_link import MemoryRateLimiter, RedisRateLimiter
from pamfilico_python_magic_link.ratelimit import parse_rule


def test_parse_rule():
    assert parse_rule("3/15m") == (3, 900)
    assert parse_rule("20/h") == (20, 3600)
    with pytest.raises(ValueError):
        parse_rule("lots")


def test_memory_window_and_reset():
    t = {"now": 0.0}
    rl = MemoryRateLimiter(clock=lambda: t["now"])
    assert [rl.hit("k", "2/1m") for _ in range(2)] == [None, None]
    assert rl.hit("k", "2/1m") == 60
    t["now"] = 61
    assert rl.hit("k", "2/1m") is None


def test_redis_limiter():
    rl = RedisRateLimiter(fakeredis.FakeStrictRedis())
    assert rl.hit("k", "1/1m") is None
    wait = rl.hit("k", "1/1m")
    assert wait is not None and 0 < wait <= 60
