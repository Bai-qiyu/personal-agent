"""Offline native wire fixtures. Run against source, zipapp or Windows web executable."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

FAKE = r'''
import json, os, sys, urllib.request
if "--version" in sys.argv:
    print("1.5.31")
    sys.exit()
codex = "app-server" in sys.argv
assert codex or ("acp" in sys.argv and "--sandbox" in sys.argv)
sid = "c" if codex else "a"
def send(**args):
    print(json.dumps(dict(jsonrpc="2.0", **args)), flush=True)
def read():
    return json.loads(input())
def tool(name, **kw):
    packet=dict(id=1,jsonrpc="2.0",method="tools/call",params=dict(name=name,arguments=kw))
    req=urllib.request.Request(url,json.dumps(packet).encode(),headers={"Authorization":auth})
    return json.load(urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=5))["result"]
while True:
    msg=read()
    m=msg["method"]
    p=msg["params"]
    i=msg.get("id")
    if m=="initialize":
        send(id=i,result={"agentCapabilities":{"mcpCapabilities":{"http":True}}})
    elif m=="initialized":
        continue
    elif m in ("thread/start","thread/resume"):
        assert p["sandbox"]=="workspace-write" and p["approvalsReviewer"]=="user"
        url=json.loads(next(x for x in sys.argv if ".url=" in x).split("=",1)[1])
        auth="Bearer "+os.environ["PA_BOARD_TOKEN"]
        send(id=i,result=dict(thread=dict(id=sid)))
    elif m in ("session/new","session/load"):
        m_loaded = m=="session/load"
        server=p["mcpServers"][0]
        url=server["url"]
        auth=server["headers"][0]["value"]
        send(id=i,result=dict(sessionId=sid))
    elif m=="session/set_config_option":
        send(id=i,result={})
    elif m in ("session/prompt","turn/start"):
        assert "--board" not in str(p) and "board.py" not in str(p)
        assert tool("write",member="someone",text="forged")["isError"]
        assert not tool("read").get("isError")
        if codex:
            send(id=i,result=dict(turn=dict(id="t")))
            send(id=0,method="mcpServer/elicitation/request",params=dict(threadId=sid,turnId="t",
                serverName="room_board",mode="form",requestedSchema={},_meta=dict(
                    codex_approval_kind="mcp_tool_call",tool_name="read")))
            assert read()["result"]["action"]=="accept"
            send(id=8,method="mcpServer/elicitation/request",params=dict(threadId=sid,turnId="t",
                serverName="room_board",mode="form",requestedSchema={},_meta=dict(
                    codex_approval_kind="mcp_tool_call",tool_name="write")))
            assert read()["result"]["action"]=="accept"
            task=json.loads(tool("create",text="board test")["content"][0]["text"])
            if task["status"]!="done":
                task=json.loads(tool("claim",id=task["id"])["content"][0]["text"])
                assert not tool("done",id=task["id"],version=task["version"],text="ok").get("isError")
            send(id=9,method="item/commandExecution/requestApproval",params=dict(
                threadId=sid,turnId="t",command="echo test",availableDecisions=["accept","decline"]))
            assert read()==dict(jsonrpc="2.0",id=9,result=dict(decision="accept"))
            send(method="item/completed",params=dict(threadId=sid,item=dict(type="agentMessage",text="allowed")))
            send(method="turn/completed",params=dict(threadId=sid,turn=dict(id="t",status="completed")))
        else:
            send(id=9,method="session/request_permission",params=dict(sessionId=sid,
                toolCall=dict(title="shell",name="run_command",rawInput=dict(CommandLine="echo test")),
                options=[dict(kind="allow_once",optionId="one"),dict(kind="reject_once",optionId="no"),
                         dict(kind="allow_always",optionId="forever")]))
            approved = not m_loaded
            assert read()["result"]["outcome"]==dict(outcome="selected",optionId="one" if approved else "no")
            send(method="session/update",params=dict(sessionId=sid,update=dict(
                sessionUpdate="agent_message_chunk",content=dict(text="auto" if approved else "denied"))))
            send(id=i,result=dict(stopReason="end_turn"))
        break
'''


def test(program, home):
    fake = home / "fake.py"
    fake.write_text(FAKE)
    env = dict(os.environ, PERSONAL_AGENT_HOME=str(home), PERSONAL_AGENT_NO_BROWSER="1",
               HOME=str(home), USERPROFILE=str(home), PERSONAL_AGENT_AUTO_UPDATE="0",
               AGY_BIN=str(fake), CODEX_BIN=str(fake), PERSONAL_AGENT_LEGACY_WEB="0")
    cmd = [str(program)] if program.suffix == ".exe" else [sys.executable, str(program)]
    child = subprocess.Popen(cmd + ["--web"], env=env, stdout=subprocess.PIPE, encoding="utf8")
    try:
        child.stdout.readline()
        base, token = child.stdout.readline().strip().split("/#")
        http = urllib.request.build_opener(urllib.request.ProxyHandler({}))

        def api(op, **kw):
            req = urllib.request.Request(base+"/api", json.dumps(dict(room="demo", op=op, **kw)).encode(),
                                         headers={"Origin":base, "X-Session":token})
            return json.load(http.open(req, timeout=15))

        def until(predicate):
            for _ in range(180):
                s = api("state")
                if predicate(s):
                    return s
                time.sleep(.1)
            raise AssertionError(s)

        def decide(a, choice, stale=False):
            try:
                api("decide", member=a["member"], id=a["id"], choice=choice)
                assert not stale
            except urllib.error.HTTPError as e:
                assert stale and e.code == 400

        api("create", codex=1, agy=1)
        assert api("state")["approval_mode"]=="trusted"
        api("send", text="trusted", target="agy-1")
        assert until(lambda x:not x["busy"])["notes"][-1]["body"]=="auto"
        api("approval_mode", mode="ask")
        api("send", text="run", target="all")
        s = until(lambda x: len(x["approvals"]) == 2)
        assert all(m["state"] == "approval" for m in s["members"])
        c, a = sorted(s["approvals"], key=lambda x:x["member"], reverse=True)
        decide(c, "本次调用允许常规看板操作")
        decide(c, "允许一次", stale=True)
        assert "始终允许" in a["options"]
        decide(a, "forever", stale=True)
        decide(a, "拒绝")
        s = until(lambda x: any(n["body"]=="denied" for n in x["notes"]))
        assert s["busy"]
        c = until(lambda x: len(x["approvals"])==1)["approvals"][0]
        assert c["options"] == ["允许一次","拒绝"]
        decide(c, "允许一次")
        s = until(lambda x:not x["busy"])
        assert s["tasks"][0]["status"]=="done" and s["notes"][-1]["body"]=="allowed", s
        api("send", text="resume", target="codex-1")
        a = until(lambda x:x["approvals"])["approvals"][0]
        api("stop")
        decide(a, "允许一次", stale=True)
        assert not api("state")["approvals"]
        api("approval_mode", mode="board")
        api("send", text="board only", target="codex-1")
        command = until(lambda x:x["approvals"])["approvals"][0]
        assert command["method"]=="item/commandExecution/requestApproval"
        decide(command, "允许一次")
        until(lambda x:not x["busy"])
        api("approval_mode", mode="trusted")
        api("send", text="trusted", target="codex-1")
        assert until(lambda x:not x["busy"])["notes"][-1]["body"]=="allowed"
        api("quit")
        assert child.wait(timeout=10)==0
        print("PASS native web approvals", program.name)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        test(Path(sys.argv[1] if len(sys.argv)>1 else "main.py").resolve(), Path(d))
