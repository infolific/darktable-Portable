Match DNG to JPG
================
Makes Google Pixel DNGs look like the phone's JPGs, using darktable's MCP server.
Match measures and adjusts each photo, and masks the areas that need a brightness of
their own. Needs darktable 5.8 or later.

INSTALL
Unzip the whole mcp-processes folder anywhere. It has its own Python.

If you update with git pull from a version before 2.4.0, also replace the
mcp-processes\python folder once with the one from the latest zip. The older one can't
show the window. Everything else goes on working with it.

TWO WAYS TO USE IT
- With --gui TRUE a window opens, with every option and the photos they choose. See
  THE WINDOW.
- Without it, everything happens on the command line. See THE COMMAND LINE.
Both choose the same photos, make the same edits and write the same report.

THE WINDOW
   python\python.exe match-dng-to-jpg\match-dng-to-jpg.py --gui TRUE
Other options are filled in when you give them, and win over what the window
remembers. An option left at its default counts as not given. --preview does nothing
here: photos are matched only when you click Start matching.
- Top: the working folder, darktable-mcp.exe and the graphics card.
- Left: which photos (folder, subfolders, dates, maximum, matched before) and how to
  match them (looks, versions to compare, edits made by hand).
- Right: every DNG in the folder. Checked photos will be matched, and the others say why
  not. The list follows each change on the left right away. The line above it tells
  how long the checked photos would take.
- Bottom: "Current processing" shows the photo and the step it is at, and the output.
  "Report" shows the report as a table (see THE REPORT).
Check or uncheck a photo by clicking its box, or press Space for all selected ones.
What you check yourself wins over the options on the left, also when you change
those, until you click "Undo my checks" or close the window. A photo without a JPG
can't be checked.
Double-click a photo to open its JPG. F5 looks at the folder again. In the tables,
click a heading to sort. Right-click a heading of the report to filter by that column.
- Start matching: if checked photos have edits made by hand, it asks before it starts.
- Stop: finishes and saves the photo it is working on, then stops. Click it again
  ("Stop now") to end at once, without saving that photo.
- Clean up looks: shows what it would do to each photo, and does it once you agree (see
  COMPARING LOOKS). It goes by the folder and options on the left, not by the check
  boxes.
The window remembers its options, size and tables in the working folder. If you start
it without --working-folder-path, enter the folder at the top. It then loads what it
remembers there. Give the option in your script launcher to skip that.
Only one window can be open for a working folder. Starting a second one hands its
options to the first.

THE COMMAND LINE
1. Run match-dng-to-jpg.py with your paths, from a script launcher or a Command
   Prompt. No path is built in, and the command line remembers none. This shows a
   preview: what would happen to each photo, and nothing is changed. In a Command
   Prompt opened in the mcp-processes folder:

   python\python.exe match-dng-to-jpg\match-dng-to-jpg.py ^
     --photo-folder-path "D:\Photos\2026-12" ^
     --working-folder-path "D:\Data\Match DNG to JPG" ^
     --darktable-mcp-file-path "D:\darktablePortable\App\darktable\bin\darktable-mcp.exe"

   Only the first two are needed for a preview.

   Don't end a quoted path with a backslash. Any Python 3.8 or later can run the
   script: the matching itself uses the package's own Python.
2. When the list is right, add --preview FALSE and run it again.
3. If photos have manual or unknown darktable edits, a Yes/No window asks before
   they are replaced. No answer within about two minutes counts as No. To say Yes in
   advance, add --replace-existing-edits TRUE.

Try it on a copy of a few photos first. Don't have the same photos open in
darktable while it runs.

OPTIONS (--help lists them too)
  --gui                        TRUE: open the window (see THE WINDOW)
                               FALSE (the default): use the command line
  --preview                    TRUE (the default): only list what would happen
                               FALSE: edit the photos
  --working-folder-path        needed: the folder for everything it writes
                               except the edits, created if it isn't there
  --photo-folder-path          needed: the folder with the DNGs and JPGs. Not needed
                               when --dng-file-paths has only full paths
  --darktable-mcp-file-path    needed to edit: darktable-mcp.exe
  --dng-file-paths             match only these DNGs, with commas between them (see
                               CHOOSING PHOTOS)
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
  --compare-looks              several versions of each photo, to choose from (see
                               COMPARING LOOKS)
  --clean-up-looks             TRUE: don't match, but keep the version you picked and
                               remove the others (see COMPARING LOOKS)
  --use-gpu                    TRUE (the default): darktable uses the graphics card
                               for large renders (see SPEED)
                               FALSE: the CPU does everything

OPTIONS THAT CONFLICT
Options that don't go together don't stop the run. One wins, the others are ignored,
and the output says which:
- --gui TRUE wins over --preview. With --clean-up-looks TRUE, the window opens with
  the cleanup's list.
