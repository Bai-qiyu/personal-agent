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
if '--version' in sys.argv:
    print('mock')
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
    fake.write_text(FAKE)
    fake.chmod(0o700)
    env = dict(os.environ, LOCALAPPDATA=str(tmp), CODEX_BIN=str(fake), AGY_BIN=str(fake), PERSONAL_AGENT_HOME=str(tmp),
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
    menu_env = dict(env, CLAUDE_BIN=str(fake), AGY_BIN=str(tmp/"absent.exe"))
    menu = subprocess.run(cmd+["--menu"], input="1\n协作\n1\n1\n\n3\n\n0\n1\n独立\n1\n0\n/exit\n0\n",
                          encoding="utf-8", capture_output=True, env=menu_env, timeout=45, check=True)
    assert "claude-1" in menu.stdout and "独立" in menu.stdout, menu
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
        dict(type="user", message=dict(content="hello claude")),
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
                 content="<USER_REQUEST>测试问题</USER_REQUEST><ADDITIONAL_METADATA>hidden"),
            dict(type="GENERIC", source="MODEL", content="hidden"),
            dict(type="PLANNER_RESPONSE", source="MODEL", thinking="hidden", content="我的回答")
        ]
        (folder/"transcript.jsonl").write_text("\n".join(map(json.dumps, records)))
    disabled = subprocess.check_output(cmd+["--mcp"], env=env, encoding="utf-8", input="".join(
        json.dumps(dict(id=i, jsonrpc="2.0", method=method, params=dict(name="list_sessions")))+"\n"
        for i, method in enumerate(["tools/list", "tools/call"])))
    listing, denied = map(json.loads, disabled.splitlines())
    assert len(listing["result"]["tools"]) == 5 and denied["result"]["isError"]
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
        assert len(rpc("tools/list")["tools"]) == 8
        assert "old" in call("list_rooms")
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
            exercise("old")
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
