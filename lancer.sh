#!/usr/bin/env bash
# Starts Edison on Linux, once installer.sh has been run.
cd "$(dirname "${BASH_SOURCE[0]}")" || exit 1

if [ ! -x venv/bin/python ]; then
    echo "Edison n'est pas encore installé. Lancez d'abord : bash installer.sh" >&2
    exit 1
fi
exec venv/bin/python -m edison
