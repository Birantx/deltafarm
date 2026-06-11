import pytest
from deltafarm.core.execution.resilient import submit_with_retry


def test_returns_on_first_success():
    calls = []
    def fn():
        calls.append(1)
        return "ok"
    assert submit_with_retry(fn, retries=2, sleep=lambda s: None) == "ok"
    assert len(calls) == 1


def test_retries_transient_then_succeeds():
    state = {"n": 0}
    def fn():
        state["n"] += 1
        if state["n"] < 3:
            raise ConnectionError("blip")
        return "ok"
    assert submit_with_retry(fn, retries=3, sleep=lambda s: None) == "ok"
    assert state["n"] == 3


def test_raises_after_exhausting_retries():
    def fn():
        raise TimeoutError("down")
    with pytest.raises(TimeoutError):
        submit_with_retry(fn, retries=2, sleep=lambda s: None)


def test_does_not_retry_non_transient():
    def fn():
        raise ValueError("logic bug")
    with pytest.raises(ValueError):
        submit_with_retry(fn, retries=5, sleep=lambda s: None)
