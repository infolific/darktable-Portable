@echo off
rem darktable-mcp.cmd - starts darktable's MCP server (darktable 5.8 or later)
rem so that an AI app (Claude Desktop, Claude Code, KoboldCpp) can use it, and
rem keeps everything it writes inside this portable folder.
rem
rem The server talks over stdin and stdout, so this script must never print
rem anything to stdout itself.
rem
rem Options (any order):
rem   --read-only   refuse every tool that would change photos or the catalog
rem   --memory      throwaway catalog, and never write .xmp sidecar files
rem   anything else is passed on to darktable, for example
rem                 --library "D:\darktablePortable\Data\config\library.db"
rem
rem Folders:
rem   Data\mcp\config   the server's own settings and catalog (library.db)
rem   Data\mcp\cache    the server's own cache
rem   Data\mcp\tmp      the server's temporary files
rem   Data\home, Data\xdg  shared with darktablePortable.exe
setlocal EnableExtensions DisableDelayedExpansion

set "ROOT=%~dp0"
set "ROOT=%ROOT:~0,-1%"
set "EXE=%ROOT%\App\darktable\bin\darktable-mcp.exe"
set "MCP=%ROOT%\Data\mcp"

if not exist "%EXE%" (
  1>&2 echo darktable-mcp.cmd: "%EXE%" not found. darktable-mcp needs darktable 5.8 or later.
  exit /b 1
)

for %%d in ("%MCP%\config" "%MCP%\cache" "%MCP%\tmp" "%ROOT%\Data\home" "%ROOT%\Data\xdg\config" "%ROOT%\Data\xdg\cache" "%ROOT%\Data\xdg\data") do (
  if not exist "%%~d" mkdir "%%~d" 1>&2
)

rem The same redirections darktablePortable.exe makes, so GLib and darktable
rem don't write to the normal per-user folders on this PC.
set "HOME=%ROOT%\Data\home"
set "XDG_CONFIG_HOME=%ROOT%\Data\xdg\config"
set "XDG_CACHE_HOME=%ROOT%\Data\xdg\cache"
set "XDG_DATA_HOME=%ROOT%\Data\xdg\data"
set "TMP=%MCP%\tmp"
set "TEMP=%MCP%\tmp"
set "GSETTINGS_BACKEND=memory"

set "READONLY="
set "MEMORY="
set "EXTRA="
:args
if "%~1"=="" goto run
if /i "%~1"=="--read-only" (
  set "READONLY=--read-only"
) else if /i "%~1"=="--memory" (
  set "MEMORY=--library :memory: --conf write_sidecar_files=never"
) else (
  call set "EXTRA=%%EXTRA%% %1"
)
shift
goto args

:run
"%EXE%" %READONLY% --core --configdir "%MCP%\config" --cachedir "%MCP%\cache" --tmpdir "%MCP%\tmp" %MEMORY% %EXTRA%
exit /b %ERRORLEVEL%
