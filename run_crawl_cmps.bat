@echo off
REM Cookiebot + CookieYes crawl for the DS593 consent-audit project.
cd /d "%~dp0"
if exist .venv-audit\Scripts\python.exe goto :haveenv
set BASEPY=
where python >nul 2>nul && set BASEPY=python
if not defined BASEPY where py >nul 2>nul && set BASEPY=py -3
if not defined BASEPY if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" set BASEPY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"
if not defined BASEPY (echo Could not find Python. & pause & exit /b 1)
echo Creating virtual environment...
%BASEPY% -m venv .venv-audit
:haveenv
set PY=.venv-audit\Scripts\python.exe
echo [1/5] Checking packages and browser...
%PY% -m pip install -q -r requirements.txt || (echo pip install failed & pause & exit /b 1)
%PY% -m playwright install chromium || (echo browser install failed & pause & exit /b 1)
echo [2/5] Confirming which candidate sites really use Cookiebot / CookieYes (about 10 minutes)...
if not exist site_lists\sites_cookiebot.csv %PY% detect_cmps.py site_lists\candidates_cookiebot.csv --expect cookiebot --out site_lists\sites_cookiebot.csv --keep 50
if not exist site_lists\sites_cookieyes.csv %PY% detect_cmps.py site_lists\candidates_cookieyes.csv --expect cookieyes --out site_lists\sites_cookieyes.csv --keep 50
echo [3/5] Crawling Cookiebot sites (about 25 minutes). Safe to re-run if interrupted.
%PY% audit.py --sites site_lists\sites_cookiebot.csv --out results\cookiebot_run1 --repeats 2 --concurrency 8
echo [4/5] Crawling CookieYes sites (about 25 minutes). Safe to re-run if interrupted.
%PY% audit.py --sites site_lists\sites_cookieyes.csv --out results\cookieyes_run1 --repeats 2 --concurrency 8
echo [5/5] Analyzing...
%PY% analyze.py results\cookiebot_run1 --figures
%PY% analyze.py results\cookieyes_run1 --figures
echo.
echo DONE. Results are in results\cookiebot_run1 and results\cookieyes_run1
pause
