"""Loads kavel.toml - the harness genome - and exposes the declared
editable surfaces as validated config objects.

The self-improvement loop edits the TOML file only; this module is the
single place where genome fields become runtime behavior.
"""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field, model_validator


class Instructions(BaseModel):
    bootstrap: str = ""
    execution: str = ""
    verification: str = ""


class Budget(BaseModel):
    # Validated semantically, not just syntactically: a zero/negative cap
    # divides-by-zero in the governor, and inverted thresholds break the
    # chess-clock. Miner candidates pass through here, so this is the guard.
    max_tokens_per_task: int = Field(250_000, gt=0)
    wrapup_threshold: float = Field(0.80, gt=0, le=1)
    halftime_threshold: float = Field(0.50, gt=0, le=1)
    show_gauge: bool = True

    @model_validator(mode="after")
    def _ordered(self) -> "Budget":
        if not (self.halftime_threshold < self.wrapup_threshold):
            raise ValueError("budget thresholds must satisfy 0 < halftime < wrapup <= 1")
        return self


class Recon(BaseModel):
    enabled: bool = True
    tree_depth: int = Field(2, ge=1)
    max_chars: int = Field(6_000, gt=0)


class Diet(BaseModel):
    max_obs_chars: int = Field(6_000, gt=0)
    head_lines: int = Field(60, ge=0)
    tail_lines: int = Field(20, ge=0)
    dedupe: bool = True


class Compaction(BaseModel):
    trigger_context_tokens: int = 60_000
    handoff_sections: list[str] = Field(
        default_factory=lambda: ["facts", "files_touched", "done", "next", "open_errors"]
    )


class Middleware(BaseModel):
    loop_breaker_window: int = 5
    no_progress_turns: int = 8
    checker_enabled: bool = True
    checker_max_retries: int = 1


class Skills(BaseModel):
    paths: list[str] = Field(default_factory=list)


class HarnessConfig(BaseModel):
    instructions: Instructions = Field(default_factory=Instructions)
    budget: Budget = Field(default_factory=Budget)
    recon: Recon = Field(default_factory=Recon)
    diet: Diet = Field(default_factory=Diet)
    compaction: Compaction = Field(default_factory=Compaction)
    middleware: Middleware = Field(default_factory=Middleware)
    skills: Skills = Field(default_factory=Skills)

    # Ablation flags - not genome surfaces; set by the bench harness so the
    # report can show per-mechanism ablations (§4).
    flags: dict[str, bool] = Field(default_factory=dict)

    def flag(self, name: str, default: bool = True) -> bool:
        return self.flags.get(name, default)

    def system_prompt(self) -> str:
        """Byte-identical across all turns and all tasks (cache-stable).

        No timestamps, no per-turn text. Governor notes and middleware
        redirects are appended as user-role messages instead (§3.2).
        """
        skills = ""
        for p in self.skills.paths:
            path = Path(p)
            if path.exists():
                skills += f"\n\n## Skill: {path.stem}\n{path.read_text(encoding='utf-8').strip()}"
        return (
            "You are Kavel, a software engineering agent working in a terminal.\n"
            "You solve the given task using exactly three tools: bash, read_file, edit_file.\n"
            "The bash session is persistent: exports, cd, and installs survive across calls.\n\n"
            f"Bootstrap: {self.instructions.bootstrap}\n"
            f"Execution: {self.instructions.execution}\n"
            f"Verification: {self.instructions.verification}\n\n"
            "When the task is complete, call the `done` tool with a one-paragraph summary and\n"
            "verification_evidence: the exact command you ran and the output line proving success.\n"
            "The harness re-runs your evidence command; fabricated evidence is rejected."
            + skills
        )


def load_config(path: str | Path = "kavel.toml") -> HarnessConfig:
    path = Path(path)
    if not path.exists():
        return HarnessConfig()
    with path.open("rb") as fh:
        data = tomllib.load(fh)
    return HarnessConfig.model_validate(data)


def genome_sha(repo_dir: str | Path = ".") -> str:
    """Git commit of the genome - ties every run to an auditable version."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0:
            return out.stdout.strip()
    except OSError:
        pass
    return "dev"
