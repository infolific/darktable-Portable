"""End-to-end test with a real darktable-mcp. Usage: check_rules.py <darktable-mcp> <folder with JPG/PNG photos: a b c>"""
import hashlib, json, os, shutil, sys, tempfile, time
import xml.etree.ElementTree as ET
H = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(H, ".."), os.path.join(H, "..", "..", "common"), H]
import darktable, matcher, mkdng, server, sidecar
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
app = server.App(exe, data, 1, F)
L = app.ledger
check("classify", [sidecar.classify(x, L)[0] for x in (A, B, C, D)] == ["none", "default", "manual", "none"], [sidecar.classify(x, L)[0] for x in (A, B, C, D)])
r = app.start_folder()
check("scan", (r["ready_to_match"], r["need_permission_count"], r["dng_without_jpg_count"]) == (3, 1, 1))
def step(fn, **k):
    o = server.call(app, fn, k)["content"]; return json.loads(o[0]["text"]), o
def nxt():
    while True:
        d, o = step("next_photo")
        if "Still working" not in d.get("status", ""): return d, o
d, o = nxt()
check("first photo", d["difference_now"]["average"] < d["difference_before"], (d["difference_before"], d["difference_now"]["average"]))
first_sharp = d.get("fine_sharpness_percent_of_jpg") or 0
check("picture size", len(o[1]["data"]) < 400000, len(o[1]["data"]))
try: step("adjust_photo", changes={"filmicrgb.contrast": 1}); check("other modules refused", False)
except ValueError: check("other modules refused", True)
a, _ = step("adjust_photo", changes={"exposure": -3}); check("bad change undone", "Undone" in a["result"], a["result"])
check("nothing written before saving", not os.path.exists(A + ".xmp"))
print(step("save_photo")[0])
d, _ = nxt(); print(step("save_photo")[0]); d, _ = nxt(); print(step("save_photo")[0]); d, _ = nxt()
check("finished", d.get("finished") and d["saved"] == 3, d)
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
if len(sys.argv) > 3: check("fine sharpening saved and measured", "atrous" in hist and 80 <= (d.get("fine_sharpness_percent_of_jpg") or first_sharp) <= 125, first_sharp)
print("modules in history:", sorted(used)); check("no other tone mapper", not used & {"sigmoid", "filmicrgb"})
edit(D, [{"operation": "exposure", "params": {"exposure": 1}}])
name = ET.parse(D + ".xmp").getroot().find(".//" + sidecar.RDF + "Description").get(sidecar.DT + "version_name")
check("darktable keeps the edit's name", (name or "").startswith("AI Edits 20"), name)
check("later manual edit detected", sidecar.classify(D, L)[0] == "manual")
r = app.start_folder(); check("rescan", (r["ready_to_match"], r["already_matched_by_this_tool"], r["need_permission_count"]) == (0, 2, 2))
before = sha(C + ".xmp"); server.ask_person = lambda *a: False; app.ask_permission()
check("No means untouched", nxt()[0].get("finished") and sha(C + ".xmp") == before)
app.start_folder(); server.ask_person = lambda *a: True; print(app.ask_permission()); nxt(); print(step("save_photo")[0])
check("Yes starts fresh", sidecar.classify(C, L)[0] == "tool" and sha(C + ".xmp") != before)
check("backup kept", any(sha(os.path.join(data, "xmp-backups", f)) == before for f in os.listdir(os.path.join(data, "xmp-backups"))))
nxt(); edit(D, [{"operation": "exposure", "params": {"exposure": .5}}]); s = sha(D + ".xmp"); step("save_photo")
check("edit made meanwhile is protected", sha(D + ".xmp") == s)
edit(C, [{"operation": "exposure", "params": {"exposure": 1}}]); before = sha(C + ".xmp")
def never(*a): raise AssertionError("asked, though the command line said yes")
server.ask_person = never; app.choices["replace"] = True
r = app.start_folder(); check("--replace-existing-edits asks nothing", (r["ready_to_match"], r["need_permission_count"]) == (2, 0), r["next_step"])
nxt(); step("save_photo"); check("--replace-existing-edits replaces", sidecar.classify(C, L)[0] == "tool" and sha(C + ".xmp") != before)
check("and backs up", any(sha(os.path.join(data, "xmp-backups", f)) == before for f in os.listdir(os.path.join(data, "xmp-backups"))))
edit(D, [{"operation": "exposure", "params": {"exposure": .7}}]); s = sha(D + ".xmp"); r, _ = nxt()
check("but not an edit made after the scan", "Skipped" in r.get("result", "") and sha(D + ".xmp") == s, r)
app.close(); check("temporary library removed", not os.path.exists(app.temp))
shutil.rmtree(T, ignore_errors=True); print("ALL PASS" if ok else "SOME FAILED"); sys.exit(not ok)
