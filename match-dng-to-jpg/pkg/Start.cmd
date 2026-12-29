@echo off
rem Match DNG to JPG: starts KoboldCpp, its agent and the darktable helper.
rem To change a path or setting, edit the lines between here and "end of settings".
setlocal EnableExtensions DisableDelayedExpansion

set "KOBOLD=C:\Users\User\Documents\PortableApps\AI\KoboldCpp\koboldcpp.exe"
set "MODELS=D:\KoboldCpp_All_Versions\models"
set "DTMCP=C:\Users\User\Documents\PortableApps\darktablePortable\App\darktable\bin\darktable-mcp.exe"
set "DATA=D:\AI Projects Data\KoboldCPP\darktable MCP\Match DNG to JPG"

set "MODEL=%MODELS%\Qwen3.8-27B-Q4_K_M.gguf"
set "MMPROJ=%MODELS%\mmproj-Qwen3.8-27B-Q8_0.gguf"
set "CONTEXT=40960"
set "PORT=5001"
rem end of settings

set "ROOT=%~dp0"
set "PY=%ROOT%python\python.exe"
for %%F in ("%KOBOLD%" "%MODEL%" "%MMPROJ%" "%DTMCP%" "%PY%") do if not exist "%%~F" (
  echo Can't find %%~F
  echo Check the paths at the top of Start.cmd.
  if not defined MATCH_TEST pause
  exit /b 1
)

"%PY%" -I -X utf8 "%ROOT%app\setup.py" "%DTMCP%" "%DATA%" "%MODEL%"
if errorlevel 1 (
  if not defined MATCH_TEST pause
  exit /b 1
)
if defined MATCH_TEST exit /b 0

cd /d "%DATA%"
"%KOBOLD%" --model "%MODEL%" --mmproj "%MMPROJ%" --usevulkan --gpulayers -1 --contextsize %CONTEXT% --visionmaxres 1792 --jinja --host 127.0.0.1 --port %PORT% --skiplauncher --mcpfile "%DATA%\mcp.json" --agent --agentload "%DATA%\agent-session.json"
if errorlevel 1 pause
