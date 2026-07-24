@echo off
"%~dp0..\.venv\Scripts\python.exe" "%~dp0..\src\preprocessing\iterative_dictionary_bootstrap.py" %*
exit /b %ERRORLEVEL%
