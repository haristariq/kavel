#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
source .env
export PYTHONPATH=.
export KAVEL_MODEL="${KAVEL_MODEL:-openrouter:deepseek/deepseek-v4-flash}"
exec .venv/bin/harbor run --dataset terminal-bench@2.0 \
    --agent-import-path evals.tb_agent:KavelAgent \
    -i "extract-elf" -i "fix-git" -i "git-multibranch" -i "regex-log" -i "log-summary-date-ranges" -i "openssl-selfsigned-cert" -i "sqlite-db-truncate" -i "password-recovery" -i "vulnerable-secret" -i "fix-code-vulnerability" -i "multi-source-data-merger" -i "large-scale-text-editing" -i "dna-insert" -i "polyglot-c-py" -i "write-compressor" -i "query-optimize" -i "largest-eigenval" -i "constraints-scheduling" -i "gcode-to-text" -i "mailman" -i "git-leak-recovery" -i "sanitize-git-repo" -i "nginx-request-logging" -i "financial-document-processor" -i "dna-assembly" -i "regex-chess" -i "chess-best-move" -i "schemelike-metacircular-eval" -i "prove-plus-comm" -i "overfull-hbox" -i "db-wal-recovery" -i "headless-terminal" \
    -n 4 --jobs-dir traces/harbor-jobs --job-name "${1:-kavel-tb2-v1}" -q -y
