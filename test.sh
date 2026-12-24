#!/usr/bin/env bash
# Runs every test. No model needed.
set -euo pipefail
cd "$(dirname "$0")"
exec python3 -m unittest discover -s tests -t . "$@"
