Match DNG to JPG
================
Makes Google Pixel DNGs look like the phone's JPGs, using darktable's MCP server.
Match measures and adjusts each photo itself, and masks the areas that need a
brightness of their own. An AI, run by KoboldCpp, can look at each result before it
is saved. Needs darktable 5.8 or later, and KoboldCpp to use the AI.

INSTALL
Unzip the whole mcp-processes folder anywhere. It has its own Python.

USE
1. Run match-dng-to-jpg.py with your paths, from a script launcher or a Command
   Prompt. No path is built in or remembered. This shows a preview: what would
   happen to each photo, and nothing is changed. In a Command Prompt opened in the
   mcp-processes folder:

   python\python.exe match-dng-to-jpg\match-dng-to-jpg.py ^
     --photo-folder-path "D:\Photos\2026-12" ^
     --working-folder-path "D:\Data\Match DNG to JPG" ^
     --darktable-mcp-file-path "D:\darktablePortable\App\darktable\bin\darktable-mcp.exe" ^
     --koboldcpp-file-path "D:\KoboldCpp\koboldcpp.exe" ^
     --model-file-path "D:\Models\Qwen3.8-27B-Q4_K_M.gguf" ^
     --vision-model-file-path "D:\Models\mmproj-Qwen3.8-27B-Q8_0.gguf"

   Only the first two are needed for a preview. Without the AI, the last three
   are never needed.

   Don't end a quoted path with a backslash. Any Python 3.8 or later can run the
   script: the matching itself uses the package's own Python. From a script
   launcher, KoboldCpp opens in a window of its own.
2. When the list is right, add --preview FALSE and run it again.
3. Wait for the model to load. In the agent window, type: Start
   With --use-ai FALSE there is no model and nothing to type.
4. If photos have manual or unknown darktable edits, a Yes/No window asks before
   they are replaced. Only you can answer it, and no answer counts as No. To say
   Yes in advance, add --replace-existing-edits TRUE.
5. Close the windows when done. For another folder, run it again.

Try it on a copy of a few photos first. Don't have the same photos open in
darktable while it runs.

OPTIONS (--help lists them too)
  --preview                    TRUE (the default): only list what would happen
                               FALSE: edit the photos
  --working-folder-path        needed: the folder for everything it writes
                               except the edits, created if it isn't there
  --photo-folder-path          needed: the folder with the DNGs and JPGs
  --darktable-mcp-file-path    needed to edit: darktable-mcp.exe
  --include-subfolders         TRUE: also the photo folder's subfolders
  --redo-matched               TRUE: also redo photos matched before
  --replace-existing-edits     for photos edited by hand, or by something unknown:
                               FALSE (the default): ask during the run
                               TRUE: replace those edits without asking. The old
                               XMP files are kept in xmp-backups
  --start-date, --end-date     only photos taken from and up to these days, both
                               included, as YYYY-MM-DD. For one day, give it twice
  --maximum-photos             edit at most this many photos
  --light, --color, --detail   looks to add to every match (see LOOKS)
  --use-ai                     TRUE (the default): the AI checks each match
                               FALSE: save each match as measured
  --use-gpu                    TRUE (the default): without the AI, darktable uses
                               the graphics card for large renders (see SPEED)
                               FALSE: the CPU does everything
  --start-koboldcpp            with the AI, FALSE: only check the paths and write the
                               settings files
  --koboldcpp-file-path        needed to use the AI: koboldcpp.exe
  --model-file-path            needed to use the AI: the language model (.gguf)
  --vision-model-file-path     needed to use the AI: its vision part
                               (mmproj-....gguf)
  --context-size               KoboldCpp's context size (40960)
  --port                       KoboldCpp's port (5001)

CHOOSING PHOTOS
- The dates are compared with the capture date in the DNG's EXIF data, by the
  camera's clock. File dates aren't used, and neither are file names, which Pixel
  phones write in UTC. A DNG without a capture date is left out and listed.
- --maximum-photos takes photos in the order of their names, those that need no
  permission first. Matched photos are left alone, so the next run continues
  where the last one stopped.

LOOKS
Match makes each DNG look like its JPG. Looks are for when you want something
different from the JPG. They are added after the match, and the three options can be
mixed. All are "as the JPG" unless you choose one.
  --light                      bright: lighter, with the brightest parts protected
                               open shadows: lifts dark areas, leaves the rest alone
                               moody: a bit darker, with deeper shadows and calmer
                               color
  --color                      vivid: stronger colors, mostly the weaker ones
                               warm: a little more yellow
                               cool: a little more blue
  --detail                     crisp: sharper than the JPG, with more local
                               contrast. Brings out noise too
                               soft: gentler fine detail, for people
In a Command Prompt, put quotes around a value with spaces: --light "open shadows".
- For less of the phone's look, mix moody and soft.
- To try another look on photos you matched before, add --redo-matched TRUE.
- The AI compares the match with the JPG before the looks are added.
- To take off a --light look in darktable, set AgX's brightness and saturation back
  to 1, and the luminance of the shadows in color balance rgb's 4 ways tab to 0.

