#!/usr/bin/env sh
cd "$(dirname "$0")"
echo "Installing Python dependencies for pokemon-game-localize..."
echo "[1/2] Tsinghua mirror..."
if python3 -m pip install -r requirements.txt \
    -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 30 --retries 1; then
  echo "Done. Run: python3 pkmn.py doctor"
  exit 0
fi

echo
echo "Tsinghua mirror failed, trying official PyPI..."
if python3 -m pip install -r requirements.txt \
    -i https://pypi.org/simple --timeout 60 --retries 2; then
  echo "Done. Run: python3 pkmn.py doctor"
  exit 0
fi

echo
echo "Failed. Make sure Python 3.9+ and pip are installed."
exit 1
