"""Kavel as a Harbor agent - verified against harbor 0.13 (June 2026).

Run Terminal-Bench 2.0:

    source .env && .venv/bin/harbor run \
        --dataset terminal-bench@2.0 \
        --agent-import-path evals.tb_agent:KavelAgent \
        --ae OPENROUTER_API_KEY=$OPENROUTER_API_KEY \
        --ae KAVEL_MODEL=openrouter:deepseek/deepseek-v4-flash \
        -i <task-glob> -n 1

Architecture: the Kavel loop runs HOST-side (LLM calls from this machine);
every world touchpoint routes through RemoteExecutor, which drives the
task container via Harbor's async ``environment.exec``. Container execs
are stateless, so shell persistence (cwd + env vars) is emulated by
saving/restoring state files in /tmp between calls. File reads/writes
travel base64-encoded so the same read-cap and str-replace rules apply
identically to local runs (kavel/tools/files.py shared helpers).

Compaction/STATE.md is disabled in container runs (supports_state=False);
it has never fired in practice and Harbor tasks have their own timeouts.
"""

from __future__ import annotations

import asyncio
import base64
import os
import shlex
from pathlib import Path

from kavel import __version__, agent
from kavel.adapters import make_adapter
from kavel.context import recon as recon_mod
from kavel.harness import Recon, genome_sha, load_config
from kavel.tools import files
from kavel.trace import TraceRecorder

try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment
    from harbor.models.agent.context import AgentContext
except ImportError:  # harbor optional: the rest of kavel works without it
    BaseAgent = object  # type: ignore
    BaseEnvironment = AgentContext = None  # type: ignore

CWD_FILE = "/tmp/.kavel_cwd"
ENV_FILE = "/tmp/.kavel_env"


class RemoteShell:
    """BashSession-compatible .run() over Harbor's stateless async exec."""

    def __init__(self, environment, loop: asyncio.AbstractEventLoop, timeout_s: int = 120):
        self.environment = environment
        self.loop = loop
        self.timeout_s = timeout_s

    def run(self, command: str, timeout_s: int | None = None) -> tuple[str, int]:
        t = timeout_s or self.timeout_s
        wrapped = (
            f'[ -f {CWD_FILE} ] && cd "$(cat {CWD_FILE})" 2>/dev/null; '
            f"[ -f {ENV_FILE} ] && . {ENV_FILE} 2>/dev/null; "
            f"{command}\n"
            f"__kavel_rc=$?; pwd > {CWD_FILE}; export -p > {ENV_FILE} 2>/dev/null; "
            f"exit $__kavel_rc"
        )
        try:
            future = asyncio.run_coroutine_threadsafe(
                self.environment.exec(f"bash -c {shlex.quote(wrapped)}", timeout_sec=t),
                self.loop,
            )
            result = future.result(timeout=t + 60)
        except Exception as e:  # timeout/transport - feedback, not a crash
            return (f"[exec error: {type(e).__name__}: {e}]"[:500], -1)
        out = result.stdout or ""
        if result.stderr:
            out = out + ("\n" if out else "") + result.stderr
        return out.rstrip("\n"), result.return_code if result.return_code is not None else -1


