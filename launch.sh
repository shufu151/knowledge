#!/bin/sh
set -eu
export KH_API_HOST="${KH_API_HOST:-0.0.0.0}"
export KH_API_PORT="${KH_API_PORT:-8000}"
exec .venv/bin/python -Xutf8 api_app.py
