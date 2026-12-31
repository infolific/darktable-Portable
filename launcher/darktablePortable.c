/*
 * darktablePortable.exe - starts darktable so that everything it keeps
 * between sessions lives in the portable folder.
 *
 * Layout (relative to this executable):
 *
 *   darktablePortable.exe
 *   darktablePortable.ini        settings; made from App\darktablePortable.default.ini on first run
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
 * RawExtensions in darktablePortable.ini. An .xmp sidecar opens the RAW file it
 * belongs to in the same way.
 *
 * The same source also builds two more programs for "Open with":
 *   darktablePortable-ThisFile.exe     (OPEN_THIS_FILE defined) opens exactly
 *                                      what it is given
 *   darktablePortable-MatchingJPG.exe  (OPEN_MATCHING_JPG defined) looks for
 *                                      the JPG with the same name instead of
 *                                      the RAW, also in the folders directly
 *                                      inside the photo's folder
 * Everything else, including the settings and the one-darktable-at-a-time
 * hand-off, is shared.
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
#define INI_SECTION L"darktablePortable"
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
  _snwprintf(name, 127, L"Local\\darktablePortable-%08lx", (unsigned long)hash);
  name[127] = 0;
  HANDLE m = CreateMutexW(NULL, TRUE, name);
  *already_running = (GetLastError() == ERROR_ALREADY_EXISTS);
  return m;
}

#ifdef OPEN_MATCHING_JPG
#define WANTED L"JPG"
#define WHERE L"in the same folder, in the folders inside it and in the folder above it"
#else
#define WANTED L"RAW"
#define WHERE L"in the same folder and in the folder above it"
#endif

#define JPG_EXTS L".JPG .JPEG"
#define PREVIEW_EXTS L".JPG .JPEG .PNG .TIF .TIFF"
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

/* position of ext in the extension list (case-insensitive), or -1 */
typedef struct { const wchar_t *ext; int index, found; } ext_rank_t;

static BOOL rank_step(const wchar_t *ext, void *ctx)
{
  ext_rank_t *r = (ext_rank_t *)ctx;
  if(!_wcsicmp(ext, r->ext)) { r->found = r->index; return TRUE; }
  r->index++;
  return FALSE;
}

static int ext_rank(const wchar_t *exts, const wchar_t *ext)
{
  ext_rank_t r = { ext, 0, -1 };
  if(*ext) for_each_ext(exts, rank_step, &r);
  return r.found;
}

/* Looks in dir for <stem>.<one of exts>, comparing names without regard to
 * case. Reading the folder instead of testing for IMG.DNG, IMG.CR2 ... by name
 * matters on case-sensitive file systems such as Cryptomator vaults, where
 * IMG.DNG doesn't find IMG.dng. The earliest extension in the list wins.
 * With prefix set, stem is a base name and any <stem>.<anything>.<one
 * of exts> matches too, for phones that name the two halves of one shot
 * PXL_1.RAW-01.COVER.jpg and PXL_1.RAW-02.ORIGINAL.dng; among equal
 * extensions the first name in alphabetical order wins. */
static BOOL find_match_in_dir(const wchar_t *dir, const wchar_t *stem, BOOL prefix, const wchar_t *exts,
                              wchar_t *out)
{
  wchar_t pattern[MAX_PATH];
  if(!PathCombineW(pattern, dir, L"*")) return FALSE;
  WIN32_FIND_DATAW fd;
  HANDLE h = FindFirstFileExW(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL,
                              FIND_FIRST_EX_LARGE_FETCH);
  if(h == INVALID_HANDLE_VALUE) return FALSE;
  const size_t stem_len = wcslen(stem);
  int best = -1;
  wchar_t best_name[MAX_PATH] = { 0 };
  do
  {
    if(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) continue;
    const wchar_t *name = fd.cFileName;
    const wchar_t *ext = PathFindExtensionW(name);
    if(_wcsnicmp(name, stem, stem_len)) continue;
    const size_t name_stem_len = (size_t)(ext - name);
    if(name_stem_len != stem_len && !(prefix && name_stem_len > stem_len && name[stem_len] == L'.')) continue;
    const int rank = ext_rank(exts, ext);
    if(rank >= 0 && (best < 0 || rank < best || (rank == best && _wcsicmp(name, best_name) < 0)))
    {
      best = rank;
      wcscpy(best_name, name);
    }
  } while(FindNextFileW(h, &fd));
  FindClose(h);
  return best >= 0 && PathCombineW(out, dir, best_name) != NULL;
}

