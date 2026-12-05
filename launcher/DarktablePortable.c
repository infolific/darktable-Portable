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
 * photo manager) are passed on to darktable unchanged, with one exception:
 * when the only argument is a non-RAW image (say a JPG or PNG preview from a
 * photo manager), the launcher looks for a RAW file with the same name, first
 * in the same folder and then in the parent folder, and opens that instead.
 * If there is none, darktable is not started. The RAW extensions come from
 * RawExtensions in DarktablePortable.ini.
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
#include <shellapi.h>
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

#define DEFAULT_RAW_EXTS L".ARW .CR2 .CR3 .NEF .ORF .RAF .DNG .SRW .RW2"

static BOOL is_file(const wchar_t *path)
{
  DWORD a = GetFileAttributesW(path);
  return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

/* calls fn for each extension in a list like ".ARW .CR2,nef;.dng", always
 * passing it with a leading dot; stops early when fn returns TRUE */
static BOOL for_each_ext(const wchar_t *list, BOOL (*fn)(const wchar_t *ext, void *ctx), void *ctx)
{
  const wchar_t *p = list;
  while(*p)
  {
    while(*p == L' ' || *p == L',' || *p == L';' || *p == L'\t') p++;
    if(!*p) break;
    wchar_t ext[32];
    size_t n = 0;
    if(*p != L'.') ext[n++] = L'.';
    while(*p && *p != L' ' && *p != L',' && *p != L';' && *p != L'\t')
    {
      if(n < 31) ext[n++] = *p;
      p++;
    }
    ext[n] = 0;
    if(n > 1 && fn(ext, ctx)) return TRUE;
  }
  return FALSE;
}

static BOOL ext_matches(const wchar_t *ext, void *ctx)
{
  return !_wcsicmp(ext, (const wchar_t *)ctx);
}

typedef struct
{
  const wchar_t *dir;  /* folder to look in */
  const wchar_t *stem; /* file name without extension */
  wchar_t *out;        /* MAX_PATH */
} raw_search_t;

static BOOL try_candidate(const wchar_t *ext, void *ctx)
{
  raw_search_t *s = (raw_search_t *)ctx;
  wchar_t name[MAX_PATH], candidate[MAX_PATH];
  int n = _snwprintf(name, MAX_PATH - 1, L"%s%s", s->stem, ext);
  if(n < 0 || n >= MAX_PATH - 1) return FALSE;
  name[MAX_PATH - 1] = 0;
  if(!PathCombineW(candidate, s->dir, name)) return FALSE;
  if(!is_file(candidate)) return FALSE;
  /* NTFS is case-insensitive, so this finds IMG_1.arw for ".ARW" too */
  wcscpy(s->out, candidate);
  return TRUE;
}

typedef enum
{
  RAW_NOT_APPLICABLE, /* not an existing file, or already a RAW file: pass it on */
  RAW_FOUND,          /* out holds the RAW file to open instead */
  RAW_MISSING         /* a non-RAW file with no RAW next to it */
} raw_result_t;

/* If input is an existing non-RAW file, look for a RAW file with the same
 * name in its folder, then in the parent folder (out: MAX_PATH). */
static raw_result_t find_raw(const wchar_t *input, const wchar_t *raw_exts, wchar_t *out)
{
  wchar_t full[MAX_PATH];
  DWORD n = GetFullPathNameW(input, MAX_PATH, full, NULL);
  if(n == 0 || n >= MAX_PATH || !is_file(full)) return RAW_NOT_APPLICABLE;

  const wchar_t *ext = PathFindExtensionW(full);
  if(*ext && for_each_ext(raw_exts, ext_matches, (void *)ext)) return RAW_NOT_APPLICABLE;

  wchar_t stem[MAX_PATH], dir[MAX_PATH];
  wcscpy(stem, PathFindFileNameW(full));
  PathRemoveExtensionW(stem);
  wcscpy(dir, full);
  PathRemoveFileSpecW(dir);

  /* same folder first */
  raw_search_t here = { dir, stem, out };
  if(for_each_ext(raw_exts, try_candidate, &here)) return RAW_FOUND;

  /* then the parent folder, unless the photo sits at the root of a drive */
  if(PathIsRootW(dir)) return RAW_MISSING;
  wchar_t parent[MAX_PATH];
  wcscpy(parent, dir);
  if(!PathRemoveFileSpecW(parent)) return RAW_MISSING;
  raw_search_t up = { parent, stem, out };
  return for_each_ext(raw_exts, try_candidate, &up) ? RAW_FOUND : RAW_MISSING;
}

/* With DARKTABLE_PORTABLE_DRYRUN set to a file path, the launcher writes the
 * darktable command line it would run to that file (UTF-8) and exits. Used by
 * the tests. */
static BOOL dry_run(const wchar_t *cmd)
{
  wchar_t path[MAX_PATH];
  DWORD n = GetEnvironmentVariableW(L"DARKTABLE_PORTABLE_DRYRUN", path, MAX_PATH);
  if(n == 0 || n >= MAX_PATH) return FALSE;
  HANDLE h = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
  if(h == INVALID_HANDLE_VALUE) return TRUE;
  int bytes = WideCharToMultiByte(CP_UTF8, 0, cmd, -1, NULL, 0, NULL, NULL);
  char *buf = HeapAlloc(GetProcessHeap(), 0, bytes > 0 ? bytes : 1);
  if(buf && bytes > 0)
  {
    WideCharToMultiByte(CP_UTF8, 0, cmd, -1, buf, bytes, NULL, NULL);
    DWORD written;
    WriteFile(h, buf, (DWORD)(bytes - 1), &written, NULL);
  }
  if(buf) HeapFree(GetProcessHeap(), 0, buf);
  CloseHandle(h);
  return TRUE;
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
  wchar_t raw_exts[1024], find_raw_setting[16];
  GetPrivateProfileStringW(INI_SECTION, L"RawExtensions", DEFAULT_RAW_EXTS, raw_exts, 1024, ini);
  GetPrivateProfileStringW(INI_SECTION, L"OpenRaw", L"yes", find_raw_setting, 16, ini);
  const BOOL open_raw = _wcsicmp(find_raw_setting, L"no") && _wcsicmp(find_raw_setting, L"0")
                        && _wcsicmp(find_raw_setting, L"false");

  /* one non-RAW image given (a JPG or PNG from a photo manager)? open its RAW
   * instead, and refuse to open the JPG/PNG itself: editing it would only
   * leave a stray .xmp next to what is most likely the wrong file */
  const wchar_t *user_args = passthrough_args();
  wchar_t raw_arg[MAX_PATH + 2] = { 0 };
  if(open_raw)
  {
    int argc = 0;
    LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    wchar_t raw[MAX_PATH];
    raw_result_t r = (argv && argc == 2) ? find_raw(argv[1], raw_exts, raw) : RAW_NOT_APPLICABLE;
    if(r == RAW_FOUND)
    {
      _snwprintf(raw_arg, MAX_PATH + 1, L"\"%s\"", raw);
      raw_arg[MAX_PATH + 1] = 0;
      user_args = raw_arg;
    }
    else if(r == RAW_MISSING)
    {
      if(!dry_run(L"NO_RAW"))
      {
        wchar_t msg[MAX_PATH + 512];
        _snwprintf(msg, MAX_PATH + 511,
                   L"No RAW file was found for:\n%s\n\n"
                   L"darktable Portable looked for a file with the same name and one of these "
                   L"extensions, in the same folder and in the folder above it:\n%s\n\n"
                   L"darktable was not started.",
                   argv[1], raw_exts);
        msg[MAX_PATH + 511] = 0;
        MessageBoxW(NULL, msg, APP_NAME, MB_ICONWARNING | MB_OK);
      }
      LocalFree(argv);
      if(mutex) CloseHandle(mutex);
      return 2;
    }
    if(argv) LocalFree(argv);
  }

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
                       user_args);
  if(len < 0)
  {
    fail(L"The command line is too long.%s", NULL);
    return 1;
  }

  if(dry_run(cmd))
  {
    HeapFree(GetProcessHeap(), 0, cmd);
    if(mutex) CloseHandle(mutex);
    return 0;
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
