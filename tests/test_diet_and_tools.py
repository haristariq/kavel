from kavel.context.diet import ObservationDiet, _digest_pytest
from kavel.harness import Diet
from kavel.tools import files
from kavel.tools.bash import BashSession


def _diet(**kw):
    return ObservationDiet(Diet(**kw))


def test_truncation_has_actionable_affordance():
    d = _diet(max_obs_chars=500, head_lines=5, tail_lines=2)
    raw = "\n".join(f"line {i}" for i in range(300))
    r = d.process(raw, turn=1, source_hint="big.log")
    assert r.dieted and r.sent_chars < r.raw_chars
    assert "elided" in r.text and "sed -n" in r.text and "big.log" in r.text


def test_diet_enforces_hard_char_ceiling():
    # Regression: head/tail are whole lines, so one enormous line used to slip
    # the entire blob through (an 800KB observation was observed; tb==0 returned
    # the whole tail). The ceiling must hold STRICTLY at every config size.
    raw = "x" * 800_000 + "\n" + "\n".join(f"line {i}" for i in range(200))
    for cap in (6000, 100, 20, 1):
        d = _diet(max_obs_chars=cap, head_lines=60, tail_lines=20)
        r = d.process(raw, turn=1)
        assert r.dieted
        assert r.sent_chars <= cap, f"ceiling breached at {cap}: {r.sent_chars}"


def test_config_rejects_invalid_budget():
    import pytest
    from kavel.harness import Budget
    with pytest.raises(Exception):
        Budget(max_tokens_per_task=0)            # div-by-zero in governor
    with pytest.raises(Exception):
        Budget(max_tokens_per_task=-1)
    with pytest.raises(Exception):
        Budget(halftime_threshold=0.9, wrapup_threshold=0.5)  # inverted
    Budget(max_tokens_per_task=400_000, halftime_threshold=0.5, wrapup_threshold=0.8)  # valid


def test_exec_verify_rejects_all_shell_laundering(tmp_path):
    # Regression: a failing test exit code laundered via ANY shell control
    # operator must NOT be accepted as execution-verified. Regexes can't validate
    # arbitrary composition, so simple-command-only is the rule.
    from kavel.middleware.checker import _test_reported_success, verify_evidence
    sh = BashSession(cwd=str(tmp_path))
    fail = "python3 -m unittest no_such_module"
    try:
        for cmd in (
            f"{fail} || true",
            f"{fail} >/dev/null 2>&1 | true",
            f"{fail} >/dev/null 2>&1 || /usr/bin/true",
            f"{fail} >/dev/null 2>&1 ; printf ''",
            f"{fail} & true",
            f"! {fail} >/dev/null 2>/dev/null",
            f"{fail} >/dev/null 2>/dev/null || true; echo OK",
        ):
            r = verify_evidence({"command": cmd, "expected_output": "OK"}, sh)
            assert not r.reproduced and not r.exec_verified, f"laundering slipped: {cmd}"
        for cmd, expected in (
            ("echo pytest", "pytest"),
            ("python3 -c 'print(\"OK\")' pytest", "OK"),
            ("python3 -m pytest --version", "pytest"),
        ):
            r = verify_evidence({"command": cmd, "expected_output": expected}, sh)
            assert not r.reproduced and not r.exec_verified, f"fake test invocation slipped: {cmd}"
        # citing a failure string as expected_output must not count as success
        cited_fail = verify_evidence(
            {"command": fail, "expected_output": "FAILED"}, sh)
        assert not cited_fail.reproduced
        # a genuinely passing simple stdlib test still exec-verifies
        (tmp_path / "t_ok.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n"
            "    def test_ok(self): self.assertTrue(True)\n")
        good = verify_evidence(
            {"command": "python3 -m unittest t_ok", "expected_output": "OK"}, sh)
        assert good.reproduced and good.exec_verified
        passing_outputs = {
            "pytest": "1 passed in 0.01s",
            "unittest": "Ran 1 test in 0.001s\n\nOK",
            "go": "ok  example/pkg  0.01s",
            "cargo": "test result: ok. 2 passed; 0 failed; 0 ignored",
            "npm": "2 passing",
            "jest": "Tests: 2 passed, 2 total",
            "ctest": "100% tests passed, 0 tests failed out of 2",
            "make": "3 passed in 0.2s",
            "gradle": "BUILD SUCCESSFUL in 1s",
            "tox": "py: OK (1.2 seconds)\ncongratulations :)",
            "bats": "1..1\nok 1 works",
        }
        assert all(_test_reported_success(kind, output)
                   for kind, output in passing_outputs.items())
    finally:
        sh.close()


