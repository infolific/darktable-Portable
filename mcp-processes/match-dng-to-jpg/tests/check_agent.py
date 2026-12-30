"""Checks the settings files against KoboldCpp's own agent and MCP code. Usage: check_agent.py <koboldcpp source> <darktable-mcp> <photos>"""
import json, os, re, subprocess, sys, tempfile
H = os.path.dirname(os.path.abspath(__file__)); APP = os.path.join(H, "..")
kc, exe, src = sys.argv[1:4]
sys.path[:0] = [kc, H]
import kcpp_agent as ka, mkdng
from pathlib import Path
from PIL import Image
T = tempfile.mkdtemp(prefix="agent test "); data = os.path.join(T, "data")
F = os.path.join(T, "ph"); os.makedirs(F)
d = os.path.join(F, "PXL_9.RAW-02.ORIGINAL.dng"); mkdng.make(os.path.join(src, "coffee.png"), d, size=(800, 600))
Image.open(os.path.join(src, "coffee.png")).convert("RGB").resize((800, 600)).save(os.path.join(F, "PXL_9.RAW-01.COVER.jpg"))
model = os.path.join(T, "Qwen3.8-27B-Q4_K_M.gguf"); open(model, "wb").close()
subprocess.run([sys.executable, "-X", "utf8", os.path.join(APP, "match-dng-to-jpg.py"), "--working-folder-path", data, "--photo-folder-path", F,
                "--darktable-mcp-file-path", exe, "--koboldcpp-file-path", os.path.join(kc, "koboldcpp.py"), "--model-file-path", model,
                "--vision-model-file-path", model, "--preview", "FALSE", "--start-koboldcpp", "FALSE"], check=True)
s = ka.load_session_file(Path(data, "agent-session.json"))
names = {t["function"]["name"] for t in ka.TOOLS}
assert set(s["disabled_tools"]) == names - {"ask_user"}, names
code = open(os.path.join(kc, "koboldcpp.py"), encoding="utf-8").read()
ns = {}
exec("import json,os,shutil,subprocess,threading,queue,random,time\n" + "".join(re.search(r"^" + p + r".*?(?=^\S)", code, re.S | re.M).group(0) for p in (r"class MCPStdioClient:", r"def get_base64_from_media_data\(", r"def sweep_media_from_mcpcontent\(")), ns)
cfg = json.load(open(os.path.join(data, "mcp.json"), encoding="utf-8"))["mcpServers"]["match-dng-to-jpg"]
c = ns["MCPStdioClient"](command=cfg["command"], largs=cfg["args"], cwd=data)
rq = lambda m, p: c.send({"jsonrpc": "2.0", "id": rq.__dict__.setdefault("n", 0) or 1, "method": m, "params": p})
rq("initialize", {}); c.send({"jsonrpc": "2.0", "method": "notifications/initialized"}, await_response=False)
class Fake:
    def list_tools(self): return rq("tools/list", {})["result"]
    def request(self, m, p): return rq(m, p)
tools, tn, warn = ka.discover_mcp_tools(Fake()); assert len(tn) == 6 and not warn, warn
assert set(s["tool_confirmation"]) == tn
print(ka.call_mcp_tool(Fake(), "start_folder", {})[:300])
while True:
    r = ka.limit_text(ka.call_mcp_tool(Fake(), "next_photo", {}), "tool result", s["max_tool_result_chars"])
    if "Still working" not in r: break
assert len(ns["sweep_media_from_mcpcontent"](r)) == 1; print("the agent's model gets the picture")
r = ka.call_mcp_tool(Fake(), "save_photo", {}); print(r); assert "Qwen3.8-27B-Q4_K_M Edits 20" in r and "Saved" in r and os.path.exists(d + ".xmp")
c.process.stdin.close(); c.process.wait(30); left = os.listdir(os.path.join(data, "tmp")); assert not left, left
print("AGENT TEST PASS")
