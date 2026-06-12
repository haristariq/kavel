"""Done-means-done, two-stage (§4.5).

Stage 1 (deterministic, free): re-run the cited evidence command and diff
the result against the claim. Fabricated or stale evidence is rejected
before any checker tokens are spent.

Stage 2 (cheap model, fresh context): the maker/checker split. The checker
sees the task, a git diff --stat / artifact listing, and the verified
evidence, and returns DONE or NOT_DONE: <reason>. The reason is fed back
exactly once (checker_max_retries) - unbounded checker loops are their own
waste category.
"""

from __future__ import annotations

import re
import shlex
from dataclasses import dataclass

from kavel.adapters.base import ModelAdapter
from kavel.tools.bash import BashSession
from kavel.trace import Usage

CHECKER_PROMPT = """You are a strict completion checker. A coding agent claims it finished this task:

TASK:
{task}

WORKSPACE CHANGES (git diff --stat / artifact listing):
{changes}

VERIFIED EVIDENCE (this command was re-run by the harness and its output reproduced):
$ {command}
{output}

AGENT'S SUMMARY:
{summary}

Does the evidence demonstrate the task is actually complete? Reply with exactly
one line: either "DONE" or "NOT_DONE: <one-sentence concrete reason>".
"""


@dataclass
class EvidenceResult:
    reproduced: bool
    claim: str
    rerun_output: str
    detail: str
    exec_verified: bool = False  # accepted via a test/build command exiting 0
    # (objective execution-based proof - strong enough to skip the LLM checker)


# Execution-based completion verification (inspired by the "code as agent
# harness" line, arXiv 2605.18747: verify by running the suite, not by
# matching predicted output). Real test output is volatile - `go test`
# prints tabs, per-run timings, and "(cached)" - so an exact-substring
# check bounces valid completions and the agent thrashes 20-37 turns. We
# normalize that volatility and additionally accept a clean exit code from
# a recognized test/build command.
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_TIMING = re.compile(r"\b\d+(?:\.\d+)?\s*(?:s|ms|µs|us|ns)\b")
_CACHED = re.compile(r"\(cached\)")
_TEST_MENTION = re.compile(
    r"(pytest|unittest|\bgo\s+test\b|cargo\s+test|npm\s+(?:test|run\s+test)|"
    r"\bjest\b|\bctest\b|make\s+(?:test|check)|gradlew|\btox\b|\bbats\b)", re.I
)
# Any shell control operator makes the exit code untrustworthy: `cmd | true`,
# `cmd || /usr/bin/true`, `cmd ; printf ''`, `cmd & ...`, `$(...)`, backticks,
# newlines. Regexes cannot safely validate arbitrary shell composition, so a
# command is execution-verifiable ONLY if it is a single, simple invocation.
_CONTROL_TOKENS = {"|", "||", "&", "&&", ";", "(", ")", "!"}
_ENV_ASSIGN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*", re.DOTALL)
# Unambiguous failure signatures in test output (a clean pass has none of these;
# "0 failed" / "0 errors" do not match the non-zero-count patterns).
_FAIL_SIG = re.compile(
    r"^(?:FAILED|FAIL)(?:\s|$)|test result:\s*FAILED\b|"
    r"\b[1-9]\d*\s+failed\b|\berror[s]?=[1-9]|"
    r"\bno\s+tests\s+ran\b|\btraceback\b|\bsegmentation\s+fault\b",
    re.I | re.M,
)
_GENERIC_PASS = re.compile(
    r"\b[1-9]\d*\s+(?:tests?\s+)?(?:passed|passing)\b|"
    r"\btests?:\s*[1-9]\d*\s+passed\b|"
    r"^#\s*pass\s+[1-9]\d*\s*$|^ok\s+[1-9]\d*\b",
    re.I | re.M,
)


def _normalize(text: str) -> str:
    text = _ANSI.sub("", text)
    text = _TIMING.sub("", text)
    text = _CACHED.sub("", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def _simple_command_tokens(command: str) -> list[str] | None:
    """Parse a single shell invocation, rejecting composition before execution."""
    if "\n" in command or "\r" in command or "`" in command:
        return None
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars="|&;()!")
        lexer.whitespace_split = True
        lexer.commenters = ""
        tokens = list(lexer)
    except ValueError:
        return None
    if not tokens or any(token in _CONTROL_TOKENS for token in tokens):
        return None
    return tokens


def _strip_env_assignments(tokens: list[str]) -> list[str]:
    index = 0
    while index < len(tokens) and _ENV_ASSIGN.fullmatch(tokens[index]):
        index += 1
    return tokens[index:]


def _test_command_kind(tokens: list[str]) -> str | None:
    """Return the supported test runner invoked by this command, if any."""
    argv = _strip_env_assignments(tokens)
    if not argv:
        return None
    executable = argv[0].rsplit("/", 1)[-1].lower()

    if re.fullmatch(r"(?:python|python\d+(?:\.\d+)*|pypy\d*)", executable):
        if "-c" in argv:
            return None
        for index, arg in enumerate(argv[:-1]):
            if arg == "-m" and argv[index + 1] in {"pytest", "unittest"}:
                return argv[index + 1]
        return None
    if executable == "pytest":
        return "pytest"
    if executable == "go" and len(argv) > 1 and argv[1] == "test":
        return "go"
    if executable == "cargo" and len(argv) > 1 and argv[1] == "test":
        return "cargo"
    if executable == "npm" and len(argv) > 1:
        if argv[1] == "test":
            return "npm"
        if len(argv) > 2 and argv[1] == "run" and argv[2].startswith("test"):
            return "npm"
    if executable == "jest":
        return "jest"
    if executable == "npx" and len(argv) > 1 and argv[1] == "jest":
        return "jest"
    if executable == "ctest":
        return "ctest"
    if executable == "make" and any(arg in {"test", "check"} for arg in argv[1:]):
        return "make"
    if executable in {"gradlew", "gradlew.bat"} and any("test" in arg.lower() for arg in argv[1:]):
        return "gradle"
    if executable == "tox":
        return "tox"
    if executable == "bats":
        return "bats"
    return None


