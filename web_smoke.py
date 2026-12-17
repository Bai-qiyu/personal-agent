"""Offline integration test for the packaged browser API."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error

from smoke import FAKE


def test(program, home):
    fake = home/"mock.py"
    fake.write_text(FAKE, encoding="utf8")
    fake.chmod(0o700)
    profile = home/".config/personal-agent/agents.json"
    profile.parent.mkdir(parents=True)
    custom = home/"text agent.py"
    custom.write_text("import sys\ns=sys.stdin.buffer.read().decode('utf8')\n"
                      "assert '共享' in s and 'text test' in s\nprint('custom ok')", encoding="utf8")
    profile.write_text(json.dumps({"local_demo": [sys.executable, str(custom)]}), encoding="utf8")
    buddy = home/"codebuddy.py"
    buddy.write_text("import sys\nassert sys.argv[1:] == ['--version']\nprint('2.191.3')", encoding="utf8")
    buddy.chmod(0o700)
    env = dict(os.environ, WORKBUDDY_BIN=str(buddy), PERSONAL_AGENT_LEGACY_WEB="1", HOME=str(home), USERPROFILE=str(home), PERSONAL_AGENT_AUTO_UPDATE="0", PERSONAL_AGENT_HOME=str(home), PERSONAL_AGENT_NO_BROWSER="1",
               CODEX_BIN=str(fake), AGY_BIN=str(fake), DSH_BIN=str(fake), PYTHONUTF8="1")
    cmd = [sys.executable, str(program)]
    if program.suffix == ".exe":
        cmd = [str(program)]
        env["TEST_EXE"] = str(program)
    child = subprocess.Popen(cmd+["--web"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             encoding="utf8", env=env)
    try:
        child.stdout.readline()
        base, key = child.stdout.readline().strip().split("/#")
        http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        assert b"Personal Agent" in http.open(base, timeout=10).read()

        def call(op, token=key, origin=base, **kwargs):
            body = json.dumps(dict(room="test", op=op, **kwargs)).encode()
            req = urllib.request.Request(base+"/api", data=body, headers={
                "Origin": origin, "X-Session": token, "Content-Type":"application/json"})
            return json.load(http.open(req, timeout=40))

        for args in [dict(token="bad"), dict(origin="http://example.invalid")]:
            try:
                call("rooms", **args)
            except urllib.error.HTTPError as err:
                assert err.code == 403
            else:
                raise AssertionError("Missing local access check")
        spec = call("workbuddy_config")["mcpServers"]["personal-agent"]
        assert spec["args"][-1] == "--mcp" and spec["env"]["PERSONAL_AGENT_HOME"] == str(home.resolve())
        assert call("mcp_config")["mcpServers"]["personal-agent"] == spec
        rows=call("versions")["clients"]
        assert rows[0]["path"]==str(fake) and rows[0]["source"]=="指定路径"
        by_name = {row["provider"]:row for row in rows}
        assert by_name["workbuddy"]["version"] == "2.191.3", rows
        assert by_name["workbuddy"]["path"] == str(buddy)
        assert by_name["local_demo"]["version"] == "未探测"
        call("create", codex=1, agy=1)
        assert "demo" in call("catalog",provider="codex")["choices"]
        call("pin",text="共享")
        call("send",target="all",text="hello")

        def idle():
            for _ in range(240):
                s = call("state")
                if not s["busy"]:
                    return s
                time.sleep(.2)
            raise AssertionError("Still busy")

        s = idle()
        assert {n["body"] for n in s["notes"]} == {"hello","mock answer","ok"}, s
        assert s["pins"][0]["body"] == "共享"
        call("model",member="codex-1",model="demo",effort="low")
        assert len(call("state")["notes"]) == 3
        with sqlite3.connect(home/"rooms/test/board.db") as db:
            assert db.execute("SELECT session FROM members WHERE name='codex-1'").fetchone()[0] == "stub-True"
        db.close()
        call("undo",member="codex-1")
        assert call("state")["members"][0]["model"] == "default"
        call("transfer",source="codex-1",target="agy-1",text="继续")
        assert idle()["notes"][-1]["body"]=="ok"
        call("send", target="codex-1", text="invite now")
        s = idle()
        assert any(n["body"].startswith("[邀请] dsh-1") for n in s["notes"])
        assert len(s["members"]) == 2
        before = s["notes"]
        assert call("add_member", member="dsh-1")["added"]
        assert not call("add_member", member="dsh-1")["added"]
        assert call("state")["notes"]==before
        assert "deepseek-v4-pro" in call("catalog",provider="dsh")["choices"]
        call("model",member="dsh-1",model="deepseek-v4-pro",effort="low")
        call("transfer",source="codex-1",target="dsh-1",text="请继续")
        assert idle()["notes"][-1]["body"]=="dsh first"
        call("send",target="dsh-1",text="继续")
        assert idle()["notes"][-1]["body"]=="dsh resumed"
        assert "excluded-test-event" not in (home/"rooms/test/logs/dsh-1.jsonl").read_text(encoding="utf8")
        clients = call("providers")["providers"]
        assert any(p["provider"] == "local_demo" and p["detected"] for p in clients)
        assert call("add_member", member="local_demo-1")["added"]
        call("send", target="local_demo-1", text="text test")
        assert idle()["notes"][-1]["body"] == "custom ok"
        call("send", target="local_demo-1", text="again")
        assert idle()["notes"][-1]["body"] == "custom ok"
        assert call("state")["members"][-1]["turns"] == 2
        def manage(action, member, target=None):
            return call("manage", action=action, member=member, target=target)

        assert manage("duplicate", "codex-1")["member"] == "codex-2"
        manage("pause", "codex-2")
        assert call("state")["members"][-1]["state"] == "paused"
        for action, target in [("remove", None), ("remove", "codex-1"), ("remove", "codex-2")]:
            try:
                manage(action, "codex-1", target)
            except urllib.error.HTTPError as err:
                assert err.code == 400
            else:
                raise AssertionError("Missing handoff guard")
        manage("resume", "codex-2")
        with sqlite3.connect(home/"rooms/test/board.db") as db:
            db.execute("INSERT INTO tasks(title,status,owner,expires) VALUES('review','running','codex-1',1)")
        db.close()
        manage("remove", "codex-1", "agy-1")
        state = call("state")
        assert state["tasks"][0]["assigned"] == "agy-1"
        assert state["next_members"]["codex"] == "codex-3"
        assert call("add_member", member="codex-3")["added"]
        manage("replace", "codex-2", "agy")
        assert {m["name"]:m["provider"] for m in call("state")["members"]}["codex-2"] == "agy"
        manage("remove", "dsh-1", "agy-1")
        call("policy", allowed=["dsh"], limit=6)
        call("send", target="codex-3", text="hello")
        idle()
        call("send", target="codex-3", text="invite now")
        joined = idle()
        assert joined["members"][-1]["name"] == "dsh-2", (joined["members"],joined["notes"][-2:])
        call("quit")
        assert child.wait(timeout=20)==0
        print("PASS browser API", program.name)
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        test(Path(sys.argv[1] if len(sys.argv)>1 else "main.py").resolve(), Path(tmp))
