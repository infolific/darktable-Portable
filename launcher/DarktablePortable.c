/*
 * DarktablePortable.exe - starts darktable so that everything it keeps
 * between sessions lives in the portable folder.
 *
 * Layout (relative to this executable):
 *
 *   DarktablePortable.exe
 *   DarktablePortable.ini        optional settings, see DarktablePortable.ini
 *   App\darktable\bin\darktable.exe
 *   Data\config                  darktable --configdir (darktablerc, data.db, styles, lua, ...)
 *   Data\cache                   darktable --cachedir  (thumbnails, OpenCL kernels)
 *   Data\home                    HOME (darktable-log.txt ends up in Data\home\Documents\Darktable)
 *   Data\xdg\config|cache|data   XDG_* for GLib/GTK and darktable's AI/spektrafilm/G'MIC files
 *   Data\tmp                     TMP, TEMP and darktable --tmpdir, emptied before and after each run
 *
 * Any arguments given to the launcher (for example an image path from a
 * photo manager) are passed on to darktable unchanged.
 *
 * Windows 10 or later.
 */

#define WIN32_LEAN_AND_MEAN
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#include <windows.h>
#include <shlwapi.h>
#include <wchar.h>

#define APP_NAME L"darktable Portable"
#define INI_SECTION L"DarktablePortable"
#define BIG 32768

static wchar_t g_root[MAX_PATH];

static void fail(const wchar_t *fmt, const wchar_t *arg)
{
  wchar_t msg[2 * MAX_PATH + 256];
  _snwprintf(msg, sizeof(msg) / sizeof(msg[0]) - 1, fmt, arg ? arg : L"");
  msg[sizeof(msg) / sizeof(msg[0]) - 1] = 0;
  MessageBoxW(NULL, msg, APP_NAME, MB_ICONERROR | MB_OK);
}

/* out = g_root + "\" + rel ; no trailing backslash */
static void root_path(wchar_t *out, const wchar_t *rel)
{
  _snwprintf(out, MAX_PATH - 1, L"%s\\%s", g_root, rel);
  out[MAX_PATH - 1] = 0;
}

static BOOL make_dirs(const wchar_t *path)
{
  wchar_t tmp[MAX_PATH];
  wcsncpy(tmp, path, MAX_PATH - 1);
  tmp[MAX_PATH - 1] = 0;
  for(wchar_t *p = tmp + 3; *p; p++) /* skip "X:\" or the "\\" of a UNC path */
  {
    if(*p == L'\\')
    {
      *p = 0;
      CreateDirectoryW(tmp, NULL);
      *p = L'\\';
    }
  }
  if(CreateDirectoryW(tmp, NULL)) return TRUE;
  return GetLastError() == ERROR_ALREADY_EXISTS;
}

