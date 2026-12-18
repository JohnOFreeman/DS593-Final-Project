@echo off
REM Re-run the reject arm on CookieYes sites that use the US "Do Not Sell or Share" banner.
cd /d "%~dp0"
set PY=.venv-audit\Scripts\python.exe
%PY% audit.py --sites site_lists\sites_cookieyes.csv --only adelfibanking.com,ahrefs.com,aprio.com,c3.ai,cin7.com,domaintools.com,firemon.com,gocanvas.com,gwi.com,incidentiq.com,languageline.com,panopto.com,sirva.com,teachingstrategies.com,timetreeapp.com --arms reject --repeats 2 --concurrency 8 --screenshots --out results\cookieyes_us_optout
echo.
echo DONE.
pause
