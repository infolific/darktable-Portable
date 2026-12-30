"""KoboldCpp as the agent that drives a process: its settings files and its command line."""
from __future__ import annotations

import os
import subprocess
import sys

from app_base import write_json


def session(folder: str, prompt: str, tools) -> dict:
    """The agent's session file: the prompt, and only the process's own tools."""
    return {"session_format": "koboldcpp-agent", "session_format_version": 2,
            "messages": [{"role": "system", "content": prompt}],
            "temperature": 0.6, "max_tokens": 4096, "reasoning_effort": "low",
            "max_agent_steps": 100000, "autocompact_tokens": 28000,
            "mcp_follows_model": True, "mcp_endpoint": None,
            # the agent needs none of its general file, web and shell tools for these jobs
            "disabled_tools": ["delete", "edit", "glob", "grep", "read", "shell", "view_image", "web_fetch", "write"],
            "workdir": folder, "confirmation_mode": "on", "tool_confirmation": {t: "off" for t in tools},
            "show_reasoning": False, "verbose": False, "no_color": False, "request_timeout": 1800,
            "max_tool_result_chars": 2000000, "pending_interruption": False}


def write_settings(folder: str, name: str, server_command: list, prompt: str, tools) -> tuple:
    """Write mcp.json (how KoboldCpp starts the process's MCP server, called name) and agent-session.json to folder.
    Returns their paths."""
    mcp_file, session_file = os.path.join(folder, "mcp.json"), os.path.join(folder, "agent-session.json")
    write_json(mcp_file, {"mcpServers": {name: {"command": server_command[0], "args": server_command[1:]}}})
    write_json(session_file, session(folder, prompt, tools))
    return mcp_file, session_file


def command(exe: str, model: str, vision_model: str, context_size: int, port: int, settings: tuple) -> list:
    """KoboldCpp's command line: the model on the graphics card, reachable from this computer only, with its agent."""
    mcp_file, session_file = settings
    return [exe, "--model", model, "--mmproj", vision_model, "--usevulkan", "--gpulayers", "-1",
            "--contextsize", str(context_size), "--visionmaxres", "1792", "--jinja", "--host", "127.0.0.1",
            "--port", str(port), "--skiplauncher", "--mcpfile", mcp_file, "--agent", "--agentload", session_file]


def run(argv: list, folder: str) -> int:
    """Run KoboldCpp in folder until it is closed; its exit code. Its agent needs a console to type in, so it gets a
    window of its own when this script's output goes elsewhere (a launcher's output panel, a file)."""
    flags = 0 if sys.stdout is not None and sys.stdout.isatty() else getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    return subprocess.call(argv, cwd=folder, creationflags=flags)