/* delete everything inside dir, keep dir itself */
static void empty_dir(const wchar_t *dir)
{
  wchar_t pattern[MAX_PATH];
  _snwprintf(pattern, MAX_PATH - 1, L"%s\\*", dir);
  pattern[MAX_PATH - 1] = 0;

  WIN32_FIND_DATAW fd;
  HANDLE h = FindFirstFileW(pattern, &fd);
  if(h == INVALID_HANDLE_VALUE) return;
  do
  {
    if(!wcscmp(fd.cFileName, L".") || !wcscmp(fd.cFileName, L"..")) continue;
    wchar_t child[MAX_PATH];
    _snwprintf(child, MAX_PATH - 1, L"%s\\%s", dir, fd.cFileName);
    child[MAX_PATH - 1] = 0;
    if(fd.dwFileAttributes & FILE_ATTRIBUTE_READONLY)
      SetFileAttributesW(child, fd.dwFileAttributes & ~FILE_ATTRIBUTE_READONLY);
    if((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
       && !(fd.dwFileAttributes & FILE_ATTRIBUTE_REPARSE_POINT))
    {
      empty_dir(child);
      RemoveDirectoryW(child);
    }
    else if(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
      RemoveDirectoryW(child); /* junction: remove the link, not its target */
    else
      DeleteFileW(child);
  } while(FindNextFileW(h, &fd));
  FindClose(h);
}

/* darktable refuses to start if a *.lock file holds a PID that happens to be
 * alive. Locks copied from another PC can do that, so clear them when no other
 * instance of this portable copy is running. */
static void remove_stale_locks(const wchar_t *configdir)
{
  wchar_t pattern[MAX_PATH];
  _snwprintf(pattern, MAX_PATH - 1, L"%s\\*.db.lock", configdir);
  pattern[MAX_PATH - 1] = 0;

  WIN32_FIND_DATAW fd;
  HANDLE h = FindFirstFileW(pattern, &fd);
  if(h == INVALID_HANDLE_VALUE) return;
  do
  {
    wchar_t f[MAX_PATH];
    _snwprintf(f, MAX_PATH - 1, L"%s\\%s", configdir, fd.cFileName);
    f[MAX_PATH - 1] = 0;
    DeleteFileW(f);
  } while(FindNextFileW(h, &fd));
  FindClose(h);
}

/* the launcher's own arguments, untouched, without the program name */
static const wchar_t *passthrough_args(void)
{
  const wchar_t *p = GetCommandLineW();
  if(*p == L'"')
  {
    p++;
    while(*p && *p != L'"') p++;
    if(*p) p++;
  }
  else
  {
    while(*p && *p != L' ' && *p != L'\t') p++;
  }
  while(*p == L' ' || *p == L'\t') p++;
  return p;
}

/* one mutex per portable folder, so two copies on different drives don't clash */
static HANDLE instance_mutex(BOOL *already_running)
{
  wchar_t name[128];
  wchar_t lower[MAX_PATH];
  wcsncpy(lower, g_root, MAX_PATH - 1);
  lower[MAX_PATH - 1] = 0;
  CharLowerW(lower);
  DWORD hash = 2166136261u; /* FNV-1a */
  for(const wchar_t *c = lower; *c; c++) hash = (hash ^ (DWORD)*c) * 16777619u;
  _snwprintf(name, 127, L"Local\\DarktablePortable-%08lx", (unsigned long)hash);
  name[127] = 0;
  HANDLE m = CreateMutexW(NULL, TRUE, name);
  *already_running = (GetLastError() == ERROR_ALREADY_EXISTS);
  return m;
}

int WINAPI wWinMain(HINSTANCE hInst, HINSTANCE hPrev, LPWSTR lpCmdLine, int nShow)
{
  (void)hInst; (void)hPrev; (void)lpCmdLine; (void)nShow;

  /* portable root = folder of this exe */
  DWORD n = GetModuleFileNameW(NULL, g_root, MAX_PATH);
  if(n == 0 || n >= MAX_PATH)
  {
    fail(L"The launcher's folder path is too long (over %s characters).", L"260");
    return 1;
  }
  PathRemoveFileSpecW(g_root);
  size_t rl = wcslen(g_root);
  if(rl > 0 && g_root[rl - 1] == L'\\') g_root[rl - 1] = 0; /* "E:\" when run from a drive root */

  BOOL already_running = FALSE;
  HANDLE mutex = instance_mutex(&already_running);
  if(already_running)
  {
    MessageBoxW(NULL,
                L"darktable Portable is already running from this folder.\n\n"
                L"darktable can only run once per settings folder. Close it, then try again.",
                APP_NAME, MB_ICONINFORMATION | MB_OK);
    if(mutex) CloseHandle(mutex);
    return 1;
  }

  wchar_t ini[MAX_PATH], exe[MAX_PATH];
  wchar_t configdir[MAX_PATH], cachedir[MAX_PATH], tmpdir[MAX_PATH], homedir[MAX_PATH];
  wchar_t xdg_config[MAX_PATH], xdg_cache[MAX_PATH], xdg_data[MAX_PATH];
  root_path(ini, L"DarktablePortable.ini");
  root_path(exe, L"App\\darktable\\bin\\darktable.exe");
  root_path(configdir, L"Data\\config");
  root_path(cachedir, L"Data\\cache");
  root_path(tmpdir, L"Data\\tmp");
  root_path(homedir, L"Data\\home");
  root_path(xdg_config, L"Data\\xdg\\config");
  root_path(xdg_cache, L"Data\\xdg\\cache");
  root_path(xdg_data, L"Data\\xdg\\data");

  if(GetFileAttributesW(exe) == INVALID_FILE_ATTRIBUTES)
  {
    fail(L"darktable was not found at:\n%s\n\nThe portable folder seems incomplete.", exe);
    return 1;
  }

  const wchar_t *dirs[] = { configdir, cachedir, tmpdir, homedir, xdg_config, xdg_cache, xdg_data };
  for(size_t i = 0; i < sizeof(dirs) / sizeof(dirs[0]); i++)
  {
    if(!make_dirs(dirs[i]))
    {
      fail(L"Could not create the folder:\n%s\n\nIs the drive read-only?", dirs[i]);
      return 1;
    }
  }

  /* settings */
  wchar_t library[64], extra[2048];
  GetPrivateProfileStringW(INI_SECTION, L"Library", L"memory", library, 64, ini);
  GetPrivateProfileStringW(INI_SECTION, L"ExtraArgs", L"", extra, 2048, ini);
  const BOOL keep_library = !_wcsicmp(library, L"portable");

  /* nothing else is running from this folder: start clean */
  empty_dir(tmpdir);
  remove_stale_locks(configdir);

  /* environment inherited by darktable and every library it loads */
  SetEnvironmentVariableW(L"HOME", homedir);
  SetEnvironmentVariableW(L"XDG_CONFIG_HOME", xdg_config);
  SetEnvironmentVariableW(L"XDG_CACHE_HOME", xdg_cache);
  SetEnvironmentVariableW(L"XDG_DATA_HOME", xdg_data);
  SetEnvironmentVariableW(L"TMP", tmpdir);
  SetEnvironmentVariableW(L"TEMP", tmpdir);
  SetEnvironmentVariableW(L"GSETTINGS_BACKEND", L"memory");

  wchar_t *cmd = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, BIG * sizeof(wchar_t));
  if(!cmd) return 1;
  int len = _snwprintf(cmd, BIG - 1,
                       L"\"%s\" --configdir \"%s\" --cachedir \"%s\" --tmpdir \"%s\"%s%s%s %s",
                       exe, configdir, cachedir, tmpdir,
                       keep_library ? L""
                                    /* editor-only: edits live only in the .xmp sidecars, so
                                       sidecar writing can't be allowed to be switched off */
                                    : L" --library :memory: --conf \"write_sidecar_files=on import\"",
                       extra[0] ? L" " : L"", extra,
                       passthrough_args());
  if(len < 0)
  {
    fail(L"The command line is too long.%s", NULL);
    return 1;
  }

  wchar_t workdir[MAX_PATH];
  root_path(workdir, L"App\\darktable\\bin");

  STARTUPINFOW si = { 0 };
  si.cb = sizeof(si);
  PROCESS_INFORMATION pi = { 0 };
  if(!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, workdir, &si, &pi))
  {
    fail(L"darktable could not be started:\n%s", exe);
    return 1;
  }
  CloseHandle(pi.hThread);
  WaitForSingleObject(pi.hProcess, INFINITE);
  DWORD code = 0;
  GetExitCodeProcess(pi.hProcess, &code);
  CloseHandle(pi.hProcess);

  empty_dir(tmpdir);

  HeapFree(GetProcessHeap(), 0, cmd);
  if(mutex)
  {
    ReleaseMutex(mutex);
    CloseHandle(mutex);
  }
  return (int)code;
}
