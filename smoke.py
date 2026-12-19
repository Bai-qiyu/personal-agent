"""Offline release check. Only the temporary fake CLI is invoked."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from contextlib import closing

FAKE = """#!/usr/bin/env python3
import json, os, subprocess, sys, time
if "--strict-mcp-config" in sys.argv:
    assert sys.argv[1:] == ["-p", "--output-format", "text", "--strict-mcp-config", "--tools", ""]
    text=sys.stdin.buffer.read().decode("utf8")
    assert "workbuddy-1" in text and "讨论" in text and "共享约定" in text
    print("腾讯回复")
    sys.exit()
if '--version' in sys.argv:
    print('mock')
    sys.exit()
if "headless" in sys.argv:
    msg=sys.stdin.buffer.read().decode("utf-8")
    assert "共享" in msg
    assert "--permission-mode" in sys.argv and "workspace-write" in sys.argv
    with open(sys.argv[sys.argv.index("--patch")+1],encoding="utf-8") as f:
        cfg=json.load(f)[-1]["config"]
    assert cfg==dict(provider="deepseek-account",model="deepseek-v4-pro",reasoningEffort="low")
    resume="--session-id" in sys.argv
    if resume:
        assert sys.argv[sys.argv.index("--session-id")+1]=="session-dsh"
    print(json.dumps(dict(type="session",sessionId="session-dsh")))
    print(json.dumps(dict(type="thinking",text="excluded-test-event")))
    print(json.dumps(dict(type="final",sessionId="session-dsh",reason=dict(kind="completed"),
                          text="dsh resumed" if resume else "dsh first")))
    sys.exit()
if 'app-server' in sys.argv:
    assert json.loads(input())['method'] == 'initialize'
    print(json.dumps(dict(id=1, result={})), flush=True)
    input()
    if json.loads(input())['method'] == 'model/list':
        print(json.dumps(dict(id=2,result=dict(data=[dict(id="demo")]))),flush=True)
        sys.exit()
    print(json.dumps(dict(id=2,result=dict(rateLimits=dict(primary=dict(usedPercent=17,windowDurationMins=300))))),flush=True)
    sys.exit()
if '/usage' in sys.argv:
    print('Gemini\tWeekly\t62%\t2027-01-01T00:00:00Z')
    sys.exit()
if 'mcp' in sys.argv:
    assert sys.argv[1:5] == ['mcp', 'add', 'personal-agent', '--']
    assert sys.argv[-2:] == ['--mcp', '--with-sessions']
    assert os.environ['HTTPS_PROXY'] == os.environ['EXPECTED_PROXY']
    print('registered')
    sys.exit()
claude = 'json' in sys.argv and '-p' in sys.argv
codex = 'exec' in sys.argv
sid = 'stub-' + str(codex)
if os.environ.get("SIMULATE_LOGIN"):
    print("Authentication required. Please visit the URL to log in:", file=sys.stderr, flush=True)
    time.sleep(60)
board = [os.environ["TEST_EXE"], "--board"] if os.environ.get("TEST_EXE") else [sys.executable, "board.py"]
read = subprocess.check_output(board + ["read", "--ack"])
notes = json.loads(read)['notes']
if codex and notes and notes[-1]["body"] == "invite now":
    discovery = json.loads(subprocess.check_output(board + ["discover"]))
    assert "dsh" in discovery["available"]
    result = json.loads(subprocess.check_output(board + ["invite", "dsh", "review"]))
    assert not result["added"]
if os.environ.get("CHECK_TEAM"):
    assert "公开决策" in " ".join(sys.argv)
    if codex:
        assert sys.argv[sys.argv.index("--model")+1] == {"codex-1":"demo-a","codex-2":"demo-b"}[os.path.basename(os.getcwd())]
    elif "--conversation" in sys.argv:
        assert "接力验证" in " ".join(sys.argv) and "mock answer" in " ".join(sys.argv)
