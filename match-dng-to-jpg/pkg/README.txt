Match DNG to JPG
================
Makes Google Pixel DNGs look like the phone's JPGs, using darktable's MCP server
driven by the KoboldCpp agent.

INSTALL
1. Unzip so that Start.cmd is at:
   C:\Users\User\Documents\PortableApps\AI Projects\KoboldCPP\darktable MCP\Match DNG to JPG\Start.cmd
2. The paths to KoboldCpp, the models, darktable and the data folder are already
   filled in at the top of Start.cmd. darktable must be 5.8 or later.

USE
1. Double-click Start.cmd and wait for the model to load. An agent window opens.
2. Type, for example:   Match D:\Photos\2026-12
   Add "including subfolders" or "redo the ones already matched" if you want that.
3. If photos have manual or unknown darktable edits, a Yes/No window asks before
   they are replaced. Only you can answer it, and no answer counts as No.
4. Close both windows when done.

Try it on a copy of a few photos first. Don't have the same photos open in
darktable while it runs.

WHAT IT WRITES
- Beside each DNG: PXL_....dng.xmp, darktable's normal sidecar. Nothing else in
  the photo folder changes. Data from other programs in an existing sidecar is kept.
- D:\AI Projects Data\KoboldCPP\darktable MCP\Match DNG to JPG\
    mcp.json, agent-session.json   settings, rewritten by every start
    edited-by-this-tool.json       fingerprints of edits it made. Keep this file:
                                   without it, its own edits count as manual ones
    xmp-backups\                   every sidecar as it was before being replaced
    log.txt, darktable.log         logs
    temp\                          darktable's temporary files, deleted at the end
darktable's library exists in memory only.

FINDING THE TWO EDITS IN DARKTABLE
- The matched edit is named, for example, "Qwen3.8-27B-Q4_K_M Edits 2026-12-29
  18:48". The name is in the duplicate manager, on the left of the darkroom.
- darktable's default edit is the first part of the history panel: click the last
  step before Match's changes to see it, and the top step to return to the match.
  log.txt says how many steps are defaults. If you change something while the
  default step is selected, darktable drops the matched steps.

WHICH XMP FILES IT MAY CHANGE WITHOUT ASKING
- no sidecar, or a sidecar without darktable edits
- only darktable's automatic defaults
- edits this tool made and nobody changed since
Everything else needs your Yes.

MODULES IT CAN USE
exposure, color calibration, AgX, tone equalizer, color balance rgb, crop, rotate
and perspective, demosaic (capture sharpening), contrast & texture, contrast
equalizer (fine sharpening), lens correction, denoise (profiled). White balance stays at "as shot". darktable's own
technical modules stay at their defaults.

IF SOMETHING GOES WRONG
- Out of video memory: lower CONTEXT in Start.cmd to 32768 (the agent's minimum),
  or close other programs that use the graphics card.
- Vision problems: in Start.cmd, change MMPROJ to mmproj-Qwen3.8-27B-BF16.gguf.
- Photos fail: look at the end of log.txt.
