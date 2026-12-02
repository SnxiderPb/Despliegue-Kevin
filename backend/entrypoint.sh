#!/bin/sh
set -eu

flask --app backend.app:create_app db upgrade
flask --app backend.app:create_app ensure-admin
exec gunicorn \
  --bind "0.0.0.0:${PORT:-3000}" \
  --workers 1 \
  --threads 4 \
  --access-logfile - \
  --error-logfile - \
  'wsgi:app'