def _test_reported_success(kind: str, output: str) -> bool:
    clean = _ANSI.sub("", output)
    if kind == "pytest":
        return bool(re.search(r"\b[1-9]\d*\s+passed\b", clean, re.I))
    if kind == "unittest":
        ran = re.search(r"\bRan\s+[1-9]\d*\s+tests?\b", clean, re.I)
        return bool(ran and re.search(r"(?m)^OK(?:\s|$)", clean))
    if kind == "go":
        return bool(re.search(r"(?m)^ok\s+\S+", clean))
    if kind == "cargo":
        return bool(re.search(r"test result:\s*ok\.\s*[1-9]\d*\s+passed\b", clean, re.I))
    if kind == "ctest":
        return bool(
            re.search(r"100%\s+tests passed", clean, re.I)
            and re.search(r"out of\s+[1-9]\d*", clean, re.I)
        )
    if kind == "gradle":
        return "BUILD SUCCESSFUL" in clean
    if kind == "tox":
        return bool(re.search(r"\bcongratulations\b|^\S+:\s+OK\b", clean, re.I | re.M))
    return bool(_GENERIC_PASS.search(clean))


def verify_evidence(evidence: object, shell: BashSession) -> EvidenceResult:
    """Stage 1: re-run the cited command, check the claimed line appears.

    Models sometimes emit verification_evidence as a bare string instead of
    the required object - the harness must reject that as feedback, never
    crash on it.
    """
    if not isinstance(evidence, dict):
        return EvidenceResult(
            False, "", "",
            "verification_evidence must be an object with 'command' and "
            "'expected_output' fields - call done again with that structure",
        )
    command = str(evidence.get("command", "")).strip()
    expected = str(evidence.get("expected_output", "")).strip()
    if not command or not expected:
        return EvidenceResult(
            False, expected, "",
            'verification_evidence must include BOTH fields, e.g. '
            '{"command": "python3 -m pytest -q", "expected_output": "3 passed"}. '
            "Run your verification command, then call done citing that exact "
            "command and the output line proving success.",
        )
    tokens = _simple_command_tokens(command)
    if tokens is None:
        return EvidenceResult(
            False, expected, "",
            "verification commands must be a single simple invocation; shell "
            "control operators, command substitution, and compound commands are rejected",
        )
    test_kind = _test_command_kind(tokens)
    if _TEST_MENTION.search(command) and test_kind is None:
        return EvidenceResult(
            False, expected, "",
            "the command mentions a test framework but does not invoke a supported "
            "test runner directly",
        )

    output, exit_code = shell.run(command, timeout_s=120)
    # A test command whose output shows failure is never success - no matter what
    # expected_output was cited (e.g. citing "FAILED") or how the exit code was
    # laundered. Reject before either acceptance path.
    if test_kind and _FAIL_SIG.search(output):
        return EvidenceResult(
            False, expected, output[-2000:],
            f"the test command reported failure; re-run output: {output[-400:]}")
    matched = _normalize(expected) and _normalize(expected) in _normalize(output)
    if test_kind:
        if exit_code != 0 or not _test_reported_success(test_kind, output):
            return EvidenceResult(
                False, expected, output[-2000:],
                f"the {test_kind} command did not report a positive non-empty test result "
                f"(exit {exit_code}); re-run output: {output[-400:]}",
            )
        return EvidenceResult(
            True, expected, output[-2000:],
            "verification command exited 0 and reported passing tests",
            exec_verified=True,
        )

    if matched:
        return EvidenceResult(True, expected, output[-2000:], "reproduced")
    return EvidenceResult(
        False,
        expected,
        output[-2000:],
        f'your evidence command exited {exit_code} and its output does not contain '
        f'"{expected}" (whitespace/timing-insensitive). Re-run shows: {output[-400:]}',
    )


def _workspace_changes(shell: BashSession) -> str:
    """Probe through the task shell so it works in any executor (local or
    container)."""
    out, code = shell.run("git diff --stat HEAD 2>/dev/null", timeout_s=15)
    if code == 0 and out.strip():
        return out.strip()[:3000]
    out, _ = shell.run("ls -la", timeout_s=15)
    return out.strip()[:3000]


def run_checker(
    task: str,
    summary: str,
    evidence: EvidenceResult,
    shell: BashSession,
    checker_model: ModelAdapter,
) -> tuple[str, str, Usage]:
    """Stage 2. Returns (verdict, reason, usage)."""
    prompt = CHECKER_PROMPT.format(
        task=task,
        changes=_workspace_changes(shell),
        command=evidence.detail if not evidence.reproduced else evidence.claim,
        output=evidence.rerun_output,
        summary=summary,
    )
    msg, usage, _ = checker_model.complete([{"role": "user", "content": prompt}], tools=[])
    text = (msg.get("content") or "").strip()
    first_line = text.splitlines()[0] if text else ""
    if first_line.startswith("DONE"):
        return "DONE", "", usage
    reason = first_line.removeprefix("NOT_DONE:").strip() or text[:300]
    return "NOT_DONE", reason, usage
