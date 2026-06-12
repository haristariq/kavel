"""File tools with token-economy enforcement (§3.2).

read_file: line-numbered, capped at MAX_READ_LINES per call; full reads of
files longer than FULL_READ_LIMIT lines are rejected with a hint to read
ranges or grep. edit_file: str-replace only on existing files - whole-file
rewrites are rejected, because rewriting N lines to change 3 is a
quadratic output-token tax. Each rejection costs ~20 tokens and saves
thousands.
"""

from __future__ import annotations

import base64
import io
import math
import os
from pathlib import Path

MAX_READ_LINES = 200
FULL_READ_LIMIT = 400

# --- Vision diet (§ multimodal read) -------------------------------------
# OpenCode/Codex hand the raw image to the model. We instead downscale to a
# token budget and pick the cheapest `detail` that stays legible - same
# ability on image tasks at a fraction of the vision tokens. Knobs are env-
# tunable so an eval can sweep them without code changes.
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff"}
VISION_MAX_DIM = int(os.environ.get("KAVEL_VISION_MAX_DIM") or 1024)
VISION_DETAIL = (os.environ.get("KAVEL_VISION_DETAIL") or "auto").lower()


def is_image(path: str) -> bool:
    return Path(path).suffix.lower() in IMAGE_EXTS


def estimate_vision_tokens(size: tuple[int, int], detail: str) -> int:
    """OpenAI's image-token model: low = flat 85; high = 85 + 170 per 512px
    tile after fitting to 2048² then shortest side to 768."""
    if detail == "low":
        return 85
    w, h = size
    if max(w, h) > 2048:
        s = 2048 / max(w, h)
        w, h = w * s, h * s
    if min(w, h) > 768:
        s = 768 / min(w, h)
        w, h = w * s, h * s
    tiles = math.ceil(w / 512) * math.ceil(h / 512)
    return 85 + 170 * tiles


def prepare_image(raw: bytes, path: str) -> dict | None:
    """Downscale + re-encode an image into a token-budgeted data URL. Returns
    a multimodal observation dict, or None if the bytes aren't a real image
    (caller falls back to a text read). The executor only calls this when the
    active model is vision-capable (auto-detected), so a text-only model is
    never handed image input."""
    try:
        from PIL import Image

        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        return None
    ow, oh = img.size
    scale = min(1.0, VISION_MAX_DIM / max(ow, oh)) if max(ow, oh) else 1.0
    if scale < 1.0:
        img = img.resize((max(1, round(ow * scale)), max(1, round(oh * scale))), Image.LANCZOS)
    nw, nh = img.size
    detail = VISION_DETAIL
    if detail == "auto":
        # small/coarse images read fine at the flat 85-token low tier; only
        # spend tiles when there's detail worth resolving.
        detail = "low" if max(nw, nh) <= 512 else "high"
    buf = io.BytesIO()
    img.convert("RGB").save(buf, format="PNG", optimize=True)
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
    est = estimate_vision_tokens((nw, nh), detail)
    resized = f" → {nw}×{nh}" if scale < 1.0 else ""
    return {
        "image": url,
        "detail": detail,
        "caption": f"Image {path} ({ow}×{oh}{resized}). Read it and proceed.",
        "text": f"[image {path}: {ow}×{oh}{resized}, detail={detail}, ~{est} vision tokens - attached below]",
        "raw_chars": len(raw),
        "est_tokens": est,
    }


def render_read(path: str, lines: list[str], start_line: int = 1, end_line: int | None = None) -> str:
    """Shared line-numbering + cap logic; local and remote executors both
    use this so the token-economy rules are identical everywhere."""
    total = len(lines)

    if os.environ.get("KAVEL_PROBE_FULLREAD"):
        # Probe A: serve the whole file un-capped (the diet is also bypassed for
        # reads in agent.py) to test the comprehension-fragmentation hypothesis.
        body = "\n".join(f"{i}\t{lines[i - 1]}" for i in range(1, total + 1))
        return body if body else "[empty file]"

    if end_line is None:
        if total > FULL_READ_LIMIT:
            return (
                f"[rejected] {path} has {total} lines - full reads of >{FULL_READ_LIMIT}-line "
                f"files waste tokens. Read a range (start_line/end_line, ≤{MAX_READ_LINES} lines) "
                f"or locate what you need first: grep -n PATTERN {path}"
            )
        end_line = min(total, start_line + MAX_READ_LINES - 1)

    start_line = max(1, start_line)
    end_line = min(total, end_line)
    if end_line - start_line + 1 > MAX_READ_LINES:
        end_line = start_line + MAX_READ_LINES - 1
        capped = True
    else:
        capped = False

    out = [f"{i}\t{lines[i - 1]}" for i in range(start_line, end_line + 1)]
    body = "\n".join(out)
    if capped:
        body += f"\n[capped at {MAX_READ_LINES} lines - continue from line {end_line + 1}]"
    elif end_line < total:
        body += f"\n[{total - end_line} more lines - continue from line {end_line + 1}]"
    return body if body else "[empty file]"


