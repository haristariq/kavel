"""STATE.md - the on-disk state file. Memory lives on disk, not in
context; the compactor writes it and fresh contexts start from it."""

from __future__ import annotations

from pathlib import Path

SECTION_TITLES = {
    "facts": "Facts learned",
    "files_touched": "Files touched",
    "done": "Done",
    "next": "Next",
    "open_errors": "Open errors",
}


def state_path(workdir: str | Path) -> Path:
    return Path(workdir) / "STATE.md"


def read_state(workdir: str | Path) -> str:
    p = state_path(workdir)
    return p.read_text(encoding="utf-8") if p.exists() else ""


def write_state(workdir: str | Path, sections: dict[str, str], handoff_n: int) -> str:
    """Render the five fixed headings and persist. Returns the rendered text."""
    parts = [f"# STATE.md (handoff {handoff_n})"]
    for key, title in SECTION_TITLES.items():
        body = sections.get(key, "").strip() or "(none)"
        parts.append(f"## {title}\n{body}")
    text = "\n\n".join(parts) + "\n"
    state_path(workdir).write_text(text, encoding="utf-8")
    return text
