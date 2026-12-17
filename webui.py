"""Local browser client. Room scheduling and storage belong to main and board."""
import argparse
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import threading
import time
import webbrowser

import board
import member_mcp
import runtime
import subscriptions
import releases
import transcripts


class Workspace:
    def __init__(self, app):
        self.app = app
        self.root = app.HOME / "rooms"
        self.lock = threading.RLock()
        self.jobs = {}
        self.board_url = None
        self.modes = {}
        self.last_visit = time.monotonic()
        self.closing = threading.Event()

    def check(self, name):
        if not isinstance(name, str) or not runtime.valid_room(name):
            raise ValueError("房间名称仅支持文字、数字、下划线、短横线和非首位点号")
        path = self.root / name
        if self.root.is_symlink() or path.is_symlink() or (path/"board.db").is_symlink():
            raise ValueError("房间路径异常")
        return path

    def turns(self, name):
        if name in self.jobs:
            for turn in self.jobs[name][1].active.values():
                if hasattr(turn, "approvals") and turn.proc.poll() is None:
                    yield turn

    def mcp(self, auth, message):
        with self.lock:
            for name in self.jobs:
                for turn in self.turns(name):
                    if secrets.compare_digest(auth, ("Bearer " + turn.token).encode()):
                        return member_mcp.handle(self.check(name), turn.name, message)
        raise PermissionError("Inactive member")

    def snapshot(self, path, after):
        approvals = [a for t in self.turns(path.name) for a in t.approvals()]
        with board.database(path, False) as db:
            config = json.loads(db.execute("SELECT config FROM room").fetchone()[0])
            stats = {r[0]: json.loads(r[1]) for r in db.execute("SELECT name,stats FROM usage")}
            team = board.roster(db, config)
            members = []
            for m in db.execute("SELECT name,state,turns FROM members ORDER BY rowid"):
                name = m["name"]
                if any(a["member"] == name for a in approvals):
                    m = dict(m, state="approval")
                s = stats.get(name, {})
                members.append(dict(m, provider=team[name], model=s.get("model") or "default", effort=s.get("effort") or "default",
                                    undo=name in config.get("previous", {}), seconds=s.get("active_seconds",0),
                                    tokens=s.get("input_tokens",0)+s.get("output_tokens",0)))
            notes = [dict(r) for r in db.execute("SELECT * FROM notes WHERE id>? ORDER BY id LIMIT 200", (after,))]
            tasks = [dict(r) for r in db.execute("SELECT * FROM tasks ORDER BY id DESC")]
            invitations = {}
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='invitations'").fetchone():
                invitations = {r[0]: r[1] for r in db.execute("SELECT note,status FROM invitations")}
            slots = {p: board.next_name(config, p) for p in set(config.get("serials", {})) | set(team.values())}
            return dict(approval_mode=self.modes.get(path.name, "trusted") if self.board_url else None,
                        approvals=approvals, members=members, notes=notes, pins=board.memory(db), tasks=tasks, next_members=slots,
                        invitations=invitations, auto=config.get("auto", {}),
                        busy=path.name in self.jobs or any(m["state"]=="running" for m in members))

    def call(self, data):
        self.last_visit = time.monotonic()
        op = data["op"]
        name = data.get("room", "")
        if op in ("versions", "update"):
            if op == "update":
                releases.refresh(force=True)
            return {"clients": releases.info(force=op == "update")}
        if op == "login_status":
            return self.app.providers.login_status(data["provider"])
        if op in ("workbuddy_config", "mcp_config"):
            return self.app.mcp_config()
        if op == "providers":
            return self.app.providers.available()
        if op == "catalog":
            if data["provider"] not in self.app.PROVIDERS:
                raise ValueError("未知 CLI")
            return subscriptions.catalog(data["provider"])
        if op == "quota":
            clients = dict.fromkeys(self.app.PROVIDERS)
            clients.update(dict.fromkeys(self.app.providers.discovered()))
            return {"report": subscriptions.report({p:p for p in clients})}
        with self.lock:
            if self.closing.is_set():
                raise ValueError("服务正在退出")
            if op == "rooms":
                releases.refresh()
                paths = [p for p in self.root.glob("*") if runtime.valid_room(p.name) and not p.is_symlink()
                         and (p/"board.db").is_file() and not (p/"board.db").is_symlink()]
                paths.sort(key=lambda p: (p/"board.db").stat().st_mtime, reverse=True)
                return dict(rooms=[p.name for p in paths], version=self.app.VERSION, active=list(self.jobs),
                            pending={n: sum(len(t.approvals()) for t in self.turns(n)) for n in self.jobs})
            path = self.check(name)
            if op == "create":
                if path.exists():
                    raise ValueError("房间已存在")
                counts = {p: data.get(p,0) for p in self.app.PROVIDERS}
                for key, value in data.items():
                    if (key in self.app.providers.TEXT or self.app.providers.LOCAL.fullmatch(key)) and value:
                        self.app.providers.local_command(key)
                        counts[key] = value
                if not all(type(n) is int and 0<=n<=6 for n in counts.values()) or not 1<=sum(counts.values())<=6:
                    raise ValueError("请选择 1–6 位成员")
                with self.app.open_room(argparse.Namespace(room=name, **counts)) as args:
                    self.app.Room(*args, interactive=True)
                return {}
            if not (path/"board.db").is_file():
                raise ValueError("找不到房间")
            if op == "add_member" and name in self.jobs:
                raise ValueError("请在房间空闲时添加成员")
            if op == "state":
                return self.snapshot(path, int(data.get("after",0)))
            if op == "approval_mode":
                mode = data["mode"]
                if name in self.jobs or not self.board_url or mode not in ("ask", "board", "trusted"):
                    raise ValueError("请在房间空闲时选择有效审批模式")
                self.modes[name] = mode
                return {}
            if op == "decide":
                for turn in self.turns(name):
                    if turn.name == data["member"]:
                        turn.decide(data["id"], data["choice"])
                        return {}
                raise ValueError("审批已结束")
            if op == "folder":
                if runtime.WINDOWS:
                    os.startfile(path)
                return {"path": str(path)}
            text = data.get("text","").strip()
            if op in ("send","transfer","pin","import") and not text:
                raise ValueError("请输入内容")
            if op == "stop" and name not in self.jobs:
                raise ValueError("请在启动任务的终端停止")
            stack = ExitStack()
            if name in self.jobs:
                stack, room = self.jobs[name]
            else:
                args = stack.enter_context(self.app.open_room(argparse.Namespace(room=name)))
                try:
                    room = self.app.Room(*args, interactive=True)
                    room.board_url = self.board_url
                    room.approval_mode = self.modes.get(name, "trusted")
                except BaseException:
                    stack.close()
                    raise
            try:
                if op == "add_member":
                    return room.add_member(data["member"], invitation=data.get("invitation"))
                if op == "manage":
                    return room.manage(data["action"], data["member"], data.get("target"))
                if op == "policy":
                    return room.set_policy(data["allowed"], data["limit"])
                if op == "decline":
                    return room.decline(data["note"])
                if op == "send":
                    target = data["target"]
                    if target not in (*room.team, "all") or len(text)>8000:
                        raise ValueError("请选择有效收件人，消息最多 8000 字")
                    with board.database(path) as db:
                        room.deliver(db, text, target)
                elif op == "transfer":
                    room.transfer(data["source"], data["target"], text)
                elif op == "model":
                    room.set_model(data["member"], data["model"], data["effort"])
                elif op == "undo":
                    room.undo_model(data["member"])
                elif op == "stop":
                    room.stop()
                elif op == "import":
                    transcripts.save(path, text)
                    room.publish()
                elif op in ("pin","forget"):
                    with board.database(path) as db:
                        board.edit_memory(db, text if op=="pin" else None, int(data["id"]) if op=="forget" else None)
                    room.publish()
                else:
                    raise ValueError("无效操作")
                return {}
            finally:
                if room.deadline is None:
                    self.jobs.pop(name, None)
                    stack.close()
                else:
                    self.jobs[name] = stack, room

    def run(self, server):
        while not self.closing.wait(.25):
            with self.lock:
                if not self.jobs and time.monotonic()-self.last_visit > 600:
                    self.closing.set()
                    server.shutdown()
                    return
                for name, (stack, room) in list(self.jobs.items()):
                    try:
                        room.receive()
                        room.tick()
                        self.last_visit = time.monotonic()
                    except Exception as exc:
                        room.stop("运行异常 " + str(exc)[:180])
                    if room.deadline is None:
                        self.jobs.pop(name)
                        stack.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(12)

    def respond(self, status, value, html=False):
        body = value if html else json.dumps(value, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", ("text/html" if html else "application/json")+"; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy","no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/member-mcp":
            return self.respond(405, {})
        if self.path != "/" or self.headers.get("Host") != self.server.host:
            return self.respond(404, {})
        self.respond(200, __loader__.get_data(str(Path(__file__).with_name("ui.html"))), True)

    def do_POST(self):
        s = self.server
        if self.path == "/member-mcp":
            if self.headers.get("Host") != s.host or self.headers.get("Origin"):
                return self.respond(403, {})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 1024 * 1024:
                    return self.respond(413, {})
                msg = json.loads(self.rfile.read(size))
                result = s.workspace.mcp(self.headers.get("Authorization", "").encode(), msg)
            except PermissionError:
                return self.respond(403, {})
            except (ValueError, KeyError, TypeError, AttributeError):
                return self.respond(400, {})
            if result is None:
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            return self.respond(200, result)
        if (self.path != "/api" or self.headers.get("Host") != s.host
                or self.headers.get("Origin") != "http://"+s.host
                or not secrets.compare_digest(self.headers.get("X-Session","").encode(),s.token.encode())):
            return self.respond(403, {"error":"请重新打开本地应用"})
        try:
            size = int(self.headers.get("Content-Length",0))
            if not 0<size<=1024*1024:
                raise ValueError("请求大小超限")
            data = json.loads(self.rfile.read(size))
            if data["op"] == "quit":
                with s.workspace.lock:
                    if s.workspace.jobs:
                        raise ValueError("请先停止所有正在进行的任务")
                    s.workspace.closing.set()
                self.respond(200,{})
                s.shutdown()
                return
            result = s.workspace.call(data)
        except (Exception, SystemExit) as exc:
            return self.respond(400, {"error":str(exc)[:260]})
        self.respond(200, result)


def launch(app):
    with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
        w = server.workspace = Workspace(app)
        server.host = "127.0.0.1:"+str(server.server_port)
        if os.environ.get("PERSONAL_AGENT_LEGACY_WEB") != "1":
            w.board_url = "http://" + server.host + "/member-mcp"
        server.token = secrets.token_urlsafe(32)
        url = "http://"+server.host+"/#"+server.token
        threading.Thread(target=w.run,args=(server,),daemon=True).start()
        print("Personal Agent Web · 在网页中退出服务，或按 Ctrl+C 关闭。", flush=True)
        print(url, flush=True)
        try:
            if not os.environ.get("PERSONAL_AGENT_NO_BROWSER"):
                webbrowser.open(url)
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            w.closing.set()
            with w.lock:
                for stack, room in w.jobs.values():
                    room.stop("网页服务关闭")
                    stack.close()
    return 0
