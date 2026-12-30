@echo off
rem Runs match_dng_to_jpg.py with the package's own Python and passes every option on.
rem No path is set here: give them as options (README.txt has an example, --help lists them all).
setlocal EnableExtensions DisableDelayedExpansion
set "PY=%~dp0..\python\python.exe"
if not exist "%PY%" (
  1>&2 echo Error: "%PY%" not found. Unzip the whole mcp-processes folder, or run match_dng_to_jpg.py with a Python that has NumPy and Pillow.
  exit /b 1
)
"%PY%" -X utf8 "%~dp0match_dng_to_jpg.py" %*
set "CODE=%ERRORLEVEL%"
rem Double-clicked, without options: keep the message on screen.
if "%~1"=="" pause
exit /b %CODE%
