Match DNG to JPG
================
Makes Google Pixel DNGs look like the phone's JPGs, using darktable's MCP server
driven by the KoboldCpp agent. Needs darktable 5.8 or later and KoboldCpp.

INSTALL
Unzip the whole mcp-processes folder anywhere. It has its own Python.

USE
1. Run match-dng-to-jpg.cmd with your paths. No path is built in or remembered:

   match-dng-to-jpg.cmd ^
     --photo-folder-path "D:\Photos\2026-12" ^
     --working-folder-path "D:\Data\Match DNG to JPG" ^
     --darktable-mcp-file-path "D:\darktablePortable\App\darktable\bin\darktable-mcp.exe" ^
     --koboldcpp-file-path "D:\KoboldCpp\koboldcpp.exe" ^
     --model-file-path "D:\Models\Qwen3.8-27B-Q4_K_M.gguf" ^
     --vision-model-file-path "D:\Models\mmproj-Qwen3.8-27B-Q8_0.gguf"

   Don't end a quoted path with a backslash. To reuse the command, save it as a
   .cmd file of your own (starting with "call" and the full path of
   match-dng-to-jpg.cmd).
   From a script launcher, run match_dng_to_jpg.py instead, with any Python 3.8
   or later. It has the same options, and KoboldCpp opens in a window of its own.
2. Wait for the model to load. In the agent window, type: Start
3. If photos have manual or unknown darktable edits, a Yes/No window asks before
   they are replaced. Only you can answer it, and no answer counts as No.
4. Close the windows when done. For another folder, run it again.

Try it on a copy of a few photos first. Don't have the same photos open in
darktable while it runs.

OPTIONS (--help lists them too)
  --photo-folder-path          needed: the folder with the DNGs and JPGs
  --darktable-mcp-file-path    needed: darktable-mcp.exe
  --koboldcpp-file-path        needed: koboldcpp.exe
  --model-file-path            needed: the language model (.gguf)
  --vision-model-file-path     needed: its vision part (mmproj-....gguf)
  --working-folder-path        needed: the folder for everything it writes
                               except the edits, created if it isn't there
  --include-subfolders         TRUE: also the photo folder's subfolders
  --redo-matched               TRUE: also redo photos matched before
  --context-size               KoboldCpp's context size (40960)
  --port                       KoboldCpp's port (5001)
  --start-koboldcpp            FALSE: only check the paths and write the
                               settings files

WHAT IT WRITES
- Beside each DNG: PXL_....dng.xmp, darktable's normal sidecar. Nothing else in
  the photo folder changes. Data from other programs in an existing sidecar is kept.
- In the working folder:
    mcp.json, agent-session.json   settings, rewritten by every start
    edited-by-this-tool.json       fingerprints of edits it made. Keep this file and
                                   use the same working folder every time: without
                                   it, its own edits count as manual ones
    xmp-backups\                   every sidecar as it was before being replaced
    log.txt, darktable.log         logs
    tmp\                           darktable's temporary files, deleted at the end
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
equalizer (fine sharpening), lens correction, denoise (profiled). White balance
stays at "as shot". darktable's own technical modules stay at their defaults.

IF SOMETHING GOES WRONG
- Out of video memory: add --context-size 32768 (the agent's minimum), or close
  other programs that use the graphics card.
- Vision problems: use the BF16 mmproj file for --vision-model-file-path.
- Photos fail: look at the end of log.txt in the working folder.
