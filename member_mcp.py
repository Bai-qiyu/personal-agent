"""Stateless, turn-scoped MCP tools. Only the scheduler supplies room and identity."""
import argparse
import json
import sqlite3

import board

TOOLS = {
    "read": ("Read and acknowledge new notes and task changes. full=true includes history.", "full"),
    "create": ("Create a pending task. text is its unique title.", "text"),
    "claim": ("Claim task id atomically. Keep the returned version.", "id"),
    "done": ("Finish your claimed task. Include outcome and file paths in text.", "id version text"),
    "release": ("Release your claimed task.", "id version"),
    "write": ("Append a public progress note without waking teammates.", "text"),
    "wake": ("Send a public message to another member and wake them.", "target text"),
    "wait": ("Request wake on new notes, then end this turn.", ""),
    "discover": ("List local provider candidates.", ""),
    "invite": ("Propose a provider. text is the reason.", "provider text"),
}


def schema(fields):
    props = {}
    for key in fields.split():
        if key in ("id", "version"):
            props[key] = dict(type="integer", minimum=1)
        elif key == "full":
            props[key] = dict(type="boolean")
        else:
            props[key] = dict(type="string", minLength=1, maxLength=8000)
    return dict(type="object", properties=props, required=[k for k in props if k != "full"],
                additionalProperties=False)


def invoke(path, member, name, args):
    if name not in TOOLS or not isinstance(args, dict):
        raise ValueError("Unknown board method")
    props = schema(TOOLS[name][1])["properties"]
    if args.keys() - props.keys():
        raise ValueError("Unexpected arguments")
    for key, spec in props.items():
        value = args.get(key)
        if key == "full":
            if type(args.get(key, False)) is not bool:
                raise ValueError(key)
        elif spec["type"] == "integer":
            if type(value) is not int or not 0 < value < 2**63:
                raise ValueError(key)
        elif not isinstance(value, str) or not value.strip() or len(value) > 8000:
            raise ValueError(key)
    fields = dict(command=name, ack=True, new=False, full=False)
    fields.update(args)
    return board.action(path, member, argparse.Namespace(**fields))


def handle(path, member, msg):
    method = msg.get("method")
    if "id" not in msg:
        return None
    response = dict(jsonrpc="2.0", id=msg["id"])
    if method == "initialize":
        version = msg.get("params", {}).get("protocolVersion")
        if version not in ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25"):
            version = "2025-11-25"
        result = dict(protocolVersion=version, capabilities={"tools": {}},
                      serverInfo=dict(name="room_board", version="1.0"))
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = dict(tools=[dict(name=k, description=d, inputSchema=schema(f))
                             for k, (d, f) in TOOLS.items()])
    elif method == "tools/call":
        params = msg["params"]
        try:
            value = invoke(path, member, params.get("name"), params.get("arguments", {}))
            result = dict(content=[dict(type="text", text=json.dumps(value, ensure_ascii=False))])
        except (ValueError, sqlite3.Error) as exc:
            result = dict(isError=True, content=[dict(type="text", text=str(exc))])
    else:
        return dict(response, error=dict(code=-32601, message="Method not found"))
    return dict(response, result=result)
