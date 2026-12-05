#!/usr/bin/env bash
# Build steps for Render if you set the service up by hand instead of with render.yaml.
# Use "bash build.sh" as the Build Command (works even if the file isn't marked executable).
set -o errexit
pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input
