@echo off
rem Removes darktable Portable from the "Open with" list.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0App\OpenWith.ps1" -Remove
echo.
pause
