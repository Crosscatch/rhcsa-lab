#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
python_bin=.venv/bin/python
[[ -x $python_bin ]] || python_bin=python3
exec "$python_bin" -m backend.cli "$@"
