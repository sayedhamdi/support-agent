#!/usr/bin/env bash
# ./eval.sh [--options ...] [--sets ...] [--runs N]   (see evals/run.py)
set -euo pipefail
cd "$(dirname "$0")"
exec python3 evals/run.py "$@"