WITHOUT THE AI
- Photos whose framing doesn't line up with the JPG are skipped, since nobody
  looks at the pictures. Weak color matches are saved and marked in the report.
- The exit code is 1 when a photo failed, so a scheduled task can tell. The
  permission window counts as No when nobody answers it.

SPEED
- Small renders run side by side on the CPU, up to eight at a time.
- Without the AI, large renders run on the graphics card. With the AI they stay on
  the CPU, because the model needs the card's memory.
- The first run prepares the graphics card, which takes a minute or two. So does the
  first run after a driver update.
- darktable leaves AMD cards off by default, because their driver has caused
  problems. Match turns them on, but first compares a picture from the card with one
  from the CPU, and checks every saved edit on the CPU. If they differ, or the
  driver fails, it does the rest of the run on the CPU. log.txt says so.

WHAT IT WRITES
- Beside each DNG: PXL_....dng.xmp, darktable's normal sidecar. Nothing else in
  the photo folder changes. Data from other programs in an existing sidecar is kept.
- In the working folder:
    mcp.json, agent-session.json   settings, rewritten by every start
    edited-by-this-tool.json       fingerprints of edits it made. Keep this file and
                                   use the same working folder every time: without
                                   it, its own edits count as manual ones
    xmp-backups\                   every sidecar as it was before being replaced
    Match DNG to JPG report.csv    every photo Match worked on, for Excel. Each run
                                   adds its lines at the end (see THE REPORT)
    log.txt, darktable.log,        logs
    darktable-gpu.log
    graphics-card\                 what darktable prepared for the graphics card. It
                                   can be deleted, and the next run makes it again
    tmp\                           darktable's temporary files, deleted at the end
darktable's library exists in memory only.

THE REPORT
One line for each photo saved, skipped or failed, or left alone because you said
No. The preview lists the photos that weren't worked on. You can sort the file,
add columns and notes, or delete lines: Match only adds its own lines. If it is
open in Excel during a run, the new lines wait in "Match DNG to JPG report
(waiting).csv", and the next run moves them over.
- Check this one: the match is weak, and why.
- Areas to lighten, Areas to darken: parts of the picture, in thirds, that still
  differ from the JPG after Match's own masks, and the exposure to add there. For
  "bottom +0.26 EV", add another exposure instance in darktable, set it to
  +0.26 EV and mask it to the bottom of the picture.
- Difference: before, after the automatic match, and in the saved edit. Under 3 is
  close, over 5 is weak. "Worst 5%" is high when small parts are far off.
- Brightness, also of shadows, midtones and highlights: positive means the edit is
  brighter than the JPG, negative darker.
- Green to red, Blue to yellow, Colorfulness: positive means the edit is redder,
  yellower or more colorful than the JPG.
- Framing: 1 is a perfect fit. Under 0.5, the two may be different pictures.
- Fine sharpness %: 100 is as sharp as the JPG.
- Masked areas: how many soft ellipses Match added (see THE MASKS).
- Look: the looks added. All the numbers tell the match without them.
- ISO, Exposure set, Denoise set: a high ISO or exposure with no denoise is worth
  a look at 100% for noise.
- Seconds: how long Match worked on the photo, saving included. The first photo of a
  run also has darktable's start in it. The AI's own time isn't counted. A report
  from before 1.7.0 gets this column at its right end.
- Changes by the AI: with the differences, shows whether the AI improved the match.

THE MASKS
The phone lightens and darkens parts of a picture, which no slider for the whole
picture can copy. For that, Match adds up to two exposure instances, named "JPG
match lighten" and "JPG match darken", at the top of the history panel. Each is
limited to a few soft ellipses that you can move, reshape or delete in the darkroom
like any drawn mask. A photo that has to be rotated or lens corrected to line up
with its JPG gets no masks.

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
Everything else needs your Yes, in the window or as --replace-existing-edits TRUE.
Even then, an edit made while Match is running is left alone.

MODULES IT CAN USE
exposure, color calibration, AgX, tone equalizer, color balance rgb, crop, rotate
and perspective, demosaic (capture sharpening), contrast & texture, contrast
equalizer (fine sharpening), color equalizer, lens correction, denoise (profiled).
White balance stays at "as shot". The AI can't change the masks or the color
equalizer. darktable's own technical modules stay at their defaults.

IF SOMETHING GOES WRONG
- Out of video memory: add --context-size 32768 (the agent's minimum), or close
  other programs that use the graphics card.
- Vision problems: use the BF16 mmproj file for --vision-model-file-path.
- Photos fail: look at the end of log.txt in the working folder.
- Matching is slow: log.txt says when a photo couldn't be fitted on a small copy,
  and whether the graphics card is used.
- The graphics card causes trouble: add --use-gpu FALSE.
