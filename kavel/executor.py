"""Execution backends for the agent loop.

The loop itself is environment-agnostic: every touchpoint with the world
(shell commands, file I/O, recon, filesystem snapshots) goes through an
executor. LocalExecutor is the default (runs on this machine, in workdir);
evals/tb_agent.py provides a RemoteExecutor that drives a Harbor container
through the same interface.

Protocol (duck-typed):
    shell.run(command, timeout_s=None) -> (output, exit_code)
    read_file(path, start_line, end_line) -> str
    edit_file(path, old_str, new_str) -> str
    fs_snapshot() -> Hashable
    recon(cfg) -> (digest, stack, test_cmd)
    supports_state: bool   (STATE.md ledger + compaction handoff available)
    workdir: str
    close()
"""

from __future__ import annotations

from functools import partial

from kavel.context import recon as recon_mod
from kavel.harness import Recon
from kavel.middleware.loop_breaker import fs_snapshot
from kavel.tools import files
from kavel.tools.bash import BashSession


class LocalExecutor:
    supports_state = True
    vision_capable = False  # set by run_task from the model's modality

    def __init__(self, workdir: str):
        self.workdir = str(workdir)
        self.shell = BashSession(cwd=self.workdir)
        self.fs_snapshot = partial(fs_snapshot, self.workdir)

    def read_file(self, path: str, start_line: int = 1, end_line: int | None = None):
        if self.vision_capable and files.is_image(path):
            p, err = files._in_workspace(path, self.workdir)  # contain the image read too
            if p is None:
                return err
            if p.is_file():
                img = files.prepare_image(p.read_bytes(), path)
                if img is not None:
                    return img
        return files.read_file(path, start_line, end_line, cwd=self.workdir)

    def edit_file(self, path: str, old_str: str, new_str: str) -> str:
        return files.edit_file(path, old_str, new_str, cwd=self.workdir)

    def recon(self, cfg: Recon) -> tuple[str, str, str | None]:
        return recon_mod.run_recon(self.workdir, cfg)

    def close(self) -> None:
        self.shell.close()
