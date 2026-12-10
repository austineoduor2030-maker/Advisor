#!/usr/bin/env bash
# Render build step. Runs on every deploy.
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
if [ "$RESET_DB" = "1" ]; then
  python manage.py reset_db
fi
python manage.py migrate --no-input

# Optional one-time helpers (set these environment variables on Render, then remove them again):
# - DJANGO_SUPERUSER_USERNAME / DJANGO_SUPERUSER_PASSWORD / DJANGO_SUPERUSER_EMAIL: creates an admin login.
# - SEED_DEMO=1 (+ DEMO_PASSWORD): loads the fake demo students/staff. Public demo only, never real data.
if [ -n "$DJANGO_SUPERUSER_USERNAME" ]; then
  python manage.py createsuperuser --no-input || true
fi
if [ "$SEED_DEMO" = "1" ]; then
  python manage.py seed_demo --force --password "${DEMO_PASSWORD:?Set DEMO_PASSWORD to a strong password}"
fi
