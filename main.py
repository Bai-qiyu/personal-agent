"""A persistent local group chat. One terminal owns the room scheduler."""
import argparse
from contextlib import contextmanager
from datetime import datetime
import queue
import threading
import json
import os
from pathlib import Path
import select
import zipimport
import signal
import subprocess
import sys
import time

import adapters
import board
import transcripts
import runtime

VERSION = "0.2.0a1"
ROOT = Path(__file__).resolve().parent
PACKAGED = runtime.FROZEN or isinstance(__loader__, zipimport.zipimporter)
DEFAULT_HOME = Path.home() / ".local/share/personal-agent" if PACKAGED else ROOT
HOME = Path(os.environ.get("PERSONAL_AGENT_HOME") or DEFAULT_HOME).expanduser().resolve()
PROVIDERS = ("codex", "agy")


def stats_table(stats):
    lines = ["", "## 资源统计", "",
             "| 成员 | 请求模型 / 强度 | 调用 | 唤醒 | 活跃秒 | 输入 | 输出 | 缓存读取 | 缓存占比 |",
             "|---|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name, row in stats.items():
        model = (row["model"] or "默认").replace("|", "&#124;")
        effort = row["effort"] or "默认"
        ratio = row.get("cache_percent")
        counts = [row.get(k) for k in ("input_tokens", "output_tokens", "cache_read_tokens")]
        tokens = " | ".join(f"{n:,}" if n is not None else "—" for n in counts)
        percent = "—" if ratio is None else f"{ratio:.2f}%"
        lines.append(f"| {name} | {model} / {effort} | {row['calls']} | {row['wakeups']} | "
                     f"{row['active_seconds']:.1f} | {tokens} | {percent} |")
    lines.extend(["", "Token 按会话累计，缺失显示 —。Codex 输入含缓存，"
                  "AGY 缓存单列，比例为估算。"])
    return lines


def render_board(run, states, stats):
    """Publish a consistent read-only snapshot without exposing partial Markdown."""
    from html import escape
    from urllib.parse import quote

    def cell(text):
        return escape(str(text or "—")).replace("|", "&#124;").replace("\n", " ")

    with board.database(run, False) as db:
        tasks = db.execute("SELECT * FROM tasks ORDER BY id").fetchall()
        notes = db.execute("SELECT * FROM notes ORDER BY id").fetchall()
    lines = ["# 团队看板", "", escape(run.name), "", "## 成员", ""]
    for name, state in states.items():
        lines.append(f"- [{name}](logs/{name}.jsonl) · {cell(state)}")
    lines.extend(stats_table(stats))
    lines.extend(["", "## 工作文件（含草稿）", ""])
    for path in sorted((run / "workspace").rglob("*")):
        if path.is_file() and path.name != "board.py" and not path.is_symlink():
            rel = path.relative_to(run).as_posix()
            lines.append(f"- [{cell(rel)}]({quote(rel)})")
    lines.extend(["", "## 任务", "", "| ID | 任务 | 负责人 | 状态 | 结果 |",
                  "|---|---|---|---|---|"])
    labels = {"pending": "待认领", "running": "进行中", "done": "已提交"}
    for t in tasks:
        fields = (t["id"], t["title"], t["owner"], labels[t["status"]], t["result"])
        lines.append("| " + " | ".join(map(cell, fields)) + " |")
    lines.extend(["", "## 交流记录", ""])
    for note in notes:
        stamp = datetime.fromtimestamp(note["created"]).strftime("%m-%d %H:%M:%S")
        target = f" → {note['target']}" if note["target"] else ""
        lines.extend([f'**#{note["id"]} · {stamp} · {note["author"]}{target}**', "",
                      escape(note["body"]), ""])
    content = "\n".join(lines) + "\n"
    target = run / "board.md"
    if not target.exists() or target.read_text(encoding="utf-8") != content:
        tmp = run / ".board.md.tmp"
        tmp.write_text(content, encoding="utf-8")
        tmp.replace(target)


def refresh(run, states, stats, active):
    try:
        snapshot = {name: dict(row) for name, row in stats.items()}
        for name, turn in active.items():
            snapshot[name]["active_seconds"] += time.monotonic() - turn.started
        render_board(run, states, snapshot)
    except (OSError, board.sqlite3.Error, UnicodeError) as exc:
        print(f"Board export failed: {exc}", file=sys.stderr)


@contextmanager
def open_room(args):
    """Hold an exclusive room lock for the whole lifetime of the scheduler."""
    room = HOME / "rooms" / args.room
    room.mkdir(parents=True, exist_ok=True)
    if room.is_symlink():
        raise SystemExit("房间目录不能是符号链接")
    with runtime.ownership(room) as acquired:
        if not acquired:
            raise SystemExit("房间已在其他终端打开") from None
        exists = (room / "board.db").is_file()
        config = dict(codex=1, agy=1, timeout=600, max_turns=4)
        if exists:
            with board.database(room, False) as db:
                config.update(json.loads(db.execute("SELECT config FROM room").fetchone()[0]))
        for key, value in vars(args).items():
            if value is None or key == "room":
                continue
            if exists and key in PROVIDERS and value != config[key]:
                raise SystemExit("已有房间保留原成员。请省略人数参数或换用新房间名。")
            config[key] = value
        if min(config["codex"], config["agy"]) < 0 or not 1 <= config["codex"] + config["agy"] <= 6:
            raise SystemExit("成员数量非负，合计 1 到 6 人")
        if min(config["timeout"], config["max_turns"]) < 1:
            raise SystemExit("超时和调用上限必须为正数")
        team = {f"{p}-{i+1}": p for p in PROVIDERS for i in range(config[p])}
        if not exists:
            board.initialize(room, config, team)
        (room / "logs").mkdir(exist_ok=True)
        (room / "workspace" / "shared").mkdir(parents=True, exist_ok=True)
        for name in team:
            folder = room / "workspace" / name
            folder.mkdir(exist_ok=True)
            if runtime.FROZEN:
                continue  # --board runs the embedded module in this directory
            script = folder / "board.py"
            if script.is_symlink():
                raise SystemExit(f"工具路径异常 {script}")
            # zipapp modules live inside the archive. Workers need a real file.
            content = board.__loader__.get_data(board.__file__)
            if not script.exists() or script.read_bytes() != content:
                script.write_bytes(content)
        # Reopening never dispatches old work without a new human message.
        board.heartbeat(room, set())
        with board.database(room) as db:
            board.ensure_inbox(db)
            db.execute("UPDATE room SET config=?", (json.dumps(config),))
            interrupted = db.execute("SELECT name FROM members WHERE state='running'").fetchall()
            for row in interrupted:
                board.post(db, "system", f"{row['name']} 上次意外中断，请检查成果后决定是否继续。", "user")
            db.execute("""UPDATE members SET state='idle', waiting=0,
                          seen_note=CASE WHEN state='running' THEN 0 ELSE seen_note END,
                          seen_task=CASE WHEN state='running' THEN 0 ELSE seen_task END,
                          cursor=(SELECT coalesce(max(id),0) FROM notes)""")
        yield room, config, team


def save_stats(db, name, row):
    db.execute("INSERT OR REPLACE INTO usage VALUES (?,?)", (name, json.dumps(row)))


def record_turn(row, turn):
    row["active_seconds"] = round(row["active_seconds"] + time.monotonic() - turn.started, 3)
    if turn.usage:
        # Native resume reports cumulative usage. Only add archived sessions.
        base = row.get("archived", {})
        totals = {k: turn.usage[k] + base.get(k, 0) for k in ("input_tokens", "output_tokens")}
        cached = turn.usage.get("cache_read_tokens")
        if cached is not None and base.get("cache_read_tokens", 0) is not None:
            key = "cached_input_tokens" if turn.provider == "codex" else "cache_read_tokens"
            totals[key] = cached + base.get("cache_read_tokens", 0)
        row.update(adapters.usage_snapshot(turn.provider, totals))
        row["usage_through_call"] = turn.number


def history(room, after=0, limit=None):
    with board.database(room, False) as db:
        return db.execute("SELECT * FROM notes WHERE id>? ORDER BY id DESC LIMIT ?",
                          (after, limit or -1)).fetchall()[::-1]


def display(notes):
    for note in notes:
        dest = f" → {note['target']}" if note["target"] not in (None, "user", "all") else ""
        text = f"#{note['id']} {note['author']}{dest}  {note['body']}"
        print("".join(c for c in text if c.isprintable() or c in "\n\t"), flush=True)


HELP = "直接输入发给全队，或 @成员 消息  |  /status  /history  /import 文件  /stop  /handoff 成员  /exit"


class Room:
    def __init__(self, room, config, team):
        self.path = room
        self.config = config
        self.team = team
        self.local_notes = set()
        self.binaries = {}
        self.active = {}
        self.deadline = None
        self.last_status = 0
        self.states = dict.fromkeys(team, "休眠")
        self.stats = {}
        with board.database(room) as db:
            saved = {r["name"]: json.loads(r["stats"]) for r in db.execute("SELECT * FROM usage")}
            for m in db.execute("SELECT name,turns FROM members").fetchall():
                name = m["name"]
                provider = team[name]
                row = saved.get(name, dict(active_seconds=0.0, usage_through_call=0))
                row.update(model=config.get(provider + "_model"), effort=config.get(provider + "_effort"),
                           calls=m["turns"], wakeups=max(0, m["turns"] - 1))
                self.stats[name] = row
                save_stats(db, name, row)
        self.next_export = self.renew = 0
        recent = history(room, limit=6)
        self.shown = recent[-1]["id"] if recent else 0
        print(f"房间 {room.name}  ·  {', '.join(team)}\n{room / 'board.md'}\n{HELP}", flush=True)
        display(recent)
        self.publish()

    def publish(self):
        refresh(self.path, self.states, self.stats, self.active)
        self.next_export = time.monotonic() + 2

    def show_new(self):
        notes = history(self.path, self.shown)
        if notes:
            display(n for n in notes if n["id"] not in self.local_notes)
            self.local_notes.clear()
            self.shown = notes[-1]["id"]

    def handoff(self, name):
        if name not in self.team or self.deadline is not None:
            print("请在全队空闲时指定成员，如 /handoff codex-1")
            return
        row = self.stats[name]
        with board.database(self.path) as db:
            tasks = db.execute("SELECT id,status,title,result FROM tasks ORDER BY id DESC LIMIT 6").fetchall()
            recent = db.execute("""SELECT author,body FROM notes WHERE author!='system'
                                   ORDER BY id DESC LIMIT 6""").fetchall()
            parts = [f"{name} 切换新会话。近期任务和对话摘录，详情见 read --full。"]
            parts += [f"#{t['id']} {t['status']} {t['title'][:120]} {(t['result'] or '')[:240]}"
                      for t in tasks]
            parts += [f"{n['author']} {n['body'][:240]}" for n in reversed(recent)]
            last = db.execute("SELECT coalesce(max(id),0) FROM notes").fetchone()[0]
            db.execute("""UPDATE members SET session=NULL, seen_note=?, seen_task=0,
                          cursor=?, waiting=0, state='idle' WHERE name=?""", (last, last, name))
            board.post(db, "system", "\n".join(parts), "user")
            row["archived"] = {k: row[k] for k in ("input_tokens","output_tokens","cache_read_tokens")
                               if k in row}
            save_stats(db, name, row)
        self.states[name] = "等待新会话"
        self.show_new()
        self.publish()

    def send(self, line):
        target = "all"
        if line.startswith("@"):
            parts = line.split(maxsplit=1)
            target = parts[0][1:]
            line = parts[1] if len(parts) == 2 else ""
        if not line or (target != "all" and target not in self.team):
            print("请指定有效成员和消息，例如 @codex-1 继续")
            return
        with board.database(self.path) as db:
            note = self.deliver(db, line, target)
            if sys.stdin.isatty():
                self.local_notes.add(note)

    def receive(self):
        with board.database(self.path, False) as db:
            pending = db.execute("SELECT 1 FROM inbox WHERE note_id IS NULL LIMIT 1").fetchone()
            changed = self.deadline is None and db.execute(
                "SELECT 1 FROM notes WHERE id>? LIMIT 1", (self.shown,)).fetchone()
        if changed:
            self.show_new()
            self.publish()
        if not pending:
            return
        with board.database(self.path) as db:
            db.execute("DELETE FROM inbox WHERE expires<=?", (time.time(),))
            for row in db.execute("SELECT * FROM inbox WHERE note_id IS NULL ORDER BY rowid").fetchall():
                note = self.deliver(db, row["body"], row["target"])
                db.execute("UPDATE inbox SET note_id=?,body=NULL WHERE id=?", (note, row["id"]))

    def deliver(self, db, line, target):
        if self.deadline is None:
            self.deadline = time.monotonic() + self.config["timeout"]
            self.last_status = 0
            self.counts = dict.fromkeys(self.team, 0)
        for name in self.team:
            if name not in self.active and target in (name, "all"):
                db.execute("UPDATE members SET state='idle' WHERE name=?", (name,))
        self.next_export = 0
        return board.post(db, "user", line, target)

    def finish(self, name, reason=None):
        turn = self.active.pop(name)
        if reason:
            turn.update(True)
        error = reason or turn.error
        state = "failed" if error else "idle"
        row = self.stats[name]
        record_turn(row, turn)
        with board.database(self.path) as db:
            db.execute("UPDATE members SET session=coalesce(session,?),state=?,until=0 WHERE name=?",
                       (turn.session, state, name))
            save_stats(db, name, row)
            if error:
                board.post(db, "system", f"{name} · {error}。消息 {turn.ids} 处理未确认。", "user")
                # A failed call may have read new input just before it died.
                # Re-show that context on the next explicit request, without
                # automatically replaying operations with side effects.
                db.execute("""UPDATE members SET seen_note=?,seen_task=? WHERE name=?""",
                           (turn.prior_note, turn.prior_task, name))
            elif turn.reply:
                board.post(db, name, turn.reply, "user")
        self.states[name] = error or "休眠"
        if error and not reason:
            self.last_status = 1
        self.renew = self.next_export = 0

    def stop(self, reason="手动停止", code=130):
        if self.deadline is None:
            return
        adapters.terminate({n: t.proc for n, t in self.active.items()})
        for name in list(self.active):
            self.finish(name, reason)
        board.heartbeat(self.path, set())
        with board.database(self.path) as db:
            db.execute("""UPDATE members SET state='idle',waiting=0,
                          cursor=(SELECT coalesce(max(id),0) FROM notes)""")
            board.post(db, "system", f"{reason}。待处理消息保留在历史中，已取消投递。", "user")
        self.deadline = None
        self.last_status = code
        self.show_new()
        self.publish()
        print("全队空闲，可继续输入。", flush=True)

    def start(self, member):
        name = member["name"]
        provider = self.team[name]
        try:
            if self.counts[name] >= self.config["max_turns"]:
                raise RuntimeError("已达本轮调用上限，可在空闲后追问")
            if provider not in self.binaries:
                self.binaries[provider] = adapters.executable(provider)
            if time.monotonic() >= self.deadline:
                return
            ids = board.start_turn(self.path, name)
            turn = adapters.Turn(self.path, member, self.binaries[provider], provider, ids,
                                 max(1, int(self.deadline - time.monotonic())), self.stats[name])
        except (RuntimeError, OSError) as exc:
            self.states[name] = str(exc)
            self.last_status = 1
            with board.database(self.path) as db:
                db.execute("UPDATE members SET state='failed',until=0 WHERE name=?", (name,))
                board.post(db, "system", f"{name} · {exc}", "user")
        else:
            self.active[name] = turn
            self.counts[name] += 1
            self.stats[name].update(calls=turn.number, wakeups=turn.number-1)
            self.states[name] = turn.progress
            print(f"{name} · {turn.progress}", flush=True)
        self.next_export = 0

    def tick(self):
        if time.monotonic() >= self.deadline:
            self.stop("本轮超时", 124)
            return
        for name, turn in list(self.active.items()):
            finished = turn.proc.poll() is not None
            turn.update(finished)
            self.states[name] = turn.progress
            if turn.session and not turn.expected and not turn.error:
                # Keep a resumable ID even if the terminal disappears mid-turn.
                with board.database(self.path) as db:
                    db.execute("UPDATE members SET session=? WHERE name=?", (turn.session, name))
                turn.expected = turn.session
            if finished:
                self.finish(name)
        if time.monotonic() >= self.renew:
            board.heartbeat(self.path, self.active)
            self.renew = time.monotonic() + 30
        with board.database(self.path, False) as db:
            ready = [m for m in db.execute("SELECT * FROM members")
                     if m["state"] == "idle" and board.pending(db, m)]
        for member in ready:
            self.start(member)
        self.show_new()
        if not self.active and not ready:
            self.deadline = None
            self.next_export = 0
            print("全队空闲，可继续输入。", flush=True)
        if time.monotonic() >= self.next_export:
            self.publish()

    def handle(self, line):
        if line == "/exit":
            return False
        if line == "/stop":
            self.stop()
        elif line == "/status":
            for name in self.team:
                print(name, self.states[name], flush=True)
            print("\n".join(stats_table(self.stats)), flush=True)
        elif line == "/history":
            display(history(self.path))
        elif line.startswith("/import "):
            try:
                print(transcripts.save(self.path, transcripts.load(line[8:].strip())))
                self.show_new()
                self.publish()
            except (ValueError, OSError) as exc:
                print(f"导入失败 {exc}")
        elif line.startswith("/handoff "):
            self.handoff(line.split(maxsplit=1)[1].lstrip("@"))
        elif line.startswith("/"):
            print(HELP, flush=True)
        elif line:
            self.send(line)
        return True


def chat(room):
    """Multiplex terminal lines and child events without a background service."""
    eof = closing = False
    if runtime.WINDOWS:
        lines_in = queue.Queue()

        def read_console():
            try:
                while line := sys.stdin.readline():
                    lines_in.put(line)
                    if line.strip() == "/exit":
                        return
            finally:
                lines_in.put(None)

        threading.Thread(target=read_console, daemon=True).start()
    buffer = b""
    prompt = True

    def close(*_):
        nonlocal closing
        closing = True

    for sig in (signal.SIGINT, signal.SIGTERM) if runtime.WINDOWS else (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, close)
    try:
        while not closing:
            room.receive()
            if room.deadline is not None:
                room.tick()
                prompt = room.deadline is None
            if prompt and sys.stdin.isatty():
                print("You > ", end="", flush=True)
                prompt = False
            if eof:
                if room.deadline is None:
                    break
                time.sleep(0.2)
                continue
            if runtime.WINDOWS:
                try:
                    line = lines_in.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    eof = True
                elif not room.handle(line.strip()):
                    return 0
                prompt = room.deadline is None
                continue
            if not select.select([sys.stdin], [], [], 0.2 if room.deadline else 0.5)[0]:
                continue
            chunk = os.read(sys.stdin.fileno(), 65536)
            eof = not chunk
            lines = (buffer + chunk).split(b"\n")
            buffer = b"" if eof else lines.pop()
            for raw in lines:
                if not room.handle(raw.decode(errors="replace").strip()):
                    return 0
            prompt = room.deadline is None
    finally:
        room.stop("退出房间")
    return room.last_status


def doctor(args):
    """Check local executables only. No rooms, sign-in or model requests."""
    print(f"Personal Agent {VERSION} · Python {sys.version.split()[0]} · {HOME}")
    found = 0
    required_missing = False
    for provider in PROVIDERS:
        if getattr(args, provider) == 0:
            continue
        try:
            path = adapters.executable(provider)
        except RuntimeError as exc:
            print(exc)
            required_missing |= bool(getattr(args, provider))
        else:
            print(f"{provider}: {path}")
            found += 1
    print("仅检查 CLI 启动。账号登录、网络和额度未验证。")
    return int(not found or required_missing)


def register(provider, sessions):
    """Let the selected CLI manage its own user-level MCP configuration."""
    try:
        binary = adapters.executable(provider)
        cmd = adapters.launch(binary) + ["mcp", "add", "personal-agent", "--"]
        cmd += runtime.program() + ["--mcp"]
        if sessions:
            cmd.append("--with-sessions")
        return subprocess.run(cmd).returncode
    except (OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1


def welcome():
    print("Personal Agent", VERSION)
    print("1  进入默认房间     2  注册到 Codex     3  注册到 AGY     4  检查环境")
    choice = input("请选择，直接回车进入房间，Q 退出 > ").strip()
    if choice in ("", "1"):
        return None
    if choice == "4":
        status = doctor(argparse.Namespace(codex=None, agy=None))
    elif choice in ("2", "3"):
        provider = "codex" if choice == "2" else "agy"
        print("客户端可读写本机房间并启动计费任务。默认关闭历史访问。")
        print("请将程序保留在当前位置。注册会添加或替换用户配置中的 personal-agent。")
        if input(f"确认注册到 {provider}？[y/N] ").strip().lower() != "y":
            return 0
        status = register(provider, False)
        if status == 0:
            print("注册成功。重开客户端，输入「使用 personal-agent 列出房间」。")
    else:
        return 0
    input("按回车退出。")
    return status


def main():
    if runtime.WINDOWS:
        for stream in (sys.stdin, sys.stdout, sys.stderr):
            if stream:
                stream.reconfigure(encoding="utf-8")
    if sys.argv[1:2] == ["--board"]:
        sys.argv.pop(1)
        return board.cli(Path.cwd())
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="Personal Agent " + VERSION)
    parser.add_argument("--doctor", action="store_true", help="Check local CLIs without model calls")
    parser.add_argument("--room", default="default", help="Room name (default: default)")
    parser.add_argument("--codex", type=int, help="Members on creation (default 1)")
    parser.add_argument("--agy", type=int, help="Members on creation (default 1)")
    parser.add_argument("--timeout", type=int, help="Seconds per active period (default 600)")
    parser.add_argument("--max-turns", type=int, help="Calls per member per active period (default 4)")
    parser.add_argument("--codex-model")
    parser.add_argument("--agy-model")
    parser.add_argument("--codex-effort", choices=["none", "minimal", "low", "medium", "high", "xhigh"])
    parser.add_argument("--agy-effort", choices=["none", "low", "medium", "high", "xhigh", "max"])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--register", choices=PROVIDERS, help="Add or replace the personal-agent MCP entry")
    modes.add_argument("--mcp", action="store_true", help="Serve local MCP over stdio")
    modes.add_argument("--import-history", metavar="FILE_OR_SESSION")
    parser.add_argument("--with-sessions", action="store_true", help="Enable local session tools for MCP")
    modes.add_argument("--save-proxy", action="store_true", help="Save credential-free terminal proxy settings locally")
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if vars(args).pop("save_proxy"):
            runtime.save_proxy(HOME)
            return 0
        runtime.load_proxy(HOME)
    except (ValueError, OSError) as exc:
        parser.error(str(exc))
    if runtime.FROZEN and len(sys.argv) == 1 and sys.stdin.isatty():
        result = welcome()
        if result is not None:
            return result
    provider = vars(args).pop("register")
    if provider:
        return register(provider, args.with_sessions)
    if args.doctor:
        return doctor(args)
    if not runtime.valid_room(args.room):
        parser.error("房间名限 1–80 个文字、数字、下划线、短横线或非首位点号")
    sessions = vars(args).pop("with_sessions")
    if sessions and not args.mcp:
        parser.error("--with-sessions requires --mcp or --register")
    if vars(args).pop("mcp"):
        import bridge
        return bridge.serve(sys.modules[__name__], sessions)
    source = vars(args).pop("import_history")
    with open_room(args) as values:
        if source is not None:
            try:
                print(transcripts.save(values[0], transcripts.load(source)))
            except (ValueError, OSError) as exc:
                parser.error(str(exc))
            Room(*values)
            return 0
        return chat(Room(*values))


if __name__ == "__main__":
    sys.exit(main())
