"""The MCP side of a process's server: JSON-RPC over standard input and output, one message per line."""
import json
import sys


def serve(name, version, tools, call, on_error=lambda e: None):
    """Answer an MCP client until it closes standard input. tools is a list of (name, description, input schema);
    call(tool name, arguments) returns a tool's result or raises, which on_error is told about and the client sees as
    the tool's error."""
    out = sys.stdout.buffer
    sys.stdout = sys.stderr   # a stray print must not end up between the messages
    for line in sys.stdin.buffer:
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        if "id" not in msg:
            continue
        r = {"jsonrpc": "2.0", "id": msg["id"]}
        method, p = msg.get("method"), msg.get("params") or {}
        if method == "initialize":
            r["result"] = {"protocolVersion": p.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                           "serverInfo": {"name": name, "version": version}}
        elif method == "tools/list":
            r["result"] = {"tools": [dict(name=n, description=d, inputSchema=s) for n, d, s in tools]}
        elif method == "ping":
            r["result"] = {}
        elif method == "tools/call":
            try:
                r["result"] = call(p.get("name"), p.get("arguments") or {})
            except Exception as e:
                on_error(e)
                r["result"] = {"isError": True, "content": [{"type": "text", "text": f"Error: {e}"}]}
        else:
            r["error"] = {"code": -32601, "message": "Method not found"}
        out.write(json.dumps(r).encode() + b"\n")
        out.flush()
