"""The core loop. A plain ReAct loop with strict message discipline:

    [system]    byte-identical across ALL turns and tasks (cache-stable)
    [task]      task description + recon digest + STATE.md contents
    [turn 1..n] strictly append-only; nothing is rewritten in place

Everything the loop does is parameterized by kavel.toml (the genome) and
reported into the JSONL trace. Mechanisms toggle via cfg.flags so the
report can show per-mechanism ablations.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from kavel.adapters.base import ModelAdapter, context_tokens
from kavel.context import compactor, ledger
from kavel.context.diet import ObservationDiet
from kavel.executor import LocalExecutor
from kavel.governor import Governor
from kavel.harness import HarnessConfig
from kavel.middleware.checker import run_checker, verify_evidence
from kavel.middleware.loop_breaker import LoopBreaker
from kavel.middleware.retry_guard import RetryGuard, cmd_hash
from kavel.tools import files
from kavel.trace import TraceRecorder

MAX_TURNS = 200  # backstop; the governor is the real limit
MAX_DONE_REJECTS = 6  # after this many rejected completions, stop paying for
# retries and let the external verifier judge the filesystem as-is (a real
# DeepSeek run burned 250k tokens on 31 consecutive malformed done calls)


@dataclass
class AgentResult:
    outcome: str  # "pass" | "fail"
    done_accepted: bool
    summary: str
    turns: int


def run_task(
    task: str,
    workdir: str,
    model: ModelAdapter,
    cfg: HarnessConfig,
    rec: TraceRecorder,
    cheap_model: ModelAdapter | None = None,
    verifier: Callable[[], bool] | None = None,
    executor=None,
) -> AgentResult:
    executor = executor or LocalExecutor(workdir)
    # The harness adapts to the model: read_file only returns images when the
    # active model can actually accept them (auto-detected from the adapter).
    executor.vision_capable = getattr(model, "supports_vision", False)
    shell = executor.shell
    diet = ObservationDiet(cfg.diet, enabled=cfg.flag("diet"), dedupe_enabled=cfg.diet.dedupe and cfg.flag("dedupe"))
    governor = Governor(cfg.budget, enabled=cfg.flag("governor"))
    retry_guard = RetryGuard(enabled=cfg.flag("retry_guard"))
    loop_breaker = LoopBreaker(cfg.middleware, workdir, enabled=cfg.flag("loop_breaker"),
                               snapshot_fn=executor.fs_snapshot)

    task_message = f"## Task\n{task}"
    if cfg.recon.enabled and cfg.flag("recon"):
        digest, stack, test_cmd = executor.recon(cfg.recon)
        rec.recon(chars=len(digest), stack=stack, test_cmd=test_cmd)
        task_message += f"\n\n{digest}"
    if executor.supports_state:
        state = ledger.read_state(workdir)
        if state:
            task_message += f"\n\n## STATE.md (from previous context)\n{state}"
    if os.environ.get("KAVEL_PLAN"):
        # Probe B (plan arm): the model writes its own plan via its own tools -
        # no harness-side state needed.
        task_message += (
            "\n\n## Required first step\nBefore taking any action, write a numbered "
            "3-6 step plan to PLAN.md, then follow it."
        )

    messages: list[dict] = [
        {"role": "system", "content": cfg.system_prompt()},
        {"role": "user", "content": task_message},
    ]
    done_accepted, summary, checker_retries, done_rejects = False, "", 0, 0

    turn = 0
    while turn < MAX_TURNS and not done_accepted:
        turn += 1
        if governor.exhausted:
            rec.governor(turn, "exhausted", governor.fraction)
            break

        assistant, usage, latency_ms = model.complete(messages, files.TOOL_SPECS)
        governor.add(usage.total)
        rec.llm(turn, usage, latency_ms)
        messages.append(assistant)

        gauge = governor.note()
        if gauge:
            tier, note = gauge
            rec.governor(turn, tier, governor.fraction)
            if note:
                messages.append({"role": "user", "content": f"[harness] {note}"})

        calls = assistant.get("tool_calls", [])
        if not calls:
            messages.append({"role": "user", "content": "[harness] Use a tool, or call done with verification evidence."})
            continue

        for call in calls:
            name, args = call["name"], call["arguments"]
            if not isinstance(args, dict):  # malformed args: feedback, not a crash
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": "[error] tool arguments must be a JSON object"})
                continue
            if name == "done":
                accepted, feedback, checker_retries = _handle_done(
                    task, args, shell, cfg, rec, cheap_model, governor, turn, checker_retries
                )
                if accepted:
                    done_accepted, summary = True, str(args.get("summary", ""))
                    break
                done_rejects += 1
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": feedback})
                redirect = loop_breaker.observe_call(f"done:{cmd_hash(str(sorted(args.items())))}")
                if redirect:
                    rec.middleware(turn, "loop_breaker", "repeated identical done call")
                    messages.append({"role": "user", "content": f"[harness] {redirect}"})
                continue
            observation, cmd_key, exit_code = _run_tool(name, args, executor, retry_guard, rec, turn)
            if isinstance(observation, dict) and "image" in observation:
                # Multimodal read: chat-completions can't carry an image in a
                # tool message, so the tool turn gets a text breadcrumb and the
                # image rides in a follow-up user message (downscaled + token-
                # budgeted by the vision diet in files.prepare_image).
                rec.tool(turn, name, cmd_hash(cmd_key), observation["raw_chars"],
                         observation["est_tokens"], dieted=True, dedupe_hit=False, exit_code=None,
                         cmd=cmd_key)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": observation["text"]})
                messages.append({"role": "user", "content": [
                    {"type": "text", "text": observation["caption"]},
                    {"type": "image_url", "image_url": {"url": observation["image"],
                                                        "detail": observation["detail"]}},
                ]})
                redirect = loop_breaker.observe_call(cmd_key)
                if redirect:
                    rec.middleware(turn, "loop_breaker", "repeated identical call")
                    messages.append({"role": "user", "content": f"[harness] {redirect}"})
                continue
            if name == "read_file" and os.environ.get("KAVEL_PROBE_FULLREAD"):
                # Probe A: reads bypass the diet so the whole artifact reaches the
                # model un-fragmented (render_read already served it un-capped).
                rec.tool(turn, name, cmd_hash(cmd_key), len(observation), len(observation),
                         dieted=False, dedupe_hit=False, exit_code=exit_code, cmd=cmd_key)
                messages.append({"role": "tool", "tool_call_id": call["id"], "content": observation})
                redirect = loop_breaker.observe_call(cmd_key)
                if redirect:
                    rec.middleware(turn, "loop_breaker", "repeated identical call")
                    messages.append({"role": "user", "content": f"[harness] {redirect}"})
                continue
            result = diet.process(observation, turn, source_hint=args.get("path", ""))
            rec.tool(
                turn, name, cmd_hash(cmd_key), result.raw_chars, result.sent_chars,
                dieted=result.dieted, dedupe_hit=result.dedupe_hit, exit_code=exit_code,
                cmd=cmd_key,
            )
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": result.text})
            redirect = loop_breaker.observe_call(cmd_key)
            if redirect:
                rec.middleware(turn, "loop_breaker", "repeated identical call")
                messages.append({"role": "user", "content": f"[harness] {redirect}"})
        if done_accepted:
            break
        if done_rejects >= MAX_DONE_REJECTS:
            rec.middleware(turn, "done_loop_abort",
                           f"{done_rejects} rejected completions - judging filesystem as-is")
            break

        redirect = loop_breaker.observe_turn()
        if redirect:
            rec.middleware(turn, "loop_breaker", "no filesystem progress")
            messages.append({"role": "user", "content": f"[harness] {redirect}"})

        if (
            cfg.flag("compaction")
            and executor.supports_state
            and cheap_model is not None
            and context_tokens(messages) > cfg.compaction.trigger_context_tokens
        ):
            before = context_tokens(messages)
            state_text, distill_usage = compactor.compact(
                messages, workdir, cfg.compaction, cheap_model, rec.handoffs + 1
            )
            governor.add(distill_usage.total)
            rec.llm(turn, distill_usage, 0)
            rec.compaction(turn, before, len(state_text))
            messages = [
                messages[0],
                {"role": "user", "content": f"## Task\n{task}\n\n## STATE.md (handoff from previous context)\n{state_text}"},
            ]

    executor.close()
    solved = verifier() if verifier is not None else done_accepted
    outcome = "pass" if solved else "fail"
    rec.final(outcome)
    return AgentResult(outcome, done_accepted, summary, turn)


def _run_tool(
    name: str, args: dict, executor,
    retry_guard: RetryGuard, rec: TraceRecorder, turn: int,
) -> tuple[str, str, int | None]:
    """Execute one tool call. Returns (raw_observation, cmd_key, exit_code)."""
    if name == "bash":
        command = str(args.get("command", ""))
        blocked = retry_guard.check(command)
        if blocked:
            rec.middleware(turn, "retry_guard", f"blocked exact retry of cmd {cmd_hash(command)}")
            return blocked, command, None
        output, exit_code = executor.shell.run(command, timeout_s=args.get("timeout_s"))
        retry_guard.record(command, exit_code)
        return output or f"(no output, exit {exit_code})", command, exit_code
    if name == "read_file":
        key = f"read:{args.get('path')}:{args.get('start_line', 1)}:{args.get('end_line')}"
        return executor.read_file(
            str(args.get("path", "")), int(args.get("start_line", 1) or 1),
            args.get("end_line"),
        ), key, None
    if name == "edit_file":
        key = f"edit:{args.get('path')}:{cmd_hash(str(args.get('old_str', '')))}"
        return executor.edit_file(
            str(args.get("path", "")), str(args.get("old_str", "")),
            str(args.get("new_str", "")),
        ), key, None
    return f"[error] unknown tool {name!r}", name, None


def _handle_done(
    task: str, args: dict, shell, cfg: HarnessConfig,
    rec: TraceRecorder, cheap_model: ModelAdapter | None, governor: Governor,
    turn: int, checker_retries: int,
) -> tuple[bool, str, int]:
    """Two-stage done-means-done (§4.5). Returns (accepted, feedback, retries)."""
    evidence = verify_evidence(args.get("verification_evidence") or {}, shell)
    rec.evidence(turn, evidence.claim, evidence.rerun_output[-200:], evidence.reproduced)
    if not evidence.reproduced:
        return False, f"[completion rejected] {evidence.detail}", checker_retries

    # Execution-based verification (a test/build command exited 0) is objective
    # proof - stronger than a subjective LLM review. Skip the checker: it adds
    # cost and can falsely reject test-verified completions (the go/counter
    # cap-hit pathology). The checker still guards the weaker content-match path.
    if evidence.exec_verified:
        rec.checker("DONE", "execution-verified (test command exited 0); checker skipped")
        return True, "", checker_retries

    if not (cfg.middleware.checker_enabled and cfg.flag("checker")) or cheap_model is None:
        return True, "", checker_retries

    verdict, reason, usage = run_checker(task, str(args.get("summary", "")), evidence, shell, cheap_model)
    governor.add(usage.total)
    rec.llm(turn, usage, 0)
    rec.checker(verdict, reason, retry=checker_retries)
    if verdict == "DONE":
        return True, "", checker_retries
    # NOT_DONE always rejects - never accept just because retries ran out (that
    # manufactured false successes on `kavel run`, which has no external verifier).
    # The MAX_DONE_REJECTS loop abort bounds the cost; the verifier (or its
    # absence) then judges the filesystem as-is.
    return False, f"[completion rejected by checker] {reason}", checker_retries + 1
