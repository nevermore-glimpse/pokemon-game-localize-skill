@echo off
cd /d "%~dp0"
echo Installing Python dependencies for pokemon-game-localize...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Failed. Make sure Python 3.9+ is installed and on PATH.
  echo Download: https://www.python.org/downloads/
) else (
  echo.
  echo Done. Run: python pkmn.py doctor
)
pause
