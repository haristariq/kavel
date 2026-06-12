"""Persistent shell session: env, cwd, and installs survive across calls.

This is the GLM-5 lesson from the Self-Harness study built in as a
default rather than rediscovered by the loop. One long-lived bash process
per task; each command is bracketed by a sentinel that carries the exit
code, so output framing is unambiguous. A reader thread feeds a queue -
the only way to get reliable timeouts over a buffered pipe.
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import time
import uuid


class BashSession:
    def __init__(self, cwd: str | None = None, timeout_s: int = 120):
        self.timeout_s = timeout_s
        self.cwd = cwd
        self._start()

    def _start(self) -> None:
        self._proc = subprocess.Popen(
            ["bash", "--norc", "--noprofile"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            cwd=self.cwd,
            text=True,
            bufsize=1,
            env={**os.environ, "GIT_PAGER": "cat", "PAGER": "cat", "TERM": "dumb"},
        )
        self._lines: queue.Queue[str | None] = queue.Queue()
        t = threading.Thread(target=self._reader, args=(self._proc, self._lines), daemon=True)
        t.start()

    @staticmethod
    def _reader(proc: subprocess.Popen, lines: queue.Queue) -> None:
        assert proc.stdout
        for line in proc.stdout:
            lines.put(line)
        lines.put(None)  # EOF marker

    def run(self, command: str, timeout_s: int | None = None) -> tuple[str, int]:
        """Returns (output, exit_code). Exit code -1 means timeout/kill."""
        if self._proc.poll() is not None:
            self._start()
        sentinel = f"__KAVEL_DONE_{uuid.uuid4().hex[:12]}__"
        assert self._proc.stdin
        try:
            self._proc.stdin.write(f"{command}\nprintf '\\n%s %s\\n' {sentinel} $?\n")
            self._proc.stdin.flush()
        except BrokenPipeError:
            self._start()
            return ("[shell died; restarted - re-run the command]", -1)

        limit = timeout_s or self.timeout_s
        deadline = time.monotonic() + limit
        out: list[str] = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                line = self._lines.get(timeout=remaining)
            except queue.Empty:
                break
            if line is None:  # shell process exited
                return ("".join(out).rstrip("\n") + "\n[shell exited; restarted]", -1)
            if line.startswith(sentinel):
                parts = line.split()
                code = int(parts[1]) if len(parts) > 1 and parts[1].lstrip("-").isdigit() else -1
                return ("".join(out).rstrip("\n"), code)
            out.append(line)
        # Timeout: kill the wedged session; a fresh one spawns on next call.
        self._proc.kill()
        return ("".join(out).rstrip("\n") + f"\n[command timed out after {limit}s; shell restarted]", -1)

    def close(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
