"""End-to-end test with a real darktable-mcp. Usage: check_rules.py <darktable-mcp> <folder with JPG/PNG photos: a b c>"""
import csv, hashlib, os, shutil, sys, tempfile, time
import xml.etree.ElementTree as ET
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "..", "common"), H]
import importlib
import darktable, matcher, mkdng, sidecar
editor = importlib.import_module("editor")
from PIL import Image
exe, src = sys.argv[1:3]
T = tempfile.mkdtemp(prefix="match test é ")
F = os.path.join(T, "photos"); os.makedirs(F)
SZ = (1200, 900) if len(sys.argv) > 3 else (800, 600)
def pair(n, img, jpg=True):
    d = os.path.join(F, f"PXL_{n}.RAW-02.ORIGINAL.dng"); mkdng.make(os.path.join(src, img), d, size=SZ)
    if jpg: Image.open(os.path.join(src, img)).convert("RGB").resize(SZ, Image.LANCZOS).save(os.path.join(F, f"PXL_{n}.RAW-01.COVER.jpg"), quality=93)
    return d
def edit(d, stack=None):
    s = darktable.Server(exe, os.path.join(T, f"e{time.time_ns()}"), open(os.devnull, "wb"), write_xmp="after edit" if stack else "on import")
    i = s.tool("import_images", paths=[d])["images"][0]["imgid"]
    s.tool("image_stats", input={"imgid": i}, width=64, height=64)
    if stack: s.tool("render", input={"imgid": i}, width=64, height=64, stack=stack)
    else: s.tool("set_rating", imgids=[i], rating=3)
    s.close(); assert os.path.exists(d + ".xmp")
ok = True
def check(name, cond, extra=""):
    global ok; ok &= bool(cond); print("PASS" if cond else "FAIL", name, extra, flush=True)
A, B, C, D = pair("1", "astronaut.png"), pair("2", "chelsea.png"), pair("3", "coffee.png"), pair("4", "chelsea.png")
E = pair("5", "coffee.png", jpg=False)
edit(B); edit(C, [{"operation": "exposure", "params": {"exposure": 2}}])
LR = """<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>
<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:xmp="http://ns.adobe.com/xap/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" xmlns:digiKam="http://www.digikam.org/ns/1.0/" xmp:Rating="4" crs:Exposure2012="+1.35" digiKam:PickLabel="2"><dc:subject><rdf:Bag><rdf:li>famille \u00e9t\u00e9</rdf:li></rdf:Bag></dc:subject></rdf:Description></rdf:RDF></x:xmpmeta>"""
open(D + ".xmp", "w", encoding="utf-8").write(LR)
sha = lambda p: hashlib.sha256(open(p, "rb").read()).hexdigest()
snap = {f: sha(os.path.join(F, f)) for f in os.listdir(F)}
data = os.path.join(T, "data")
quick = matcher.Match.fit
matcher.Match.fit = lambda self, passes=None, search=True: quick(self, ((1, 0, matcher.TONE),), search)
if len(sys.argv) < 4: matcher.Match.detail = lambda self: None
app = editor.App(exe, data, 1, F)
L = app.ledger
def counts(): return app.saved, app.skipped, app.failed
def report(): return list(csv.DictReader(open(app.report_file.path, encoding="utf-8-sig", newline="")))
meanwhile = []      # what someone else does while a photo is being matched
whole_run = matcher.Match.run
def run(self):
    whole_run(self)
    while meanwhile: meanwhile.pop()()
