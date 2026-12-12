#!/bin/sh
# Bring the database schema up to date, then serve. Running migrations on every start makes
# upgrading a matter of rebuilding and restarting; Alembic does nothing if already current.
set -e
alembic upgrade head
exec uvicorn leaselens.main:create_app --factory --host 0.0.0.0 --port 8000 --no-access-log
