@echo off
rem Adds darktable Portable to the "Open with" list (current user only).
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0App\OpenWith.ps1"
echo.
pause