matcher.Match.run = run
check("classify", [sidecar.classify(x, L)[0] for x in (A, B, C, D)] == ["none", "default", "manual", "none"], [sidecar.classify(x, L)[0] for x in (A, B, C, D)])
app.scan(); check("scan", (len(app.queue), len(app.blocked)) == (3, 1))
try: darktable.Photo([darktable.Server(exe, os.path.join(T, "other"), open(os.devnull, "wb"))], A, matcher.ALLOWED).render([{"operation": "filmicrgb", "params": {"contrast": 1}}], 64); check("other modules refused", False)
except darktable.DarktableError: check("other modules refused", True)
asked = []
editor.ask_person = lambda *a: bool(asked.append(a))      # No
meanwhile.append(lambda: check("nothing written before saving", not os.path.exists(A + ".xmp")))
check("first run", app.run() == 0 and counts() == (3, 0, 0) and len(asked) == 1, counts())
first = report()[1]; check("report", [x["Result"] for x in report()] == ["Left alone: edited before"] + ["Saved"] * 3, first)
check("first photo", float(first["Difference, final"]) < float(first["Difference before"]), (first["Difference before"], first["Difference, final"]))
now = {f: sha(os.path.join(F, f)) for f in os.listdir(F)}
changed = sorted(f for f in now if snap.get(f) != now[f]); 
check("only 3 sidecars changed", changed == sorted(os.path.basename(x) + ".xmp" for x in (A, B, D)), changed)
o1, o2 = ET.fromstring(LR.split("?>", 1)[1]), ET.parse(D + ".xmp").getroot()
check("other apps' data untouched", sidecar.others(o1) == sidecar.others(o2))
check("saved ones recognised", all(sidecar.classify(x, L)[0] == "tool" for x in (A, B, D)))
used = {li.get(sidecar.DT + "operation") for li in ET.parse(A + ".xmp").getroot().iter(sidecar.RDF + "li")} - {None}
ops = lambda p: [li.get(sidecar.DT + "operation") for li in ET.parse(p).getroot().iter(sidecar.RDF + "li") if li.get(sidecar.DT + "operation")]
hist = ops(A + ".xmp"); n = hist.index("gamma"); print("history:", hist)
check("defaults come first", len(hist) > len(set(hist)) and set(hist[:len(set(hist)) - 2]) >= {"rawprepare", "colorin", "colorout", "gamma"})
if len(sys.argv) > 3: check("fine sharpening saved and measured", "atrous" in hist and 80 <= float(first["Fine sharpness %"] or 0) <= 125, first["Fine sharpness %"])
print("modules in history:", sorted(used)); check("no other tone mapper", not used & {"sigmoid", "filmicrgb"})
edit(D, [{"operation": "exposure", "params": {"exposure": 1}}])
name = ET.parse(D + ".xmp").getroot().find(".//" + sidecar.RDF + "Description").get(sidecar.DT + "version_name")
check("darktable keeps the edit's name", (name or "").startswith("Match Edits 20"), name)
check("later manual edit detected", sidecar.classify(D, L)[0] == "manual")
app.scan(); check("rescan", (len(app.queue), len(app.blocked)) == (0, 2))      # C and D
before = sha(C + ".xmp"); app.run()
check("No means untouched", counts() == (3, 0, 0) and sha(C + ".xmp") == before)
s = []
def edit_d(): edit(D, [{"operation": "exposure", "params": {"exposure": .5}}]); s.append(sha(D + ".xmp"))
editor.ask_person = lambda *a: True; meanwhile.append(edit_d); app.run()      # while C is matched, which comes first
check("Yes starts fresh", sidecar.classify(C, L)[0] == "tool" and sha(C + ".xmp") != before)
check("backup kept", any(sha(os.path.join(data, "xmp-backups", f)) == before for f in os.listdir(os.path.join(data, "xmp-backups"))))
check("an edit made after the Yes is protected", counts() == (4, 1, 0) and sha(D + ".xmp") == s[-1], counts())
edit(C, [{"operation": "exposure", "params": {"exposure": 1}}]); before = sha(C + ".xmp"); os.remove(A + ".xmp")
def edit_a(): edit(A, [{"operation": "exposure", "params": {"exposure": .7}}]); s.append(sha(A + ".xmp"))
def never(*a): raise AssertionError("asked, though the command line said yes")
editor.ask_person = never; app.choices["replace"] = True
app.scan(); check("--replace-existing-edits asks nothing", (len(app.queue), len(app.blocked)) == (3, 0))
meanwhile.append(edit_a); app.run()       # while A itself is matched
check("--replace-existing-edits replaces", all(sidecar.classify(x, L)[0] == "tool" for x in (C, D)) and sha(C + ".xmp") != before)
check("and backs up", any(sha(os.path.join(data, "xmp-backups", f)) == before for f in os.listdir(os.path.join(data, "xmp-backups"))))
check("but not an edit made while that photo is matched", counts() == (6, 2, 0) and sha(A + ".xmp") == s[-1], counts())
app.close(); check("temporary library removed", not os.path.exists(app.temp))
shutil.rmtree(T, ignore_errors=True); print("ALL PASS" if ok else "SOME FAILED"); sys.exit(not ok)
