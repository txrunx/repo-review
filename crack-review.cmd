@echo off
rem Starts Claude in this terminal and lets it do the full review, with the chapters PDF.
if "%~1"=="" (
  echo Use it like this: .\crack-review.cmd https://github.com/owner/project
  exit /b 1
)
where claude >nul 2>nul
if errorlevel 1 (
  echo Claude Code is not installed for the terminal yet. Install it once with:
  echo   winget install Anthropic.ClaudeCode
  echo Then close this terminal, open a new one, and run this again.
  exit /b 1
)
cd /d "%~dp0"
call claude "/crack-review %~1"
