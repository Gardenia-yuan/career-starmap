@echo off
"%~dp0..\.venv\Scripts\python.exe" "%~dp0..\archive\source_workflows\dictionary_bootstrap\iterative_dictionary_bootstrap.py" %*
exit /b %ERRORLEVEL%
