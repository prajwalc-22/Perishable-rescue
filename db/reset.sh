#!/usr/bin/env bash
# Drop and recreate the schema, trigger, views and seed data.
set -euo pipefail
cd "$(dirname "$0")/.."
python -m db.setup "$@"
