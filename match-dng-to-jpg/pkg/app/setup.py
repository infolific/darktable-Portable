"""Writes the KoboldCpp settings files into the data folder. Run by Start.cmd on every start."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

PROMPT = """You match Google Pixel DNG photos to the JPGs the phone made, using the MCP tools. darktable does the developing.

Workflow:
1. When the user names a folder, call start_folder. If they didn't name one, ask for it.
2. If it reports photos that need permission, call ask_permission once. The user answers in a window. Never claim permission yourself.
3. Call next_photo. If it says still working, call it again. Matching takes a minute or more per photo.
4. Look at the picture: target JPG on the left, DNG in the middle, difference map on the right. Read the numbers too.
   Negative brightness means the DNG is too dark, positive too bright. An average difference under 3 is close, under 5 is acceptable.
5. The automatic match is usually right, so normally call save_photo at once. Only if you clearly see a remaining difference, call adjust_photo with small steps, at most 3 times.
   Fine sharpness was measured at full size and can't be judged from the picture, so leave the sharpen_, detail_ and denoise settings alone.
6. Call save_photo, then next_photo, and repeat until it says finished. Don't stop to ask between photos.
7. If a warning says the framing doesn't line up and the pictures show different scenes, call skip_photo.
8. At the end, give a short summary: saved, skipped and why.

Never say a photo was saved unless save_photo said so."""


def session(data):
    import server
    tools = [t[0] for t in server.TOOLS]
    return {"session_format": "koboldcpp-agent", "session_format_version": 2,
            "messages": [{"role": "system", "content": PROMPT}],
            "temperature": 0.6, "max_tokens": 4096, "reasoning_effort": "low",
            "max_agent_steps": 100000, "autocompact_tokens": 28000,
            "mcp_follows_model": True, "mcp_endpoint": None,
            # the agent needs none of its general file, web and shell tools for this job
            "disabled_tools": ["delete", "edit", "glob", "grep", "read", "shell", "view_image", "web_fetch", "write"],
            "workdir": data, "confirmation_mode": "on", "tool_confirmation": {t: "off" for t in tools},
            "show_reasoning": False, "verbose": False, "no_color": False, "request_timeout": 1800,
            "max_tool_result_chars": 2000000, "pending_interruption": False}


def main():
    exe, data = os.path.abspath(sys.argv[1]), os.path.abspath(sys.argv[2])
    model = os.path.splitext(os.path.basename(sys.argv[3]))[0]
    os.makedirs(data, exist_ok=True)
    mcp = {"mcpServers": {"match-dng-to-jpg": {"command": sys.executable,
                                               "args": ["-I", "-X", "utf8", os.path.join(HERE, "server.py"), exe, data, model]}}}
    for name, content in (("mcp.json", mcp), ("agent-session.json", session(data))):
        with open(os.path.join(data, name), "w", encoding="utf-8") as f:
            json.dump(content, f, indent=2, ensure_ascii=False)
    print("Settings written to", data)


if __name__ == "__main__":
    main()
