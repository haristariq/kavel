from kavel.governor import Governor
from kavel.harness import Budget, Middleware
from kavel.middleware.loop_breaker import LoopBreaker
from kavel.middleware.retry_guard import RetryGuard


def test_governor_tiers_and_single_announcement():
    g = Governor(Budget(max_tokens_per_task=1000))
    assert g.tier == "silent" and g.note() is None
    g.add(550)
    tier, note = g.note()
    assert tier == "halftime" and "half spent" in note.lower()
    assert g.note() is None  # announced once
    g.add(300)
    tier, note = g.note()
    assert tier == "wrapup"
    g.add(200)
    assert g.exhausted


def test_governor_hidden_gauge_still_traces_tier():
    g = Governor(Budget(max_tokens_per_task=1000, show_gauge=False))
    g.add(600)
    tier, note = g.note()
    assert tier == "halftime" and note == ""


def test_governor_disabled_never_stops():
    g = Governor(Budget(max_tokens_per_task=10), enabled=False)
    g.add(1000)
    assert not g.exhausted and g.note() is None


def test_retry_guard_blocks_exact_failed_retry():
    rg = RetryGuard()
    assert rg.check("make test") is None
    rg.record("make test", 2)
    assert "[blocked]" in rg.check("make test")
    assert rg.check("make test -j2") is None  # changed parameters: allowed
    rg.record("make test", 0)
    assert rg.check("make test") is None  # success unblocks


def test_loop_breaker_repeated_calls(tmp_path):
    lb = LoopBreaker(Middleware(loop_breaker_window=5), str(tmp_path))
    assert lb.observe_call("ls") is None
    assert lb.observe_call("ls") is None
    assert "stuck" in lb.observe_call("ls")


def test_loop_breaker_no_progress_escalates(tmp_path):
    lb = LoopBreaker(Middleware(no_progress_turns=3), str(tmp_path))
    assert lb.observe_turn() is None
    assert lb.observe_turn() is None
    assert "no filesystem change" in lb.observe_turn()   # streak 3: first nudge
    assert lb.observe_turn() is None
    assert lb.observe_turn() is None
    assert "call done NOW" in lb.observe_turn()          # streak 6: escalation
    (tmp_path / "new.txt").write_text("progress")
    assert lb.observe_turn() is None  # streak reset
