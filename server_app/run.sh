#!/bin/sh
set -eu
cd -- "$(dirname "$0")"

if [ -x .venv/bin/python ]; then
    python=.venv/bin/python
else
    python=python3
fi
if ! command -v "$python" >/dev/null 2>&1; then
    printf '%s\n' 'Python 3.11 or newer is required. Install Python and run this script again.' >&2
    exit 1
fi
"$python" -c 'import sys; sys.exit("Python 3.11 or newer is required by the pinned dependencies.") if sys.version_info < (3, 11) else None'

if ! .venv/bin/python -m pip --version >/dev/null 2>&1; then
    printf '%s\n' 'Creating the local Python environment in server_app/.venv...'
    if ! "$python" -m venv .venv; then
        printf '%s\n' 'Could not create .venv. Install Python venv support (python3-venv on Debian/Ubuntu), then run this script again.' >&2
        exit 1
    fi
fi

# Pip reuses satisfied requirements locally; only missing or changed packages download.
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py import_questions
exec .venv/bin/python manage.py runserver 127.0.0.1:8000 --noreload
