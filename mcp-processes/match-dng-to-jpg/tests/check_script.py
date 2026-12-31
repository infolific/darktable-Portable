"""Runs the launching script with a real darktable-mcp. Usage: check_script.py <darktable-mcp> <photos>"""
import csv, glob, io, os, subprocess, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, H)
sys.path[:0] = [os.path.dirname(H), os.path.join(os.path.dirname(H), "..", "common")]
import darktable, imaging, mkdng
import numpy as np
from PIL import Image
exe, src = sys.argv[1:3]
T = tempfile.mkdtemp(prefix="script \u00e9 "); F = os.path.join(T, "photos"); W = os.path.join(T, "work"); os.makedirs(F)
def pair(n, dng, jpg, size=(800, 600)):
    mkdng.make(os.path.join(src, dng), os.path.join(F, f"PXL_{n}.RAW-02.ORIGINAL.dng"), size=size)
    Image.open(os.path.join(src, jpg)).convert("RGB").resize(size).save(os.path.join(F, f"PXL_{n}.RAW-01.COVER.jpg"))
pair(1, "coffee.png", "coffee.png", (4000, 3000)); pair(2, "chelsea.png", "astronaut.png"); pair(3, "chelsea.png", "chelsea.png"); pair(4, "coffee.png", "coffee.png")
j = os.path.join(F, "PXL_3.RAW-01.COVER.jpg"); im = Image.open(j).convert("RGB")   # the phone lightened the bottom
im.paste(im.crop((0, 400, 800, 600)).point(lambda x: min(255, int(x * 1.3))), (0, 400)); im.save(j, quality=95)
def run(*more):
    r = subprocess.run([sys.executable, "-X", "utf8", os.path.join(H, "..", "match-dng-to-jpg.py"), "--working-folder-path", W, "--photo-folder-path", F,
                        "--darktable-mcp-file-path", exe, *more], stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8")
    print(r.stdout, r.stderr, sep="\n"); return r
xmps = lambda: sorted(os.path.basename(x)[4] for x in glob.glob(os.path.join(glob.escape(F), "*.xmp")))
r = run(); assert r.returncode == 0 and "Will be edited: 4" in r.stdout and not xmps() and not os.path.exists(W)
r = run("--preview", "FALSE", "--maximum-photos", "3"); assert r.returncode == 0, r.returncode
assert xmps() == ["1", "3"], xmps()   # 2 shows two different scenes, 4 is past the limit
assert "Saved 2, skipped or failed 1." in r.stdout
found = os.path.join(W, "Match DNG to JPG report.csv")
def read(): return list(csv.DictReader(open(found, encoding="utf-8-sig", newline="")))
rows = {x["Photo"][4]: x for x in read()}
assert [(n, rows[n]["Result"]) for n in rows] == [("1", "Saved"), ("2", "Skipped"), ("3", "Saved")], rows
assert [rows[n]["Resolution"] for n in "123"] == ["4000 x 3000", "800 x 600", "800 x 600"] and all(rows[n]["Graphics card"] for n in "123"), rows
assert "Estimated time: about" in r.stderr and "a rough guess" in r.stderr and "Photo 3 of 3, about" in r.stderr
print("areas:", rows["3"]["Areas to lighten"], "|", rows["3"]["Areas to darken"], "|", rows["1"]["Areas to lighten"], "|", rows["1"]["Areas to darken"])
left = [float(x.split()[-2]) for x in rows["3"]["Areas to lighten"].split("; ") if x]   # soft masks leave a little of a hard edge
assert int(rows["3"]["Masked areas"]) >= 1 and max(left, default=0) <= 0.2, rows["3"]    # about 0.5 EV without masks
assert all(int(rows[n]["Seconds"]) > 0 for n in "123"), rows
assert rows["3"]["Exposure set"] and rows["3"]["Midtones brightness"], rows["3"]
xmp = lambda n: open(os.path.join(F, f"PXL_{n}.RAW-02.ORIGINAL.dng.xmp"), encoding="utf-8").read()
assert "JPG match lighten" in xmp(3) and 'mask_type="32"' in xmp(3)
log = open(os.path.join(W, "log.txt"), encoding="utf-8").read(); print(log)
assert "Large renders use" in log or "so the CPU does everything" in log      # with a graphics card, or without one
slow = [n for n in "123" if f"PXL_{n}.RAW-02.ORIGINAL.dng: fitted on the DNG itself" in log]
assert slow == ["2", "3"], slow   # 1 is big enough for a small copy
assert float(rows["1"]["Difference, final"]) < float(rows["1"]["Difference before"])
assert rows["1"]["Edit name"].startswith("Match Edits 20") and "framing" in rows["2"]["Check this one"]
r = run("--preview", "FALSE", "--maximum-photos", "1"); assert r.returncode == 0 and len(read()) == 4 and read()[3]["Photo"][4] == "2", read()
r = run(); assert "left alone: 2" in r.stdout and "Will be edited: 2" in r.stdout
assert "for 2 photos (based on your last similar photo)" in r.stdout      # photo 3 has their size
r = run("--dng-file-paths", os.path.join(F, "PXL_3.RAW-02.ORIGINAL.dng") + ", PXL_9.dng", "--maximum-photos", "1", "--start-date", "2099-01-01")
assert "Will be edited: 1" in r.stdout and "no such DNG file: 1\n  PXL_9.dng" in r.stdout
for n in (1, 2, 4): os.remove(os.path.join(F, f"PXL_{n}.RAW-02.ORIGINAL.dng"))
def shown():
    """Photo 3 as its sidecar develops it: (brightness, chroma, strength of its edges)."""
    s = darktable.Server(exe, os.path.join(T, "look"), open(os.path.join(T, "look.log"), "wb"))
    try:
        i = s.tool("import_images", paths=[os.path.join(F, "PXL_3.RAW-02.ORIGINAL.dng")])["images"][0]["imgid"]
        a = imaging.arr(Image.open(io.BytesIO(s.tool("render", input={"imgid": i}, width=800, height=800))).convert("RGB"))
    finally:
        s.close()
    c = imaging.lab(a); return c[..., 0].mean(), np.hypot(c[..., 1], c[..., 2]).mean(), imaging.edges(a)[0]
was = shown(); r = run("--preview", "FALSE", "--redo-matched", "TRUE", "--light", "bright", "--color", "vivid", "--detail", "crisp")
assert r.returncode == 0 and "Saved 1," in r.stdout and "Look:           bright, vivid, crisp" in r.stderr + r.stdout
now = shown(); print("bright, vivid, crisp:", was, "->", now); assert now[0] > was[0] + 3 and now[1] > was[1] * 1.1 and now[2] > was[2] * 1.1
last = read()[-1]; assert last["Look"] == "bright, vivid, crisp" and rows["3"]["Look"] == "", last
assert abs(float(last["Difference, final"]) - float(rows["3"]["Difference, final"])) < 0.3, last     # the numbers tell the match without the looks
assert xmp(3).count('multi_name="JPG match lighten"') == 1   # the old edit's masks are gone
# several versions to choose from, one of them picked as a person does it in the duplicate manager
r = run("--preview", "FALSE", "--redo-matched", "TRUE", "--compare-looks", "moody, vivid + crisp"); assert r.returncode == 0 and "and 2 more versions" in r.stdout
D = os.path.join(F, "PXL_3.RAW-02.ORIGINAL"); mine = [D + n + ".dng.xmp" for n in ("", "_01", "_02")]
there = lambda: sorted(glob.glob(glob.escape(D) + "*.xmp")); assert there() == sorted(mine), there()
assert read()[-1]["Look"] == "Versions: Plain match, Moody, Vivid + crisp", read()[-1]
def versions():
    """Brightness of each of photo 3's versions, all opened by darktable from the one DNG."""
    s = darktable.Server(exe, os.path.join(T, "versions"), open(os.path.join(T, "versions.log"), "wb"), write_xmp="on import")
    try:
        s.tool("import_images", paths=[D + ".dng"])
        return sorted(imaging.lab(imaging.arr(Image.open(io.BytesIO(s.tool("render", input={"imgid": i["imgid"]}, width=400, height=400))).convert("RGB")))[..., 0].mean()
                      for i in s.tool("list_images"))
    finally:
        s.close()
found = versions(); print("versions:", found); assert len(found) == 3 and found[1] - found[0] > 3, found     # moody is the darkest
r = run("--clean-up-looks", "TRUE"); assert "Nothing picked yet: left alone: 1" in r.stdout and there() == sorted(mine)
with open(mine[1], encoding="utf-8") as f: text = f.read()
assert 'version_name="Moody"' in text
with open(mine[1], "w", encoding="utf-8") as f: f.write(text.replace('version_name="Moody"', 'version_name="keep Moody"'))
r = run("--clean-up-looks", "TRUE", "--preview", "FALSE"); assert r.returncode == 0 and "Cleaned up 1," in r.stdout
assert there() == [mine[0]] and 'version_name="Moody"' in xmp(3)
now = versions(); assert len(now) == 1 and abs(now[0] - found[0]) < 0.1, (now, found)
r = run(); assert "left alone: 1" in r.stdout      # the pick counts as matched
assert not os.listdir(os.path.join(W, "tmp"))
print("SCRIPT PASS")