/* is there a file called exactly name (any case) in dir? */
static BOOL find_name_in_dir(const wchar_t *dir, const wchar_t *name, wchar_t *out)
{
  wchar_t pattern[MAX_PATH];
  if(!PathCombineW(pattern, dir, L"*")) return FALSE;
  WIN32_FIND_DATAW fd;
  HANDLE h = FindFirstFileExW(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL,
                              FIND_FIRST_EX_LARGE_FETCH);
  if(h == INVALID_HANDLE_VALUE) return FALSE;
  BOOL found = FALSE;
  do
  {
    if(!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && !_wcsicmp(fd.cFileName, name))
    {
      found = PathCombineW(out, dir, fd.cFileName) != NULL;
      break;
    }
  } while(FindNextFileW(h, &fd));
  FindClose(h);
  return found;
}

/* The names to look for, taken from the selected file. */
typedef struct
{
  const wchar_t *stem; /* its name without the extension */
  const wchar_t *base; /* the part before the first dot, or NULL when not used */
  const wchar_t *full; /* its whole name, for "IMG_1.DNG.jpg" made from "IMG_1.DNG", or NULL */
} names_t;

static BOOL search_dir(const wchar_t *dir, const names_t *names, const wchar_t *exts, wchar_t *out)
{
  if(find_match_in_dir(dir, names->stem, FALSE, exts, out)) return TRUE;
  if(names->full && find_match_in_dir(dir, names->full, FALSE, exts, out)) return TRUE;
  return names->base && find_match_in_dir(dir, names->base, TRUE, exts, out);
}

#ifdef OPEN_MATCHING_JPG
/* searches the folders directly inside dir; when several hold a match, the
 * first folder in alphabetical order wins */
static BOOL search_subfolders(const wchar_t *dir, const names_t *names, const wchar_t *exts, wchar_t *out)
{
  wchar_t pattern[MAX_PATH];
  if(!PathCombineW(pattern, dir, L"*")) return FALSE;
  WIN32_FIND_DATAW fd;
  HANDLE h = FindFirstFileExW(pattern, FindExInfoBasic, &fd, FindExSearchNameMatch, NULL,
                              FIND_FIRST_EX_LARGE_FETCH);
  if(h == INVALID_HANDLE_VALUE) return FALSE;
  wchar_t best_name[MAX_PATH] = { 0 };
  do
  {
    if(!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
       || (fd.dwFileAttributes & (FILE_ATTRIBUTE_HIDDEN | FILE_ATTRIBUTE_SYSTEM))) continue;
    if(!wcscmp(fd.cFileName, L".") || !wcscmp(fd.cFileName, L"..")) continue;
    if(best_name[0] && _wcsicmp(fd.cFileName, best_name) >= 0) continue;
    wchar_t sub[MAX_PATH], found[MAX_PATH];
    if(!PathCombineW(sub, dir, fd.cFileName) || !search_dir(sub, names, exts, found)) continue;
    wcscpy(best_name, fd.cFileName);
    wcscpy(out, found);
  } while(FindNextFileW(h, &fd));
  FindClose(h);
  return best_name[0] != 0;
}
#endif

#ifndef OPEN_MATCHING_JPG
/* Takes the version number out of a sidecar's photo name: "IMG_1_01.DNG" (from
 * IMG_1_01.DNG.xmp, darktable's second version of the edit) becomes
 * "IMG_1.DNG". Returns FALSE when there is none. */
static BOOL drop_version(wchar_t *name)
{
  wchar_t *ext = PathFindExtensionW(name);
  if(ext - name < 4 || ext[-3] != L'_' || !wcschr(L"0123456789", ext[-2]) || !wcschr(L"0123456789", ext[-1]))
    return FALSE;
  memmove(ext - 3, ext, (wcslen(ext) + 1) * sizeof(wchar_t));
  return TRUE;
}

/* The RAW file a sidecar names, in dir. The name as it stands comes first: the
 * photo itself may be called IMG_01.DNG. */
static BOOL find_sidecar_raw(const wchar_t *dir, const wchar_t *name, wchar_t *out)
{
  if(find_name_in_dir(dir, name, out)) return TRUE;
  wchar_t original[MAX_PATH];
  wcscpy(original, name);
  return drop_version(original) && find_name_in_dir(dir, original, out);
}
#endif

