@echo off
REM One-click crawl for the DS593 consent-audit project.
cd /d "%~dp0"
where python >nul 2>nul || (echo Python not found on PATH. Install Python 3.10+ from python.org and tick "Add to PATH". & pause & exit /b 1)
if not exist .venv-audit\Scripts\python.exe ( echo [1/5] Creating virtual environment... & python -m venv .venv-audit )
set PY=.venv-audit\Scripts\python.exe
echo [2/5] Installing packages...
%PY% -m pip install -q -r requirements.txt || (echo pip install failed & pause & exit /b 1)
echo [3/5] Installing Chromium for Playwright...
%PY% -m playwright install chromium || (echo browser install failed & pause & exit /b 1)
echo [4/5] Crawling 50 OneTrust sites x 3 arms x 2 repeats (about 30 minutes). Safe to re-run if interrupted.
%PY% audit.py --sites OneTrust_Websites.xlsx --out results\onetrust_run1 --repeats 2
echo [5/5] Analyzing...
%PY% analyze.py results\onetrust_run1 --figures
%PY% make_numbers.py results\onetrust_run1
echo.
echo DONE. Results are in results\onetrust_run1 Done.
pause