- --preview TRUE wins over everything: nothing is changed.
- --clean-up-looks TRUE wins over the options for matching: --compare-looks, --light,
  --color, --detail, --redo-matched and --replace-existing-edits.
- --compare-looks wins over --light, --color and --detail.
- --dng-file-paths wins over the dates, --maximum-photos and --include-subfolders.
- A start date after the end date is swapped with it.
A value that can't be right, such as a date that doesn't exist, still stops the run.

CHOOSING PHOTOS
- The dates are compared with the capture date in the DNG's EXIF data, by the
  camera's clock. File dates aren't used, and neither are file names, which Pixel
  phones write in UTC. A DNG without a capture date is left out and listed.
- --maximum-photos takes photos in the order of their names, those that need no
  permission first. Matched photos are left alone, so the next run continues
  where the last one stopped.
- --dng-file-paths matches only the DNGs you list:
     --dng-file-paths "PXL_1.dng, PXL_2.dng, D:\Photos\2026-11\PXL_3.dng"
  Each is a name in the photo folder or a full path, with .dng at its end. The list
  overrides every other choice of photos: the dates, --maximum-photos and
  --include-subfolders don't count, and photos matched before are matched again. Edits
  made by hand still need your Yes, and --preview is still TRUE unless you change it.
  Names with commas in them are fine. Listed files that aren't there, or have no JPG,
  are named, and make the exit code of an editing run 1. The list works with
  --clean-up-looks too.

HOW LONG IT TAKES
The preview ends with an estimate:
  Estimated time: about 1 h 50 min for 42 photos (based on your last 10 similar photos)
A run starts with the same line, and before each further photo says how long is left:
  Photo 12 of 42, about 1 h 15 min left, done around 3:40 PM
- The estimate goes by the report: the median of the seconds that your last 10 saved
  photos took with the same resolution, the same number of versions
  (--compare-looks), and the graphics card used or not.
- If there are none, it takes the nearest ones and adjusts for the difference.
- Without a report it is a rough guess from the resolution, and can be far off on your
  computer. The first run makes the next estimate better.
- During the run, the time left is corrected by how fast this run's photos went.
- Reports from before 2.2.0 have no resolutions. For those photos it is read from the
  DNGs, if they are still in the same place.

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
- To take off a --light look in darktable, set AgX's brightness and saturation back
  to 1, and the luminance of the shadows in color balance rgb's 4 ways tab to 0.

COMPARING LOOKS
To see several looks before choosing, make them all in one run. The matching, which
takes the time, is done once for each photo.
1. Run it with the looks to compare. Commas separate the versions, and + mixes looks
   in one:
     --preview FALSE --compare-looks "moody, vivid + crisp"
   Each photo gets the plain match and one version for each look. --light, --color
   and --detail are ignored in such a run. For photos you matched before, add
   --redo-matched TRUE.
2. Open a photo in darktable. The duplicate manager, on the left of the darkroom,
   lists the versions by name: "Plain match", "Moody", "Vivid + crisp". Hold the
   mouse button down on one to see it, or double-click to open it. In the lighttable
   they are side by side.
3. Type the word keep in the name of the one you like, such as "keep Moody", and then
   click into another name. darktable saves the name only when you leave the box, and
   Enter doesn't do that. You can also edit that version further.
4. Close darktable, and look at what the cleanup would do:
     --clean-up-looks TRUE
   Then add --preview FALSE. It doesn't need --darktable-mcp-file-path.

The cleanup copies all versions of a photo to xmp-backups, puts the edit you picked in
the normal PXL_....dng.xmp, and removes the other versions. Ratings, color labels, tags
and other data stay as they are in PXL_....dng.xmp at that moment, so what digiKam or
another program changed there after the run is kept. The dates, --include-subfolders
and --maximum-photos work as they do for matching.
- Photos without a pick are left alone, and so are photos where two versions have the
  word keep. The preview lists them.
- A version you edited by hand is never removed, only used when you picked it. If that
  is the plain match, another pick can't take its place: delete one of the two.
- Instead of typing keep, you can delete the other versions with the x in the
  duplicate manager. That deletes their XMP files and never the DNG. The cleanup then
  gives the last one the normal name. Rather type keep if digiKam has changed ratings
  or tags since the run: deleting "Plain match" deletes the file digiKam writes to.
- darktable numbers the versions in their file names: PXL_..._01.dng.xmp is version 1
  of PXL_....dng.
- --redo-matched TRUE also redoes photos you have picked a look for.
- darktable Portable keeps no library unless you chose Library=portable, so it always
  shows the files as they are. A darktable that keeps a library remembers removed
  versions and may write them again. Remove the photos from its library before the
  cleanup (not from the disk), and add them again after it.