def replace_in_content(content: str, old_str: str, new_str: str) -> tuple[str | None, str]:
    """Shared str-replace rule. Returns (new_content | None, message)."""
    count = content.count(old_str)
    if count == 0:
        return None, "[error] old_str not found in file - re-read the relevant range and match exactly"
    if count > 1:
        return None, f"[error] old_str matches {count} locations - include more surrounding lines to make it unique"
    return content.replace(old_str, new_str, 1), ""


def _in_workspace(path: str, cwd: str) -> tuple[Path | None, str]:
    """Resolve `path` against `cwd` and confine it to the workspace. Returns
    (resolved_path, "") if inside, else (None, error). Both sides are resolved
    so symlinks (macOS /private, Linux /tmp) canonicalize consistently - the
    only real containment guard the file tools have (bash is the escape hatch)."""
    base = Path(cwd).resolve()
    p = Path(path)
    full = (p if p.is_absolute() else base / p)
    try:
        full = full.resolve()
    except OSError:
        full = full.absolute()
    if full != base and base not in full.parents:
        return None, f"[error] {path} is outside the workspace - use a path inside it"
    return full, ""


def read_file(path: str, start_line: int = 1, end_line: int | None = None, cwd: str = ".") -> str:
    p, err = _in_workspace(path, cwd)
    if p is None:
        return err
    if not p.exists():
        return f"[error] {path} does not exist"
    if p.is_dir():
        return f"[error] {path} is a directory - use bash: ls {path}"
    try:
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as e:
        return f"[error] {e}"
    return render_read(path, lines, start_line, end_line)


def edit_file(path: str, old_str: str, new_str: str, cwd: str = ".") -> str:
    p, err = _in_workspace(path, cwd)
    if p is None:
        return err

    try:
        exists = p.exists()
    except OSError as e:
        return f"[error] cannot access {path}: {e}"

    if not exists:
        # Write-is-edit-on-a-new-path: creating a file is old_str="" on a
        # path that doesn't exist yet.
        if old_str:
            return f"[error] {path} does not exist; to create it, pass old_str=\"\""
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(new_str, encoding="utf-8")
        except OSError as e:
            # e.g. a hallucinated absolute path outside the workspace -
            # feedback, never a crash (a real run died on /home/... on macOS)
            return f"[error] cannot create {path}: {e} - use a path inside the workspace"
        return f"[created] {path} ({len(new_str.splitlines())} lines)"

    if not old_str:
        return (
            f"[rejected] {path} exists - whole-file rewrites are not allowed "
            "(quadratic output-token tax). Use str-replace: pass the exact lines to "
            "change as old_str and their replacement as new_str."
        )

    try:
        content = p.read_text(encoding="utf-8", errors="replace")
        new_content, msg = replace_in_content(content, old_str, new_str)
        if new_content is None:
            return msg
        p.write_text(new_content, encoding="utf-8")
    except OSError as e:
        return f"[error] cannot edit {path}: {e}"
    return f"[edited] {path}"


TOOL_SPECS = [
    {
        "name": "bash",
        "description": (
            "Run a command in a persistent bash session (exports, cd, installs survive "
            "across calls). Output over the size limit is truncated head+tail with an "
            "elision marker telling you how to page."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "The command to run"},
                "timeout_s": {"type": "integer", "description": "Optional timeout in seconds"},
            },
            "required": ["command"],
        },
    },
    {
        "name": "read_file",
        "description": (
            f"Read a file. Text files come back line-numbered (max {MAX_READ_LINES} lines per "
            f"call; full reads over {FULL_READ_LIMIT} lines are rejected - read ranges instead). "
            "Image files (png, jpg, gif, webp, bmp) are returned visually - you see the image "
            "directly. Use this to inspect any picture: screenshots, diagrams, charts, UI/board "
            "images, scanned documents, etc., instead of trying to parse the bytes in bash."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "start_line": {"type": "integer", "description": "1-based, default 1"},
                "end_line": {"type": "integer"},
            },
            "required": ["path"],
        },
    },
    {
        "name": "edit_file",
        "description": (
            "Edit a file by exact string replacement (old_str must match exactly once), "
            "or create a new file by passing old_str=\"\" on a path that doesn't exist. "
            "Whole-file rewrites of existing files are rejected."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "path": {"type": "string"},
                "old_str": {"type": "string"},
                "new_str": {"type": "string"},
            },
            "required": ["path", "old_str", "new_str"],
        },
    },
    {
        "name": "done",
        "description": (
            "Declare the task complete. verification_evidence must contain the exact "
            "command you ran and the output line proving success - the harness re-runs "
            "it and rejects the completion if the evidence doesn't reproduce."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "summary": {"type": "string"},
                "verification_evidence": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string"},
                        "expected_output": {"type": "string"},
                    },
                    "required": ["command", "expected_output"],
                },
            },
            "required": ["summary", "verification_evidence"],
        },
    },
]
