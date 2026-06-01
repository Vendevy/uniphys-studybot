#!/usr/bin/env bash
# Launch the PhysicsBot web dashboard at http://localhost:5070
# Usage: bash dashboard.sh [--port N]
set -euo pipefail

cd "$(dirname "$0")"

# Build the React front-end bundle if it's missing (needs Node + npm).
if [ ! -f static/app.js ]; then
  echo "Building front-end bundle (one-time)…"
  [ -d node_modules ] || npm install
  npm run build
fi

source .venv/bin/activate
python -m studybot dashboard "$@"