first = any(n['body'] == 'hello' for n in notes)
if claude:
    assert first or ('--resume' in sys.argv and 'stub-claude' in sys.argv)
    print(json.dumps(dict(type="result", subtype="success", session_id="stub-claude",
                          result="claude answer", is_error=False)))
elif codex:
    assert first or ('resume' in sys.argv and sid in sys.argv)
    print(json.dumps(dict(type='thread.started',thread_id=sid)))
    print(json.dumps(dict(type='item.completed',item=dict(type='agent_message',text='mock answer'))))
    print(json.dumps(dict(type='turn.completed')))
else:
    print(json.dumps(dict(event='result',result=dict(status='SUCCESS',conversation_id=sid,response='ok'))))
"""


def check(tmp, program):
    fake = tmp / "fake.py"
    fake.write_text(FAKE, encoding="utf-8")
    fake.chmod(0o700)
    env = dict(os.environ, DSH_BIN=str(tmp/"absent.exe"), PERSONAL_AGENT_AUTO_UPDATE="0", LOCALAPPDATA=str(tmp), WORKBUDDY_BIN=str(fake), CODEX_BIN=str(fake), AGY_BIN=str(fake), PERSONAL_AGENT_HOME=str(tmp),
               PYTHONUTF8="1", USERPROFILE=str(tmp), HOME=str(tmp))
    cmd = [sys.executable, str(program)]
    if program.suffix.lower() == ".exe":
        cmd = [str(program)]
        env["TEST_EXE"] = str(program)
    # Simulate a GUI host which starts MCP without the terminal's proxy.
    clean = {k: v for k, v in env.items() if not k.upper().endswith("_PROXY")}
    proxy = "http://localhost:8123"
    bad = subprocess.run(cmd + ["--save-proxy"], env=dict(clean, HTTPS_PROXY="http://user:pw@localhost:8123"),
                         capture_output=True, timeout=30)
    assert bad.returncode and not (tmp/".proxy.json").exists()
    subprocess.run(cmd + ["--save-proxy"], env=dict(clean, HTTPS_PROXY=proxy), check=True, timeout=30)
    for configured in (None, "http://localhost:9000"):
        gui = dict(clean, EXPECTED_PROXY=configured or proxy)
        if configured:
            gui["HTTPS_PROXY"] = configured
        registered = subprocess.check_output(cmd + ["--register", "codex", "--with-sessions"],
                                             env=gui, timeout=30)
        assert b"registered" in registered
    failed = subprocess.run(cmd + ["--room", "login", "--codex", "0"], cwd=tmp, input="login\n",
                            encoding="utf-8", capture_output=True, timeout=20, env=dict(env, SIMULATE_LOGIN="1"))
    assert failed.returncode == 1 and "agy login --status" in failed.stdout, failed

    for message in ("hello", "@codex-1 follow up"):
        subprocess.run(cmd + ["--room", "test"],
                       cwd=tmp, env=env, input=message+"\n", encoding="utf-8", check=True, timeout=45)
    room = tmp / "rooms/test"
    with closing(sqlite3.connect(room / "board.db")) as db:
        assert dict(db.execute("SELECT name,turns FROM members")) == {"codex-1": 2, "agy-1": 1}
        assert db.execute("SELECT count(*) FROM notes WHERE target='user'").fetchone()[0] == 3
    assert "mock answer" in (room / "board.md").read_text(encoding="utf-8")
    for msg in ("/model codex-1 demo-a low\n/model codex-2 demo-b high\n/remember 公开决策\nhello",
                "/handoff codex-1 agy-1 接力验证"):
        # The initial message addresses Codex members and AGY. Check the excerpt only on transfer.
        run_env = dict(env, CHECK_TEAM="1")
        result = subprocess.run(cmd+["--room","pool","--codex","2"], input=msg+"\n",
                                encoding="utf-8", capture_output=True, env=run_env, timeout=60)
        assert result.returncode == 0, result
    with closing(sqlite3.connect(tmp/"rooms/pool/board.db")) as db:
        assert dict(db.execute("SELECT name,turns FROM members")) == {"codex-1":1,"codex-2":1,"agy-1":2}
        assert db.execute("SELECT count(*) FROM pins").fetchone()[0] == 1
    menu_env = dict(env, CLAUDE_BIN=str(fake), AGY_BIN=str(tmp/"absent.exe"))
    # Installed optional clients would add prompts to the scripted menu.
    for extra in ("gemini", "opencode", "copilot", "workbuddy"):
        menu_env[extra.upper() + "_BIN"] = str(tmp/"absent.exe")
    menu = subprocess.run(cmd+["--menu"], input="1\n协作\n1\n1\n\n3\n\n0\n1\n独立\n1\n0\n/exit\n0\n",
                          encoding="utf-8", capture_output=True, env=menu_env, timeout=45, check=True)
    assert "claude-1" in menu.stdout and "独立" in menu.stdout, menu
    # Give the single-member room a unique mtime even on coarse file systems.
    latest = max(f.stat().st_mtime for f in (tmp/"rooms").glob("*/board.db")) + 2
    os.utime(tmp/"rooms/独立/board.db", (latest, latest))
    shortcuts = subprocess.run(cmd+["--menu"],
        input="/usage\n8\n共享约定\n/exit\n7\n1\n2\n4\n/exit\n9\n/exit\n\n/\n/memory\n/exit\n0\n",
        encoding="utf-8", capture_output=True, env=env, timeout=65, check=True)
    for expected in ("83%", "62%", "共享约定", "demo", "跨成员交接至少需两位成员", "/handoff 交接"):
        assert expected in shortcuts.stdout, shortcuts
    with closing(sqlite3.connect(tmp/"rooms/独立/board.db")) as db:
        assert not db.execute("SELECT sum(turns) FROM members").fetchone()[0]
    for message in ("hello", "@claude-1 continue"):
        subprocess.run(cmd+["--room", "协作"], input=message+"\n", encoding="utf-8",
                       env=menu_env, timeout=45, check=True)
    with closing(sqlite3.connect(tmp/"rooms/协作/board.db")) as db:
        assert dict(db.execute("SELECT name,turns FROM members")) == {"codex-1": 1, "claude-1": 2}
        assert db.execute("SELECT count(*) FROM notes WHERE body='claude answer'").fetchone()[0] == 2
    with closing(sqlite3.connect(tmp/"rooms/独立/board.db")) as db:
        assert db.execute("SELECT count(*) FROM notes").fetchone()[0] == 0
    print("PASS", program.name)
    integration(tmp, program, env, cmd)


def integration(tmp, program, env, cmd):
    import time
    sid = "01234567-89ab-cdef-0123-456789abcdef"
    logs = tmp / "history with spaces" / "sessions"
    logs.mkdir(parents=True)
    events = [
        dict(type="session_meta", payload=dict(cwd="/projects/demo/src", other="hidden")),
        dict(type="event_msg", payload=dict(type="user_message", message="question")),
        dict(type="event_msg", payload=dict(type="agent_message", phase="commentary", message="hidden")),
        dict(type="response_item", payload=dict(type="reasoning", message="hidden")),
        dict(type="event_msg", payload=dict(type="agent_message", phase="final_answer", message="answer")),
        dict(event="result", result=dict(response="agy result")),
    ]
    (logs / f"rollout-test-{sid}.jsonl").write_text("\n".join(map(json.dumps, events)))
    env["CODEX_HOME"] = str(logs.parent)
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(32768)
        if ctypes.windll.kernel32.GetShortPathNameW(str(logs.parent), buf, len(buf)):
            env["CODEX_HOME"] = buf.value
    for _ in range(2):
        subprocess.run(cmd + ["--room", "old", "--import-history", "codex:"+sid],
                       env=env, check=True, stdout=subprocess.DEVNULL, timeout=30)
    file, = (tmp/"rooms/old/workspace/shared").glob("history-*")
    data = file.read_text(encoding="utf-8")
    assert "hidden" not in data and all(x in data for x in ("question", "answer"))
    env.update(HOME=str(tmp), CLAUDE_CONFIG_DIR=str(tmp/".claude"))
    claude = tmp/".claude/projects/sample"
    claude.mkdir(parents=True)
    records = [
        dict(type="user", cwd="/projects/demo", message=dict(content="hello claude")),
        dict(type="user", isMeta=True, message=dict(content="hidden")),
        dict(type="assistant", message=dict(content=[
            dict(type="thinking", text="hidden"), dict(type="text", text="visible reply"),
            dict(type="tool_use", text="hidden")])),
        dict(type="user", message=dict(content=[dict(type="tool_result", content="hidden")]))
    ]
    (claude/f"{sid}.jsonl").write_text("\n".join(map(json.dumps, records)))
    try:
        (claude/("f"+sid[1:]+".jsonl")).symlink_to(claude/f"{sid}.jsonl")
    except OSError:
        if os.name != "nt":
            raise
    for vendor in ("antigravity-cli", "antigravity"):
        folder = tmp/".gemini"/vendor/"brain"/sid/".system_generated/logs"
        folder.mkdir(parents=True)
        records = [
            dict(type="USER_INPUT", source="USER_EXPLICIT",
                 content="<USER_REQUEST>测试问题 /projects/demo/main.py</USER_REQUEST><ADDITIONAL_METADATA>hidden"),
            dict(type="GENERIC", source="MODEL", content="hidden"),
            dict(type="PLANNER_RESPONSE", source="MODEL", thinking="hidden", content="我的回答")
        ]
        (folder/"transcript.jsonl").write_text("\n".join(map(json.dumps, records)))
    profile = tmp/".config/personal-agent/agents.json"
    profile.parent.mkdir(parents=True, exist_ok=True)
    profile.write_text(json.dumps({"local_review": [sys.executable, "-V"]}))
    setup = json.loads(subprocess.check_output(cmd+["--register", "doubao"], env=env, timeout=30))
    assert (Path(setup["folder"])/"skills/personal-agent/SKILL.md").is_file()
    cfg = json.loads(subprocess.check_output(cmd+["--register", "generic"], env=env, timeout=30))
    spec = cfg["mcpServers"]["personal-agent"]
    assert spec["args"][-1] == "--mcp" and spec["env"]["PERSONAL_AGENT_HOME"] == str(tmp.resolve())
    disabled = subprocess.check_output([spec["command"], *spec["args"]], env=env, encoding="utf-8", input="".join(
        json.dumps(dict(id=i, jsonrpc="2.0", method=method, params=dict(name="list_sessions")))+"\n"
        for i, method in enumerate(["tools/list", "tools/call"])))
    listing, denied = map(json.loads, disabled.splitlines())
    assert len(listing["result"]["tools"]) == 12 and denied["result"]["isError"]
    for tool in ("read_session", "get_handoff", "list_project_sessions"):
        req = dict(id=1,jsonrpc="2.0",method="tools/call",params=dict(name=tool,
            arguments={"project":"/projects/demo"} if tool=="list_project_sessions" else {"session":"codex:"+sid}))
        reply = subprocess.check_output(cmd+["--mcp"],env=env,input=json.dumps(req)+"\n",encoding="utf8",timeout=30)
        assert json.loads(reply)["result"]["isError"]
    with subprocess.Popen(cmd + ["--mcp", "--with-sessions"], env=env, encoding="utf-8",
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as server:
        def rpc(method, **params):
            print(json.dumps(dict(id=1, jsonrpc="2.0", method=method, params=params)),
                  file=server.stdin, flush=True)
            return json.loads(server.stdout.readline())["result"]

        def call(name, fail=False, **args):
            result = rpc("tools/call", name=name, arguments=args)
            assert result["isError"] == fail, result
            if not fail:
                return json.loads(result["content"][0]["text"])

        assert rpc("initialize", protocolVersion="2025-06-18")["protocolVersion"] == "2025-06-18"
        print('{"jsonrpc":"2.0","method":"notifications/initialized"}', file=server.stdin)
        assert len(rpc("tools/list")["tools"]) == 18
        found = call("list_project_sessions", project="/projects/demo")["sessions"]
        assert {r["session"].split(":")[0]: r["match"] for r in found} == {
            "codex":"cwd","claude":"cwd","agy":"path_mention","agy-ide":"path_mention"}
        assert not call("list_project_sessions", project="/projects/dem")["sessions"]
        call("list_project_sessions", project=".", fail=True)
        for tool in ("read_session","get_handoff"):
            call(tool, session="/etc/passwd", fail=True)
            call(tool, session="codex:../x", fail=True)
        for provider in ("agy", "agy-ide", "claude", "codex"):
            key = provider+":"+sid
            first = call("read_session", session=key, limit=1)
            assert first["next_offset"] == 1 and first["messages"][0]["role"] == "user"
            second = call("read_session", session=key, offset=1)
            assert second["next_offset"] is None and second["messages"][0]["role"] == "assistant"
            brief = call("get_handoff", session=key)
            assert brief["message_count"] == 2 and brief["latest_reply"] == 1
            assert not brief["unanswered"] and "hidden" not in str((first, second, brief))
        call("read_session", session="codex:"+sid, limit=5, fail=True)
        long_id = "a"+sid[1:]
        path = logs/f"rollout-long-{long_id}.jsonl"
        long_text = "试"*12345
        entries = [dict(type="event_msg", payload=dict(type="user_message", message=str(n))) for n in range(8)]
        entries[-1]["payload"]["message"] = long_text
        path.write_text("\n".join(map(json.dumps,entries))+'\n{"partial":',encoding="utf8")
        key = "codex:"+long_id
        brief = call("get_handoff", session=key)
        assert brief["unanswered"] and brief["omitted"] == 1 and brief["excerpts"][-1]["truncated"]
        page1 = call("read_session", session=key, offset=brief["excerpts"][-1]["offset"])
        page2 = call("read_session", session=key, offset=page1["next_offset"])
        assert "".join(i["text"] for i in page1["messages"]+page2["messages"]) == long_text
        assert page2["next_offset"] is None
        path.unlink()
        assert "old" in call("list_rooms")
        assert call("create_room", room="custom", codex=0, agy=0, local_review=1)["members"] == ["local_review-1"]
        call("create_room", room="invalid", codex=0, agy=0, local_unknown=1, fail=True)
        created=call("create_room",room="dsh-only",codex=0,agy=0,dsh=1)
        assert created["members"]==["dsh-1"]
        detected = {p["provider"] for p in call("list_providers")["providers"] if p["detected"]}
        assert {"codex", "agy", "workbuddy"} <= detected
        created = call("create_room", room="buddy", codex=0, agy=0, workbuddy=1)
        assert created["members"] == ["workbuddy-1"]
        call("room_memory", room="buddy", text="共享约定")
        nid = call("send_message", room="buddy", target="workbuddy-1", text="讨论")["note_id"]
        for _ in range(400):
            page = call("read_messages", room="buddy", after=nid)
            if page["messages"]:
                break
            time.sleep(.05)
        assert page["messages"] and page["messages"][0]["body"] == "腾讯回复", page
        for invalid in ("codex-2", "unknown-1", "../codex-1", "local_missing-1"):
            call("add_member", room="dsh-only", member=invalid, fail=True)
        for slot in range(1, 6):
            args = dict(room="dsh-only", member="codex-"+str(slot))
            assert call("add_member", **args)["added"]
            assert not call("add_member", **args)["added"]
        call("add_member", room="dsh-only", member="agy-1", fail=True)
        page = call("read_messages", room="dsh-only")
        assert not page["messages"] and len(page["members"]) == 6
        assert not any(m["turns"] for m in page["members"])
        call("manage_member",room="dsh-only",action="remove",member="codex-1",fail=True)
        call("manage_member",room="dsh-only",action="remove",member="codex-1",target="codex-2")
        assert call("read_messages",room="dsh-only")["next_members"]["codex"]=="codex-6"
        sample = call("room_quota", room="old")["report"]
        assert "83%" in sample and "62%" in sample, sample
        assert not call("room_memory", room="old")["memory"]
        assert call("room_memory", room="old", text="pin")["memory"][0]["body"] == "pin"
        call("room_memory", room="old", text="bad", remove=1, fail=True)
        assert not call("room_memory", room="old", remove=1)["memory"]
        call("set_member_model",room="old",member="codex-1",model="--invalid",fail=True)
        call("handoff",room="old",source="agy-1",target="agy-1",text="bad",fail=True)
        assert call("set_member_model",room="pool",member="codex-2",model="new")["model"] == "new"
        old = call("read_messages", room="old")
        assert len(old["messages"]) == 1 and not any(m["turns"] for m in old["members"])
        assert len(call("list_sessions")["sessions"]) == 4
        assert not call("search_sessions", query="hidden")["sessions"]
        assert not call("list_sessions", offset=50)["sessions"]
        call("list_sessions", provider="bad", fail=True)
        call("import_session", room="old", session="/etc/passwd", fail=True)
        call("import_session", room="old", session="claude:../test", fail=True)
        for vendor, term in (("claude", "CLAUDE"), ("agy", "测试问题"), ("agy-ide", "测试问题")):
            page = call("search_sessions", provider=vendor, query=term)
            entry, = page["sessions"]
            assert set(entry) == {"session", "updated"} and entry["session"] == vendor+":"+sid
            result = call("import_session", room="old", session=entry["session"])
            body = Path(result["file"]).read_text(encoding="utf-8")
            assert "hidden" not in body and ("visible reply" if vendor == "claude" else "我的回答") in body
            assert not call("import_session", room="old", session=entry["session"])["added"]
        assert not any(m["turns"] for m in call("read_messages", room="old")["members"])
        for invalid in ("../bad", "NUL", "foo.", "LPT1.txt"):
            call("create_room", room=invalid, fail=True)
        call("create_room", room="中文测试", agy=0)
        assert "中文测试" in call("list_rooms")
        call("create_room", room="demo", codex=0)
        call("import_history", room="demo", path="/etc/passwd", fail=True)
        assert call("import_history", room="demo", text="sample")["added"]
        call("send_message", room="demo", text="bad", target="codex-1", fail=True)

        def exercise(room):
            note = call("send_message", room=room, target="agy-1", text="/exit")["note_id"]
            for _ in range(400):
                page = call("read_messages", room=room, after=note)
                if page["messages"]:
                    assert page["messages"][0]["body"] == "ok", page
                    return
                time.sleep(.05)
            raise AssertionError("missing reply")

        with subprocess.Popen(cmd + ["--room", "old"], env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, encoding="utf-8") as terminal:
            assert "old" in terminal.stdout.readline()
            busy = subprocess.run(cmd + ["--room", "old"], env=env, input="", encoding="utf-8",
                                  capture_output=True, timeout=30)
            assert busy.returncode and "房间已在" in busy.stderr, busy
            call("add_member", room="old", member="agy-2", fail=True)
            exercise("old")
            time.sleep(.5)
            nid = call("handoff",room="old",source="codex-1",target="agy-1",text="review")["note_id"]
            for _ in range(400):
                page = call("read_messages",room="old",after=nid)
                if page["messages"]:
                    assert page["messages"][0]["body"] == "ok", page
                    break
                time.sleep(.05)
            else:
                raise AssertionError("missing handoff reply")
            terminal.communicate("/exit\n", timeout=5)
        exercise("demo")
        server.stdin.close()
        assert server.wait(timeout=5) == 0
    for _ in range(200):
        from runtime import ownership
        with ownership(tmp/"rooms/demo") as free:
            if free:
                break
        time.sleep(.05)
    assert free
    print("PASS MCP + import", program.name)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        check(Path(folder), Path(sys.argv[1] if len(sys.argv)>1 else "main.py").resolve())
