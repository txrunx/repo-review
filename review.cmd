@echo off
python "%~dp0review.py" %*
if "%~1"=="" pause
