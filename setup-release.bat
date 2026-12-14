@echo off
setlocal
py -3.12 "%~dp0agent\tools\setup_release.py" %*
exit /b %errorlevel%
