#!/usr/bin/env bash
# TB2-Pro / 32, BOTH harnesses, identical settings (CAMPAIGN2.md protocol).
# Same dataset, same 32 frozen tasks, same model (V4 Pro), same -n/-k/timeouts.
# Kavel: frozen Pro genome (400k governor cap, 24k max_tokens, price-sort routing).
# OpenCode: harbor built-in agent, same Pro model. Judged in normalized $/solve.
set -euo pipefail
cd "$(dirname "$0")/.."
source .env
export PYTHONPATH=.

TASKS=(extract-elf fix-git git-multibranch regex-log log-summary-date-ranges \
  openssl-selfsigned-cert sqlite-db-truncate password-recovery vulnerable-secret \
  fix-code-vulnerability multi-source-data-merger large-scale-text-editing dna-insert \
  polyglot-c-py write-compressor query-optimize largest-eigenval constraints-scheduling \
  gcode-to-text mailman git-leak-recovery sanitize-git-repo nginx-request-logging \
  financial-document-processor dna-assembly regex-chess chess-best-move \
  schemelike-metacircular-eval prove-plus-comm overfull-hbox db-wal-recovery headless-terminal)
IFLAGS=(); for t in "${TASKS[@]}"; do IFLAGS+=(-i "$t"); done

PRO=deepseek/deepseek-v4-pro

echo "=========================================================="
echo ">>> KAVEL-PRO TB2/32  ($(date +%H:%M:%S))"
echo "=========================================================="
KAVEL_MODEL="openrouter:${PRO}" \
KAVEL_MAX_TASK_TOKENS=400000 \
KAVEL_MAX_TOKENS=24576 \
.venv/bin/harbor run --dataset terminal-bench@2.0 \
  --agent-import-path evals.tb_agent:KavelAgent \
  "${IFLAGS[@]}" -n 6 -k 1 \
  --jobs-dir traces/harbor-jobs --job-name kavel-tb2-pro-v1 -q -y
echo ">>> KAVEL-PRO DONE ($(date +%H:%M:%S))"

echo "=========================================================="
echo ">>> OPENCODE-PRO TB2/32  ($(date +%H:%M:%S))"
echo "=========================================================="
.venv/bin/harbor run --dataset terminal-bench@2.0 \
  --agent opencode -m "openrouter/${PRO}" \
  --ae "OPENROUTER_API_KEY=${OPENROUTER_API_KEY}" \
  "${IFLAGS[@]}" -n 6 -k 1 \
  --jobs-dir traces/harbor-jobs --job-name oc-tb2-pro-v1 -q -y
echo ">>> OPENCODE-PRO DONE ($(date +%H:%M:%S))"
echo "TB2-PRO BOTH COMPLETE ($(date +%H:%M:%S))"
