#!/usr/bin/env bash
# ./trace.sh --state <folder> [ticket] [--full]
set -euo pipefail
export PYTHONPATH="$(cd "$(dirname "$0")" && pwd)"
exec python3 -m agent.trace "$@"
