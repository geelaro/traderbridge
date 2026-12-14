#!/usr/bin/env bash
set -eu
npm --prefix frontend run build
exec pipenv run uvicorn api.main:app --host 127.0.0.1 --port 8000 "$@"
