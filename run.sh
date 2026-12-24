#!/usr/bin/env bash
# ./run.sh --tickets <file> --api <url> --state <folder>
# Works from any folder. exec keeps the same process id, so kill -9 hits the agent itself.
set -euo pipefail
export PYTHONPATH="$(cd "$(dirname "$0")" && pwd)"
exec python3 -m agent "$@"
