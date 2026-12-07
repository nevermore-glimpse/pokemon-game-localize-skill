#!/usr/bin/env sh
set -e
cd "$(dirname "$0")"
echo "Installing Python dependencies for pokemon-game-localize..."
python3 -m pip install -r requirements.txt
echo "Done. Run: python3 pkmn.py doctor"
