#!/usr/bin/env bash
cd "$(dirname "$0")/backend"
PYBIN=./.venv/bin/python; [ -x "$PYBIN" ] || PYBIN=python3
exec $PYBIN -m pytest tests/ -q "$@"
