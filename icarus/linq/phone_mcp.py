"""One connection and at most one scoped call per confirmed text preview."""
import asyncio
import hashlib
import json
import re
import sys
from pathlib import Path

if not (Path(__file__).parent/"connectors.py").exists():
    sys.path.append(str(Path(__file__).resolve().parents[1]))
import connectors

# Independent of server annotations and tool descriptions. Never accept SQL,
# scripts, URLs, model-selected arguments or a caller-selected executable here.
_READS = {"codex:redash":{"list_data_sources"}, "claude:sentry":{"list_organizations"}}


def inventory():
    names=[]
    for line in connectors.inventory():
        key=line.split("  ")[0]
        if re.fullmatch(r"[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+",key):
            names.append(key + ("" if re.search(r" [a-f0-9]{12}$",line) else " (host only or unavailable)"))
    return ", ".join(names) or "No direct connectors found."


def propose(task):
    parts=task.split()
    if len(parts)!=2 or not re.fullmatch(r"[a-zA-Z0-9_.-]+:[a-zA-Z0-9_.-]+",parts[0]):
        return None
    name,tool=parts
    if tool!="tools" and tool not in _READS.get(name,()):
        return None
    plan=connectors._select(name)
    display=plan.display
    if not re.fullmatch(r"[a-zA-Z0-9 ._-]{1,100}",display): raise ValueError("Invalid destination")
    label="list tool names only" if tool=="tools" else "call "+tool+" with no arguments and keep records on Mac"
    return (dict(name=name,tool=tool,pin=_pin(plan)),
            f"Connect once to {name} ({display}, {plan.fingerprint}) and {label}.")


def _pin(plan):
    return hashlib.sha256(json.dumps([plan.name,plan.fingerprint,plan.target,plan.args,plan.env],
                                       sort_keys=True).encode()).hexdigest()


async def _run(locker,spec,cancelled):
    import jsonschema
    name,tool=spec["name"],spec["tool"]
    plan=connectors._select(name)
    if (_pin(plan)!=spec["pin"] or cancelled() or
            (tool!="tools" and tool not in _READS.get(name,()))):
        raise ValueError("Connector changed")
    with connectors._quiet():
        async with asyncio.timeout(50), connectors._streams(plan) as streams, connectors.ClientSession(*streams) as session:
            await session.initialize()
            tools=await connectors._catalog(session)
            if cancelled(): raise ValueError("Stopped")
            if tool=="tools":
                eligible=sorted(set(_READS.get(name,())) & set(tools))
                return (f"Connected. {len(tools)} eligible tools. Read actions available by text: "
                        +(", ".join(eligible) or "none. Other tools require Mac supervision."))
            if tool not in tools or not jsonschema.Draft202012Validator(tools[tool]["parameters"]).is_valid({}):
                return "Tool absent or needs additional parameters. Nothing run."
            if cancelled(): raise ValueError("Stopped")
            result=await session.call_tool(tool,{})
            if result.isError: return "Connector declined the request."
            text="\n".join(part.text for part in result.content if part.type=="text")
            if not text or len(text)>26000 or cancelled(): return "No compact text report available."
            key=locker.put("report",dict(kind="connector",body=text))
            return "Read completed. Private report on Mac "+key+"."


def execute(locker,spec,cancelled):
    try:
        return asyncio.run(_run(locker,spec,cancelled))
    except Exception:
        return "Connector unavailable. Check sign-in, network and local server configuration on the Mac."
