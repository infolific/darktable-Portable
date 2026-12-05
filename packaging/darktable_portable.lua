--[[
  darktable Portable: open photos sent by later launches of darktablePortable.exe

  darktable on Windows can't take new files once it is running, so when
  darktablePortable.exe is started again with a photo, it appends the photo's
  path to an "inbox" file (DARKTABLE_PORTABLE_INBOX, in Data\tmp) and this
  script, started by the launcher with --luacmd, opens it in the darkroom.

  Installed into App\darktable\share\darktable\lua\ by the build.
]]

local dt = require "darktable"

local inbox = os.getenv("DARKTABLE_PORTABLE_INBOX")
if not inbox or inbox == "" then return end
local work = inbox .. ".work"

local function read_paths(file)
  local paths = {}
  local f = io.open(file, "rb")
  if not f then return paths end
  for line in f:lines() do
    line = line:gsub("\r$", ""):gsub("^\239\187\191", "")
    if line ~= "" then paths[#paths + 1] = line end
  end
  f:close()
  return paths
end

local function open_in_darkroom(image)
  if dt.gui.current_view().id ~= "darkroom" then
    -- leaving the lighttable opens the image darktable acts on: the selection
    dt.gui.selection({ image })
    dt.gui.current_view(dt.gui.views.darkroom)
  end
  dt.gui.views.darkroom.display_image(image)
end

local function handle(paths)
  local images = {}
  for _, path in ipairs(paths) do
    local ok, image = pcall(dt.database.import, path)
    if ok and image then
      images[#images + 1] = image
    else
      dt.print("darktable Portable: could not open " .. path)
    end
  end
  if #images == 1 then
    open_in_darkroom(images[1])
  elseif #images > 1 then
    -- several photos: show them in the lighttable, like a first start would
    if dt.gui.current_view().id ~= "lighttable" then
      dt.gui.current_view(dt.gui.views.lighttable)
    end
    dt.gui.selection(images)
  end
end

local function poll()
  -- take the whole inbox at once; the launcher starts a new one if it writes meanwhile
  if not os.rename(inbox, work) then return end
  local paths = read_paths(work)
  os.remove(work)
  if #paths > 0 then
    local ok, err = pcall(handle, paths)
    if not ok then dt.print_error("darktable Portable: " .. tostring(err)) end
  end
end

dt.control.dispatch(function()
  os.remove(work) -- left over from a crash
  while not dt.control.ending do
    poll()
    dt.control.sleep(500)
  end
end)