class RemoteExecutor:
    """Kavel executor protocol implemented against a Harbor environment."""

    supports_state = False  # no STATE.md/compaction inside containers (v0)
    vision_capable = False  # set by run_task from the model's modality

    def __init__(self, environment, loop: asyncio.AbstractEventLoop):
        self.workdir = "(container)"
        self.shell = RemoteShell(environment, loop)

    # -- file tools (same caps/rules as local via files.py helpers) -----

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None) -> str:
        q = shlex.quote(path)
        out, code = self.shell.run(
            f'if [ -d {q} ]; then echo __KAVEL_DIR__; '
            f'elif [ ! -e {q} ]; then echo __KAVEL_MISSING__; '
            f"else base64 < {q}; fi"
        )
        if code != 0:
            return f"[error] cannot read {path}: {out[-200:]}"
        if "__KAVEL_DIR__" in out:
            return f"[error] {path} is a directory - use bash: ls {path}"
        if "__KAVEL_MISSING__" in out:
            return f"[error] {path} does not exist"
        try:
            raw = base64.b64decode(out, validate=False)
        except Exception:
            return f"[error] could not decode {path} (binary file?)"
        if self.vision_capable and files.is_image(path):
            img = files.prepare_image(raw, path)
            if img is not None:
                return img
        text = raw.decode("utf-8", errors="replace")
        return files.render_read(path, text.splitlines(), start_line, end_line)

    def edit_file(self, path: str, old_str: str, new_str: str) -> str:
        q = shlex.quote(path)
        out, _ = self.shell.run(f"if [ -e {q} ]; then echo yes; else echo no; fi")
        exists = out.strip().endswith("yes")
        if not exists:
            if old_str:
                return f"[error] {path} does not exist; to create it, pass old_str=\"\""
            return self._write(path, new_str, created=True)
        if not old_str:
            return (
                f"[rejected] {path} exists - whole-file rewrites are not allowed "
                "(quadratic output-token tax). Use str-replace: pass the exact lines to "
                "change as old_str and their replacement as new_str."
            )
        raw, code = self.shell.run(f"base64 < {q}")
        if code != 0:
            return f"[error] cannot read {path}: {raw[-200:]}"
        content = base64.b64decode(raw, validate=False).decode("utf-8", errors="replace")
        new_content, msg = files.replace_in_content(content, old_str, new_str)
        if new_content is None:
            return msg
        return self._write(path, new_content, created=False)

    def _write(self, path: str, content: str, created: bool) -> str:
        q = shlex.quote(path)
        b64 = base64.b64encode(content.encode("utf-8")).decode("ascii")
        parent = shlex.quote(str(Path(path).parent)) if "/" in path else "."
        out, code = self.shell.run(f"mkdir -p {parent} 2>/dev/null; printf %s '{b64}' | base64 -d > {q}")
        if code != 0:
            return f"[error] cannot write {path}: {out[-200:]}"
        if created:
            return f"[created] {path} ({len(content.splitlines())} lines)"
        return f"[edited] {path}"

    # -- recon + snapshots ----------------------------------------------

    def recon(self, cfg: Recon) -> tuple[str, str, str | None]:
        # Affordance scan + AGENTS.md/CLAUDE.md run IN the container (tools and
        # convention files live there, not on the host).
        tools_cmd = ""
        if os.environ.get("KAVEL_AFFORDANCE"):
            utils = " ".join(recon_mod.NOTABLE_UTILS)
            tools_cmd = (
                "echo '### tools'; "
                f"for u in {utils}; do command -v $u >/dev/null 2>&1 && printf '%s ' $u; done; echo; "
            )
        out, _ = self.shell.run(
            "echo '### files'; ls -1a 2>/dev/null | head -40; "
            f"echo '### tree'; find . -maxdepth {cfg.tree_depth} -not -path '*/.git*' 2>/dev/null | head -120; "
            "echo '### readme'; head -40 README* readme* AGENTS.md AGENTS.markdown CLAUDE.md 2>/dev/null; "
            + tools_cmd
            + "echo '### git'; git status -s 2>/dev/null | head -20",
            timeout_s=30,
        )
        listing = out.lower()
        stack = "unknown"
        test_cmd = None
        for marker, name, cmd in (
            ("pyproject.toml", "python", "pytest -q"), ("requirements.txt", "python", "pytest -q"),
            ("package.json", "node", "npm test"), ("cargo.toml", "rust", "cargo test"),
            ("go.mod", "go", "go test ./..."), ("makefile", "make", "make test"),
            (".py", "python", None),
        ):
            if marker in listing:
                stack, test_cmd = name, cmd
                break
        digest = f"## Workspace digest (generated by harness, no tokens spent)\nstack: {stack}\n\n{out}"
        if len(digest) > cfg.max_chars:
            digest = digest[: cfg.max_chars] + "\n[digest truncated]"
        return digest, stack, test_cmd

    def fs_snapshot(self):
        # GNU find -printf gives (path, mtime, size); busybox/odd images fall
        # back to ls -lR. Either way the cksum changes when any file changes.
        out, _ = self.shell.run(
            "(find . -xdev -type f -not -path './.git/*' -printf '%p %T@ %s\\n' 2>/dev/null "
            "|| ls -lR . 2>/dev/null) | cksum",
            timeout_s=30,
        )
        return out

    def close(self) -> None:
        pass


class KavelAgent(BaseAgent):
    """Harbor BaseAgent wrapper around the Kavel loop."""

    SUPPORTS_ATIF = False

    @staticmethod
    def name() -> str:
        return "kavel"

    def version(self) -> str | None:
        return __version__

    async def setup(self, environment: "BaseEnvironment") -> None:
        """Nothing to install - Kavel runs host-side and drives the container
        through exec; no tools or runtimes are needed inside the image."""

    async def run(self, instruction: str, environment: "BaseEnvironment", context: "AgentContext") -> None:
        loop = asyncio.get_running_loop()
        executor = RemoteExecutor(environment, loop)

        model_spec = os.environ.get("KAVEL_MODEL") or (
            f"openrouter:{self.model_name}" if self.model_name else ""
        )
        if not model_spec:
            raise ValueError("set --ae KAVEL_MODEL=provider:model or pass --model")
        cheap_spec = os.environ.get("KAVEL_CHEAP_MODEL", model_spec)

        cfg = load_config(os.environ.get("KAVEL_CONFIG", str(Path(__file__).parent.parent / "kavel.toml")))
        task_id = Path(self.logs_dir).parent.name if self.logs_dir else "harbor-task"
        rec = TraceRecorder(
            Path(self.logs_dir) / "kavel.trace.jsonl" if self.logs_dir else Path("traces/harbor") / f"{task_id}.jsonl",
            run_id=f"harbor_{task_id}",
            model=model_spec,
            harness_sha=genome_sha(Path(__file__).parent.parent),
            task=str(task_id),
        )
        result = await asyncio.to_thread(
            agent.run_task,
            task=str(instruction),
            workdir="(container)",
            model=make_adapter(model_spec),
            cfg=cfg,
            rec=rec,
            cheap_model=make_adapter(cheap_spec) if cheap_spec else None,
            verifier=None,  # Harbor's task verifier decides pass/fail
            executor=executor,
        )
        context.n_input_tokens = rec.usage.input_total
        context.n_cache_tokens = rec.usage.input_cache_read
        context.n_output_tokens = rec.usage.output
        context.cost_usd = rec.usd_total
        context.metadata = {
            "harness": "kavel",
            "harness_sha": genome_sha(Path(__file__).parent.parent),
            "done_accepted": result.done_accepted,
            "turns": result.turns,
            "summary": result.summary[:500],
        }
