from app.ratelimit import RateLimiter


def test_blocks_after_limit_and_recovers_after_window():
    now = [0.0]
    limiter = RateLimiter(limit=3, window_seconds=600, clock=lambda: now[0])
    assert [limiter.allow("a") for _ in range(3)] == [True, True, True]
    assert limiter.allow("a") is False
    now[0] = 599
    assert limiter.allow("a") is False
    now[0] = 601
    assert limiter.allow("a") is True


def test_keys_are_independent():
    limiter = RateLimiter(limit=1, window_seconds=600)
    assert limiter.allow("a")
    assert limiter.allow("b")
    assert not limiter.allow("a")
