#!/bin/sh
# Render free plans have no pre-deploy hook, so migrate on every boot (idempotent).
set -e
alembic upgrade head
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
