@echo off
setlocal
set "ROOT=%~dp0"
where pwsh.exe >nul 2>nul
if %ERRORLEVEL%==0 (
  pwsh.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\start.ps1" -Production -OpenBrowser
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT%scripts\start.ps1" -Production -OpenBrowser
)
if not %ERRORLEVEL%==0 (
  echo.
  echo OpenLabel could not start. Review the message above or check .run\backend.err.log.
  pause
  exit /b %ERRORLEVEL%
)
endlocal
