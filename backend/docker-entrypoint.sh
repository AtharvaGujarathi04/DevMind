#!/bin/sh
# Applies database migrations, then starts the given command. Set RUN_MIGRATIONS=false to skip.
set -e
if [ "${RUN_MIGRATIONS:-true}" = "true" ]; then
  echo "Running database migrations..."
  alembic upgrade head
fi
exec "$@"
