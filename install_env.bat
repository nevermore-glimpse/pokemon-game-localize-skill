@echo off
cd /d "%~dp0"
echo Installing Python dependencies for pokemon-game-localize...
echo [1/2] Tsinghua mirror...
python -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple --timeout 30 --retries 1
if not errorlevel 1 goto ok

echo.
echo Tsinghua mirror failed, trying official PyPI...
python -m pip install -r requirements.txt -i https://pypi.org/simple --timeout 60 --retries 2
if not errorlevel 1 goto ok

echo.
echo Failed. Make sure Python 3.9+ is installed and on PATH.
echo Download: https://www.python.org/downloads/
if "%~1"=="" pause
exit /b 1

:ok
echo.
echo Done. Run: python pkmn.py doctor
if "%~1"=="" pause
exit /b 0
