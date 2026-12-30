@echo off
setlocal
set "ROOT=%~dp0"
where pwsh.exe >nul 2>nul
if %ERRORLEVEL%==0 (
  pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\stop.ps1"
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\stop.ps1"
)
if not %ERRORLEVEL%==0 (
  echo.
  echo OpenLabel could not be stopped cleanly.
  pause
  exit /b %ERRORLEVEL%
)
endlocal