typedef enum
{
  MATCH_NOT_NEEDED, /* not an existing file, or already of the wanted type: pass it on */
  MATCH_FOUND,      /* out holds the file to open instead */
  MATCH_MISSING     /* a file of another type with no match near it */
} match_result_t;

/* If input is an existing file without one of the extensions in exts, look for
 * a file with the same name that has one: in its folder, then (matching JPG
 * only) in the folders directly inside that, then in the parent folder
 * (out: MAX_PATH). */
static match_result_t find_match(const wchar_t *input, const wchar_t *exts, wchar_t *out)
{
  wchar_t full[MAX_PATH];
  DWORD n = GetFullPathNameW(input, MAX_PATH, full, NULL);
  if(n == 0 || n >= MAX_PATH || !is_file(full)) return MATCH_NOT_NEEDED;
  /* some programs pass 8.3 short names (IMG_12~1.PNG); the match has the long name */
  wchar_t longname[MAX_PATH];
  n = GetLongPathNameW(full, longname, MAX_PATH);
  if(n > 0 && n < MAX_PATH) wcscpy(full, longname);

  const wchar_t *ext = PathFindExtensionW(full);
  if(*ext && for_each_ext(exts, ext_matches, (void *)ext)) return MATCH_NOT_NEEDED;

  wchar_t stem[MAX_PATH], dir[MAX_PATH];
  wcscpy(stem, PathFindFileNameW(full));
  PathRemoveExtensionW(stem);
  wcscpy(dir, full);
  PathRemoveFileSpecW(dir);

#ifndef OPEN_MATCHING_JPG
  if(!_wcsicmp(ext, L".xmp"))
  {
    const wchar_t *photo_ext = PathFindExtensionW(stem);
    /* "IMG_1.DNG.xmp" names its RAW file, so only that one will do: the looser
     * rules below could open another shot */
    if(ext_rank(exts, photo_ext) >= 0)
    {
      if(find_sidecar_raw(dir, stem, out)) return MATCH_FOUND;
      return !PathIsRootW(dir) && PathRemoveFileSpecW(dir) && find_sidecar_raw(dir, stem, out) ? MATCH_FOUND
                                                                                                : MATCH_MISSING;
    }
    /* "IMG_1.jpg.xmp": go on as if IMG_1.jpg had been selected */
    if(ext_rank(PREVIEW_EXTS, photo_ext) >= 0) PathRemoveExtensionW(stem);
  }
#endif

  /* "IMG_1.DNG.png": a preview named after the whole RAW file name */
  if(ext_rank(exts, PathFindExtensionW(stem)) >= 0 && find_name_in_dir(dir, stem, out))
    return MATCH_FOUND;

  /* base name: the part before the first dot ("PXL_1" for PXL_1.RAW-01.COVER.jpg),
   * tried only when the exact name finds nothing. Not when it is all digits,
   * as in "2024.05.01 Shoot 008.png", which would find another shot's file. */
  wchar_t base[MAX_PATH];
  wcscpy(base, stem);
  wchar_t *dot = wcschr(base, L'.');
  BOOL has_base = dot && dot > base;
  if(has_base)
  {
    *dot = 0;
    has_base = wcsspn(base, L"0123456789") < wcslen(base);
  }

  names_t names = { stem, has_base ? base : NULL, NULL };
#ifdef OPEN_MATCHING_JPG
  names.full = PathFindFileNameW(full);
#endif

  /* same folder first */
  if(search_dir(dir, &names, exts, out)) return MATCH_FOUND;
#ifdef OPEN_MATCHING_JPG
  /* JPGs are often exported to a folder inside the one with the RAW files */
  if(search_subfolders(dir, &names, exts, out)) return MATCH_FOUND;
#endif

  /* then the parent folder, unless the photo sits at the root of a drive */
  if(PathIsRootW(dir)) return MATCH_MISSING;
  wchar_t parent[MAX_PATH];
  wcscpy(parent, dir);
  if(!PathRemoveFileSpecW(parent)) return MATCH_MISSING;
  return search_dir(parent, &names, exts, out) ? MATCH_FOUND : MATCH_MISSING;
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

/* growable wide string */
typedef struct { wchar_t *s; size_t len, cap; } wbuf_t;

static void wb_add(wbuf_t *b, const wchar_t *t)
{
  size_t tl = wcslen(t);
  if(b->len + tl + 1 > b->cap)
  {
    size_t cap = (b->cap ? b->cap * 2 : 1024);
    while(cap < b->len + tl + 1) cap *= 2;
    wchar_t *ns = b->s ? HeapReAlloc(GetProcessHeap(), 0, b->s, cap * sizeof(wchar_t))
                       : HeapAlloc(GetProcessHeap(), 0, cap * sizeof(wchar_t));
    if(!ns) return;
    b->s = ns;
    b->cap = cap;
  }
  memcpy(b->s + b->len, t, (tl + 1) * sizeof(wchar_t));
  b->len += tl;
}

/* appends arg quoted for CommandLineToArgvW / the MS C runtime */
static void wb_add_quoted(wbuf_t *b, const wchar_t *arg)
{
  wb_add(b, L" \"");
  wchar_t one[2] = { 0, 0 };
  size_t backslashes = 0;
  for(const wchar_t *c = arg; *c; c++)
  {
    if(*c == L'\\') { backslashes++; continue; }
    for(; backslashes; backslashes--) wb_add(b, L"\\");
    if(*c == L'"') wb_add(b, L"\\\"");
    else { one[0] = *c; wb_add(b, one); }
  }
  for(; backslashes; backslashes--) wb_add(b, L"\\\\"); /* doubled before the closing quote */
  wb_add(b, L"\"");
}

/* Hands files to the darktable that is already running from this folder:
 * appends their paths to Data\tmp\open-requests.txt, which the
 * darktable_portable.lua script inside darktable picks up. */
static BOOL send_to_running(const wchar_t *tmpdir, wchar_t **files, int count)
{
  wchar_t inbox[MAX_PATH];
  _snwprintf(inbox, MAX_PATH - 1, L"%s\\open-requests.txt", tmpdir);
  inbox[MAX_PATH - 1] = 0;
  for(int attempt = 0; attempt < 50; attempt++) /* the script may be renaming it right now */
  {
    HANDLE h = CreateFileW(inbox, FILE_APPEND_DATA, 0, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if(h == INVALID_HANDLE_VALUE) { Sleep(100); continue; }
    for(int i = 0; i < count; i++)
    {
      int bytes = WideCharToMultiByte(CP_UTF8, 0, files[i], -1, NULL, 0, NULL, NULL);
      char *buf = HeapAlloc(GetProcessHeap(), 0, bytes + 2);
      if(!buf) continue;
      WideCharToMultiByte(CP_UTF8, 0, files[i], -1, buf, bytes, NULL, NULL);
      buf[bytes - 1] = '\r';
      buf[bytes] = '\n';
      DWORD written;
      WriteFile(h, buf, (DWORD)bytes + 1, &written, NULL);
      HeapFree(GetProcessHeap(), 0, buf);
    }
    CloseHandle(h);
    return TRUE;
  }
  return FALSE;
}

typedef struct { const wchar_t *exe; HWND found; } find_window_t;

static BOOL CALLBACK find_darktable_window(HWND hwnd, LPARAM lp)
{
  find_window_t *f = (find_window_t *)lp;
  if(!IsWindowVisible(hwnd) || GetWindow(hwnd, GW_OWNER)) return TRUE;
  DWORD pid = 0;
  GetWindowThreadProcessId(hwnd, &pid);
  HANDLE p = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
  if(!p) return TRUE;
  wchar_t path[MAX_PATH];
  DWORD len = MAX_PATH;
  BOOL same = QueryFullProcessImageNameW(p, 0, path, &len) && !_wcsicmp(path, f->exe);
  CloseHandle(p);
  if(same && GetWindowTextLengthW(hwnd) > 0)
  {
    f->found = hwnd;
    return FALSE;
  }
  return TRUE;
}

static void bring_darktable_to_front(const wchar_t *exe)
{
  find_window_t f = { exe, NULL };
  EnumWindows(find_darktable_window, (LPARAM)&f);
  if(!f.found) return;
  if(IsIconic(f.found)) ShowWindow(f.found, SW_RESTORE);
  SetForegroundWindow(f.found);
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

  wchar_t ini[MAX_PATH], exe[MAX_PATH];
  wchar_t configdir[MAX_PATH], cachedir[MAX_PATH], tmpdir[MAX_PATH], homedir[MAX_PATH];
  wchar_t xdg_config[MAX_PATH], xdg_cache[MAX_PATH], xdg_data[MAX_PATH];
  root_path(ini, L"darktablePortable.ini");
  /* settings from builds before the name was lowercased, on a case-sensitive drive */
  if(!is_file(ini))
  {
    wchar_t old_ini[MAX_PATH];
    root_path(old_ini, L"DarktablePortable.ini");
    if(is_file(old_ini)) wcscpy(ini, old_ini);
  }
  /* First run: the zip ships only App\darktablePortable.default.ini, so that
   * unpacking a new version over this folder can never overwrite the user's
   * own darktablePortable.ini. Make that from the default when it's missing. */
  if(!is_file(ini))
  {
    wchar_t default_ini[MAX_PATH];
    root_path(default_ini, L"App\\darktablePortable.default.ini");
    if(is_file(default_ini)) CopyFileW(default_ini, ini, TRUE);
  }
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
  wchar_t exts[1024];
#ifdef OPEN_MATCHING_JPG
  wcscpy(exts, JPG_EXTS);
#else
  GetPrivateProfileStringW(INI_SECTION, L"RawExtensions", DEFAULT_RAW_EXTS, exts, 1024, ini);
#endif
#if defined(OPEN_THIS_FILE)
  const BOOL look_up = FALSE;
#elif defined(OPEN_MATCHING_JPG)
  const BOOL look_up = TRUE;
#else
  wchar_t find_raw_setting[16];
  GetPrivateProfileStringW(INI_SECTION, L"OpenRaw", L"yes", find_raw_setting, 16, ini);
  const BOOL look_up = _wcsicmp(find_raw_setting, L"no") && _wcsicmp(find_raw_setting, L"0")
                        && _wcsicmp(find_raw_setting, L"false");
#endif
  const BOOL keep_library = !_wcsicmp(library, L"portable");

  /* The arguments. When they are all files or folders (what a photo manager
   * sends), each JPG/PNG/... is swapped for the RAW file with the same name
   * (or each RAW/PNG/... for the JPG). One without a match is left out rather
   * than opened: editing it would only leave a stray .xmp next to what is most
   * likely the wrong file. Arguments with darktable options are passed on
   * untouched. */
  int argc = 0;
  LPWSTR *argv = CommandLineToArgvW(GetCommandLineW(), &argc);
  if(!argv) argc = 0;
  BOOL all_paths = argc > 1;
  for(int i = 1; i < argc; i++)
    if(argv[i][0] == L'-' || GetFileAttributesW(argv[i]) == INVALID_FILE_ATTRIBUTES) all_paths = FALSE;

  int nfiles = 0;
  wchar_t **files = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(wchar_t *) * (argc + 1));
  wbuf_t missing = { 0 };
  int nmissing = 0;
  if(all_paths && files)
  {
    for(int i = 1; i < argc; i++)
    {
      wchar_t *path = HeapAlloc(GetProcessHeap(), 0, MAX_PATH * sizeof(wchar_t));
      if(!path) continue;
      match_result_t r = look_up ? find_match(argv[i], exts, path) : MATCH_NOT_NEEDED;
      if(r == MATCH_MISSING)
      {
        wb_add(&missing, L"\n");
        wb_add(&missing, argv[i]);
        nmissing++;
        HeapFree(GetProcessHeap(), 0, path);
        continue;
      }
      if(r == MATCH_NOT_NEEDED)
      {
        DWORD fl = GetFullPathNameW(argv[i], MAX_PATH, path, NULL);
        if(fl == 0 || fl >= MAX_PATH) wcsncpy(path, argv[i], MAX_PATH - 1), path[MAX_PATH - 1] = 0;
      }
      files[nfiles++] = path;
    }
  }

  if(nmissing)
  {
    wbuf_t msg = { 0 };
    wb_add(&msg, nmissing == 1 ? L"No " WANTED L" file was found for:"
                                : L"No " WANTED L" files were found for:");
    wb_add(&msg, missing.s);
    wb_add(&msg, L"\n\ndarktable Portable looked for a file with the same name and one of these "
                 L"extensions, " WHERE L":\n");
    wb_add(&msg, exts);
    wb_add(&msg, nfiles ? L"\n\nThe other files will be opened." : L"\n\nNothing was opened.");
    if(nfiles == 0)
    {
      wbuf_t dr = { 0 };
      wb_add(&dr, L"NO_" WANTED);
      wb_add(&dr, missing.s);
      if(dry_run(dr.s)) return 2;
    }
    if(GetEnvironmentVariableW(L"DARKTABLE_PORTABLE_DRYRUN", NULL, 0) == 0)
      MessageBoxW(NULL, msg.s, APP_NAME, MB_ICONWARNING | MB_OK);
    if(nfiles == 0) return 2;
  }

  BOOL already_running = FALSE;
  HANDLE mutex = instance_mutex(&already_running);
  if(GetEnvironmentVariableW(L"DARKTABLE_PORTABLE_TEST_RUNNING", NULL, 0) > 0) already_running = TRUE;

  if(already_running)
  {
    /* darktable can run only once per settings folder: hand the photos to it */
    if(argc > 1 && !all_paths)
    {
      MessageBoxW(NULL,
                  L"darktable Portable is already running from this folder.\n\n"
                  L"Options can't be passed to a running darktable. Close it, then try again.",
                  APP_NAME, MB_ICONINFORMATION | MB_OK);
      if(mutex) CloseHandle(mutex);
      return 1;
    }
    wbuf_t dr = { 0 };
    wb_add(&dr, L"HANDOFF");
    for(int i = 0; i < nfiles; i++) { wb_add(&dr, L"\n"); wb_add(&dr, files[i]); }
    if(dry_run(dr.s)) { if(mutex) CloseHandle(mutex); return 0; }

    if(nfiles && !send_to_running(tmpdir, files, nfiles))
      fail(L"Could not pass the photo to the running darktable.%s", NULL);
    bring_darktable_to_front(exe);
    if(mutex) CloseHandle(mutex);
    return 0;
  }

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
  /* where darktable_portable.lua looks for photos sent by later launches; Lua
   * opens files with the ANSI code page, so prefer the 8.3 name of the folder */
  wchar_t inbox_dir[MAX_PATH], inbox[MAX_PATH];
  DWORD sl = GetShortPathNameW(tmpdir, inbox_dir, MAX_PATH);
  if(sl == 0 || sl >= MAX_PATH) wcscpy(inbox_dir, tmpdir);
  _snwprintf(inbox, MAX_PATH - 1, L"%s\\open-requests.txt", inbox_dir);
  inbox[MAX_PATH - 1] = 0;
  SetEnvironmentVariableW(L"DARKTABLE_PORTABLE_INBOX", inbox);

  wbuf_t cmd = { 0 };
  wb_add(&cmd, L"\"");
  wb_add(&cmd, exe);
  wb_add(&cmd, L"\" --configdir");
  wb_add_quoted(&cmd, configdir);
  wb_add(&cmd, L" --cachedir");
  wb_add_quoted(&cmd, cachedir);
  wb_add(&cmd, L" --tmpdir");
  wb_add_quoted(&cmd, tmpdir);
  if(!keep_library)
    /* editor-only: edits live only in the .xmp sidecars, so sidecar writing
       can't be allowed to be switched off */
    wb_add(&cmd, L" --library :memory: --conf \"write_sidecar_files=on import\"");
  wb_add(&cmd, L" --luacmd \"require('darktable_portable')\"");
  if(extra[0]) { wb_add(&cmd, L" "); wb_add(&cmd, extra); }
  if(all_paths)
    for(int i = 0; i < nfiles; i++) wb_add_quoted(&cmd, files[i]);
  else if(argc > 1)
  {
    wb_add(&cmd, L" ");
    wb_add(&cmd, passthrough_args());
  }
  if(argv) LocalFree(argv);
  if(!cmd.s) return 1;

  if(dry_run(cmd.s))
  {
    if(mutex) CloseHandle(mutex);
    return 0;
  }

  wchar_t workdir[MAX_PATH];
  root_path(workdir, L"App\\darktable\\bin");

  STARTUPINFOW si = { 0 };
  si.cb = sizeof(si);
  PROCESS_INFORMATION pi = { 0 };
  if(!CreateProcessW(exe, cmd.s, NULL, NULL, FALSE, 0, NULL, workdir, &si, &pi))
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

  if(mutex)
  {
    ReleaseMutex(mutex);
    CloseHandle(mutex);
  }
  return (int)code;
}
