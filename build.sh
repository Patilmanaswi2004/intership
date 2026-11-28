#!/usr/bin/env bash
# Build step for Render / Railway / similar:   ./build.sh
set -o errexit
pip install -r requirements.txt
python manage.py collectstatic --noinput
python setup_db.py