def test_dedupe_replaces_identical_output():
    d = _diet()
    raw = "x" * 1000
    first = d.process(raw, turn=3)
    again = d.process(raw, turn=7)
    assert not first.dedupe_hit
    assert again.dedupe_hit
    assert "identical to turn 3" in again.text


def test_pytest_digester_keeps_failures_only():
    raw = "\n".join(
        ["============================= test session starts =============================="]
        + [f"test_mod.py::test_{i} PASSED" for i in range(300)]
        + ["=================================== FAILURES ==================================="]
        + ["_____ test_broken _____", "    assert add(2, 3) == 5", "E   assert -1 == 5"]
        + ["FAILED test_mod.py::test_broken - assert -1 == 5"]
        + ["========================= 1 failed, 300 passed in 1.2s ========================="]
    )
    digest = _digest_pytest(raw)
    assert digest is not None
    assert "test_broken" in digest and "1 failed" in digest
    assert "test_7 PASSED" not in digest


def test_read_file_caps_and_rejects_full_reads(tmp_path):
    big = tmp_path / "big.py"
    big.write_text("\n".join(f"x = {i}" for i in range(500)))
    assert "[rejected]" in files.read_file("big.py", cwd=tmp_path)
    ranged = files.read_file("big.py", start_line=10, end_line=12, cwd=tmp_path)
    assert "10\tx = 9" in ranged
    capped = files.read_file("big.py", start_line=1, end_line=400, cwd=tmp_path)
    assert "capped at 200 lines" in capped


def test_edit_file_str_replace_only(tmp_path):
    f = tmp_path / "a.txt"
    f.write_text("alpha\nbeta\ngamma\n")
    assert "[rejected]" in files.edit_file("a.txt", "", "whole new content", cwd=tmp_path)
    assert "[edited]" in files.edit_file("a.txt", "beta", "BETA", cwd=tmp_path)
    assert f.read_text() == "alpha\nBETA\ngamma\n"
    assert "[created]" in files.edit_file("new/file.txt", "", "hello", cwd=tmp_path)
    assert (tmp_path / "new/file.txt").read_text() == "hello"
    assert "not found" in files.edit_file("a.txt", "zzz", "y", cwd=tmp_path)


def test_bash_session_persists_state(tmp_path):
    sh = BashSession(cwd=str(tmp_path))
    out, code = sh.run("export FOO=bar; cd /tmp")
    assert code == 0
    out, code = sh.run("echo $FOO; pwd")
    assert "bar" in out
    out, code = sh.run("false")
    assert code == 1
    sh.close()


def test_edit_file_bad_absolute_path_is_feedback_not_crash(tmp_path):
    # A real run died on a hallucinated /home/... path (macOS automount).
    out = files.edit_file("/home/nonexistent-user/x/y.py", "", "content", cwd=tmp_path)
    assert out.startswith("[error]") and "workspace" in out


def test_file_tools_confine_to_workspace(tmp_path):
    # Security: the structured file tools must not read or write outside the
    # workspace, on ANY OS (the only containment guard - bash is the escape
    # hatch). Absolute escape + ../ traversal, both read and write.
    (tmp_path / "inside.txt").write_text("ok")
    for path in ("/etc/hostname", "../../../etc/hostname", "/tmp/evil.txt"):
        assert "workspace" in files.read_file(path, cwd=tmp_path)
        assert "workspace" in files.edit_file(path, "", "x", cwd=tmp_path)
    # legitimate in-workspace access still works (relative and absolute)
    assert "ok" in files.read_file("inside.txt", cwd=tmp_path)
    assert files.edit_file("sub/new.txt", "", "hi", cwd=tmp_path).startswith("[created]")


def test_dedupe_ignores_timing_jitter():
    # Repeated pytest runs differ only in '... in 0.01s' - they must dedupe.
    d = _diet()
    a = "x" * 300 + "\n9 passed in 0.01s"
    b = "x" * 300 + "\n9 passed in 0.03s"
    assert not d.process(a, turn=2).dedupe_hit
    assert d.process(b, turn=5).dedupe_hit
