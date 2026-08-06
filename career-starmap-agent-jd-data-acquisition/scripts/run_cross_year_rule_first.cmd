@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0run_cross_year_rule_first.ps1" %*
exit /b %ERRORLEVEL%