WHICH MATCHES TO CHECK
- Photos whose framing doesn't line up with the JPG are skipped: the two may be
  different pictures. Weak color matches are saved and marked in the report.
- The exit code is 1 when a photo failed, so a scheduled task can tell.

SPEED
- Small renders run side by side on the CPU, up to eight at a time.
- Large renders run on the graphics card.
- The first run prepares the graphics card, which takes a minute or two. So does the
  first run after a driver update.
- darktable leaves AMD cards off by default, because their driver has caused
  problems. Match turns them on, but first compares a picture from the card with one
  from the CPU, and checks every saved edit on the CPU. If they differ, or the
  driver fails, it does the rest of the run on the CPU. log.txt says so.

WHAT IT WRITES
- Beside each DNG: PXL_....dng.xmp, darktable's normal sidecar, and with
  --compare-looks PXL_..._01.dng.xmp and so on. Nothing else in the photo folder
  changes. Data from other programs in an existing sidecar is kept.
- In the working folder:
    edited-by-this-tool.json       fingerprints of edits it made. Keep this file and
                                   use the same working folder every time: without
                                   it, its own edits count as manual ones
    xmp-backups\                   every sidecar as it was before being replaced
    Match DNG to JPG report.csv    every photo Match worked on, for Excel. Each run
                                   adds its lines at the end (see THE REPORT)
    match-dng-to-jpg.ini           what the window remembers
    match-dng-to-jpg.lock          there while the window is open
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
- Difference: before, and in the saved edit. Under 3 is close, over 5 is weak.
  "Worst 5%" is high when small parts are far off.
- Brightness, also of shadows, midtones and highlights: positive means the edit is
  brighter than the JPG, negative darker.
- Green to red, Blue to yellow, Colorfulness: positive means the edit is redder,
  yellower or more colorful than the JPG.
- Framing: 1 is a perfect fit. Under 0.5, the two may be different pictures.
- Fine sharpness %: 100 is as sharp as the JPG.
- Masked areas: how many soft ellipses Match added (see THE MASKS).
- Look: the looks added, or the versions made to compare. All the numbers
  tell the match without them.
- ISO, Exposure set, Denoise set: a high ISO or exposure with no denoise is worth
  a look at 100% for noise.
- Resolution: of the DNG's raw image, in pixels.
- Graphics card: its name. "Not used" is --use-gpu FALSE, and "Not usable" means that
  darktable found no card it can use, or that the card failed.
- Seconds: how long Match worked on the photo, saving included. The first photo of a
  run also has darktable's start in it.
Columns that a report from an earlier version doesn't have yet are added at its right
end.
A report from before 2.0.0 keeps two columns that new lines leave blank, and that you
can delete: "Difference, automatic match" and "Changes by the AI".

THE MASKS
The phone lightens and darkens parts of a picture, which no slider for the whole
picture can copy. For that, Match adds up to two exposure instances, named "JPG
match lighten" and "JPG match darken", at the top of the history panel. Each is
limited to a few soft ellipses that you can move, reshape or delete in the darkroom
like any drawn mask. A photo that has to be rotated or lens corrected to line up
with its JPG gets no masks.

FINDING THE TWO EDITS IN DARKTABLE
- The matched edit is named, for example, "Match Edits 2026-12-31 18:48". With
  --compare-looks, the versions are named after their looks instead. The names are in
  the duplicate manager, on the left of the darkroom.
- darktable's default edit is the first part of the history panel: click the last
  step before Match's changes to see it, and the top step to return to the match.
  log.txt says how many steps are defaults. If you change something while the
  default step is selected, darktable drops the matched steps.

WHICH XMP FILES IT MAY CHANGE WITHOUT ASKING
- no sidecar, or a sidecar without darktable edits
- only darktable's automatic defaults
- edits this tool made and nobody changed since. Only opening one in darktable is no
  change
Everything else needs your Yes, in the window or as --replace-existing-edits TRUE.
Even then, an edit made while Match is running is left alone.

MODULES IT CAN USE
exposure, color calibration, AgX, tone equalizer, color balance rgb, crop, rotate
and perspective, demosaic (capture sharpening), contrast & texture, contrast
equalizer (fine sharpening), color equalizer, lens correction, denoise (profiled).
White balance stays at "as shot". darktable's own technical modules stay at their
defaults.

IF SOMETHING GOES WRONG
- Photos fail: look at the end of log.txt in the working folder.
- Matching is slow: log.txt says when a photo couldn't be fitted on a small copy,
  and whether the graphics card is used.
- The graphics card causes trouble: add --use-gpu FALSE.
