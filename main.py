"""A persistent local group chat. One terminal owns the room scheduler."""
import argparse
from contextlib import contextmanager
from copy import deepcopy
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
import native
import board
import transcripts
import runtime

import subscriptions
import re

import releases
import providers
import membership

VERSION = "1.0.0rc10"
ROOT = Path(__file__).resolve().parent
PACKAGED = runtime.FROZEN or isinstance(__loader__, zipimport.zipimporter)
DEFAULT_HOME = Path.home() / ".local/share/personal-agent" if PACKAGED else ROOT
HOME = Path(os.environ.get("PERSONAL_AGENT_HOME") or DEFAULT_HOME).expanduser().resolve()
PROVIDERS = releases.PROVIDERS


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
        pins = board.memory(db)
        tasks = db.execute("SELECT * FROM tasks ORDER BY id").fetchall()
        notes = db.execute("SELECT * FROM notes ORDER BY id").fetchall()
    lines = ["# 团队看板", "", escape(run.name), "", "## 成员", ""]
    for name, state in states.items():
        label = name if name.startswith("local_") else f"[{name}](logs/{name}.jsonl)"
        lines.append(f"- {label} · {cell(state)}")
    lines.extend(stats_table(stats))
    lines.extend(["", "## 公共记忆", ""])
    lines.extend(f"- #{r['id']} {cell(r['body'])}" for r in pins)
    lines.extend(["", "## 工作文件（含草稿）", ""])
    for path in sorted((run / "workspace").rglob("*")):
        if path.is_file() and path.name != "board.py" and not path.is_symlink():
            rel = path.relative_to(run).as_posix()
            lines.append(f"- [{cell(rel)}]({quote(rel)})")
    lines.extend(["", "## 任务", "", "| ID | 任务 | 负责人 | 状态 | 结果 |",
                  "|---|---|---|---|---|"])
    labels = {"pending": "待认领", "running": "进行中", "done": "已提交"}
    for t in tasks:
        fields = (t["id"], t["title"], t["owner"] or t["assigned"], labels[t["status"]], t["result"])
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


def prepare_workspace(room, name):
    folder = room / "workspace" / name
    if folder.parent.is_symlink() or folder.is_symlink():
        raise ValueError("工作目录不能是符号链接")
    folder.mkdir(exist_ok=True)
    if runtime.FROZEN:
        return  # --board runs the embedded module in this directory
    script = folder / "board.py"
    if script.is_symlink():
        raise ValueError("看板工具不能是符号链接")
    content = board.__loader__.get_data(board.__file__)
    if not script.exists() or script.read_bytes() != content:
        script.write_bytes(content)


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
        config = dict(codex=1, agy=1, claude=0, dsh=0, timeout=600, max_turns=4)
        if exists:
            with board.database(room, False) as db:
                config.update(json.loads(db.execute("SELECT config FROM room").fetchone()[0]))
                team = board.roster(db, config)
        for key, value in vars(args).items():
            if value is None or key == "room":
                continue
            if exists and (key in PROVIDERS or key in providers.TEXT or providers.LOCAL.fullmatch(key)) and value != config.get(key, 0):
                raise SystemExit("已有房间保留原成员。请省略人数参数或换用新房间名。")
            if not exists and (key in providers.TEXT or providers.LOCAL.fullmatch(key)) and value:
                providers.validate(key)
            config[key] = value
        vendors = [*PROVIDERS, *(p for p in config if p in providers.TEXT or providers.LOCAL.fullmatch(p))]
        if min(config[p] for p in vendors) < 0 or not 1 <= sum(config[p] for p in vendors) <= 6:
            raise SystemExit("成员数量非负，合计 1 到 6 人")
        if min(config["timeout"], config["max_turns"]) < 1:
            raise SystemExit("超时和调用上限必须为正数")
        if exists:
            if not 1 <= len(team) <= 6 or any(not re.fullmatch(r"[a-z0-9_]+-[1-9][0-9]*", n) for n in team):
                raise ValueError("房间成员记录异常")
        else:
            team = {f"{p}-{i+1}": p for p in vendors for i in range(config[p])}
            board.initialize(room, config, team)
        (room / "logs").mkdir(exist_ok=True)
        (room / "workspace" / "shared").mkdir(parents=True, exist_ok=True)
        for name in team:
            prepare_workspace(room, name)
        # Reopening never dispatches old work without a new human message.
        with board.database(room) as db:
            board.ensure_team(db)
        board.heartbeat(room, set())
        with board.database(room) as db:
            board.ensure_inbox(db)
            db.execute("UPDATE room SET config=?", (json.dumps(config),))
            interrupted = db.execute("SELECT name FROM members WHERE state='running'").fetchall()
            for row in interrupted:
                board.post(db, "system", f"{row['name']} 上次意外中断，请检查成果后决定是否继续。", "user")
            db.execute("""UPDATE members SET state=CASE WHEN state='paused' THEN state ELSE 'idle' END, waiting=0,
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


HELP = "直接输入发给全队，或 @成员 消息  |  /add dsh  /pause 成员  /resume 成员  /duplicate 成员  /replace 成员 类型  /remove 成员 交接人  /status  /history  /import 文件  /stop  /quota  /model 成员 模型 [强度]  /memory  /remember 内容  /forget 编号  /handoff 成员 [接手人 任务]  /exit"


class Room(membership.Membership):
    def __init__(self, room, config, team, *, interactive=False):
        self.path = room
        self.config = config
        self.team = team
        self.board_url = None
        self.approval_mode = "trusted"
        self.local_notes = set()
        self.watch_quota = False
        self.next_quota = 0
        self.samples = queue.Queue()
        self.sampling = False
        self.active = {}
        self.deadline = None
        self.last_status = 0
        self.states = dict.fromkeys(team, "休眠")
        self.stats = {}
        with board.database(room) as db:
            saved = {r["name"]: json.loads(r["stats"]) for r in db.execute("SELECT * FROM usage")}
            for m in db.execute("SELECT name,turns,state FROM members").fetchall():
                name = m["name"]
                if m["state"] == "paused":
                    self.states[name] = "已暂停"
                provider = team[name]
                row = saved.get(name, dict(active_seconds=0.0, usage_through_call=0))
                row.update(model=config.get(provider + "_model"), effort=config.get(provider + "_effort"),
                           calls=m["turns"], wakeups=max(0, m["turns"] - 1))
                row.update(config.get("overrides", {}).get(name, {}))
                self.stats[name] = row
                save_stats(db, name, row)
        self.next_export = self.renew = 0
        recent = history(room, limit=6)
        self.shown = recent[-1]["id"] if recent else 0
        if not interactive:
            print(f"房间 {room.name}  ·  {', '.join(team)}\n{room / 'board.md'}\n{HELP}", flush=True)
            display(recent)
        self.publish()

    def publish(self):
        refresh(self.path, self.states, self.stats, self.active)
        with board.database(self.path, False) as db:
            self.pins = board.memory(db)
        self.next_export = time.monotonic() + 2

    def show_new(self):
        notes = history(self.path, self.shown)
        if notes:
            display(n for n in notes if n["id"] not in self.local_notes)
            self.local_notes.clear()
            self.shown = notes[-1]["id"]

    def add_member(self, name, copy_from=None, invitation=None):
        """Join the exact requested slot once while holding the room scheduler lock."""
        if self.deadline is not None:
            raise ValueError("请在房间空闲时添加成员")
        if not isinstance(name, str):
            raise ValueError("请选择有效成员")
        if name in self.team:
            return dict(member=name, added=False, members=list(self.team))
        if len(self.team) >= 6:
            raise ValueError("房间最多 6 位成员")
        provider = name.rpartition("-")[0]
        expected = board.next_name(self.config, provider)
        if name != expected:
            raise ValueError(f"请选择下一位成员 {expected}")
        providers.validate(provider)
        prepare_workspace(self.path, name)
        config = deepcopy(self.config)
        membership.change_count(config, provider, 1)
        config["serials"][provider] += 1
        row = dict(active_seconds=0.0, usage_through_call=0, calls=0, wakeups=0,
                   model=config.get(provider + "_model"), effort=config.get(provider + "_effort"))
        if copy_from:
            options = {k: self.stats[copy_from][k] for k in ("model", "effort")}
            config.setdefault("overrides", {})[name] = options
            row.update(options)
        with board.database(self.path) as db:
            membership.check_queue(db)
            if invitation is not None and not db.execute(
                    "SELECT 1 FROM invitations WHERE note=? AND candidate=? AND status='pending'",
                    (invitation, name)).fetchone():
                raise ValueError("邀请已经失效")
            db.execute("UPDATE invitations SET status='joined' WHERE candidate=? AND status='pending'", (name,))
            db.execute("""INSERT INTO members(name,until,cursor)
                          VALUES (?,0,(SELECT coalesce(max(id),0) FROM notes))""", (name,))
            db.execute("UPDATE room SET config=?", (json.dumps(config),))
            save_stats(db, name, row)
        self.config = config
        self.team[name] = provider
        self.stats[name] = row
        self.states[name] = "休眠"
        self.publish()
        return dict(member=name, added=True, members=list(self.team))

    def set_model(self, name, model, effort="default"):
        if self.deadline is not None or name not in self.team:
            raise ValueError("请在空闲时选择有效成员")
        provider = self.team[name]
        if provider not in PROVIDERS:
            raise ValueError("自定义成员使用本机命令配置的模型")
        if provider=="dsh" and model!="default" and model not in subscriptions.dsh.MODELS:
            raise ValueError("请选择 DeepSeek Harness 支持的模型")
        levels = subscriptions.LEVELS
        if effort != "default" and effort not in levels[provider].split():
            raise ValueError("支持的强度 default " + levels[provider])
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:+-]{0,149}", model):
            raise ValueError("模型 ID 无效")
        options = dict(model=None if model == "default" else model,
                       effort=None if effort == "default" else effort)
        row = self.stats[name]
        old = {key: row[key] for key in options}
        if options == old:
            print("模型和强度未改变")
            return
        self.config.setdefault("previous", {})[name] = old
        self.config.setdefault("overrides", {})[name] = options
        row.update(options)
        with board.database(self.path) as db:
            db.execute("UPDATE room SET config=?", (json.dumps(self.config),))
            save_stats(db, name, row)
        self.publish()
        print(f"✓ {name} · {model} · {effort} 已保存，保留会话。/undo {name} 恢复上次设置")

    def undo_model(self, name):
        old = self.config.get("previous", {}).get(name)
        if not old:
            raise ValueError("暂无可恢复的模型设置")
        self.set_model(name, old["model"] or "default", old["effort"] or "default")

    def transfer(self, source, target, task):
        if self.deadline is not None or source not in self.team or target not in self.team or source == target:
            raise ValueError("请在空闲时选择两位不同成员")
        if not task.strip() or len(task) > 1000:
            raise ValueError("请提供 1–1000 字的下一步任务")
        with board.database(self.path) as db:
            self.dispatch_transfer(db, source, target, task)
        self.show_new()

    def dispatch_transfer(self, db, source, target, task):
        context = board.handoff_context(db, source, target)
        return self.deliver(db, context + "\n用户本次要求：" + task, target)

    def handoff(self, name):
        if name not in self.team or self.deadline is not None or self.states[name] == "已暂停":
            print("请在全队空闲时指定成员，如 /handoff codex-1")
            return
        row = self.stats[name]
        with board.database(self.path) as db:
            context = board.handoff_context(db, name, name)
            last = db.execute("SELECT coalesce(max(id),0) FROM notes").fetchone()[0]
            db.execute("""UPDATE members SET session=NULL, seen_note=?, seen_task=0,
                          cursor=?, waiting=0, state='idle' WHERE name=?""", (last, last, name))
            board.post(db, "system", context, "user")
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
        if not line or (target != "all" and (target not in self.team or self.states[target] == "已暂停")):
            print("请指定有效成员和消息，例如 @codex-1 继续")
            return
        with board.database(self.path) as db:
            note = self.deliver(db, line, target)
            if sys.stdin.isatty():
                self.local_notes.add(note)

    def monitor(self):
        if not self.samples.empty():
            sample = self.samples.get_nowait()
            self.sampling = False
            if self.watch_quota:
                print(sample, flush=True)
        if self.watch_quota and not self.sampling and time.monotonic() >= self.next_quota:
            self.next_quota = time.monotonic() + 300
            self.sampling = True
            threading.Thread(target=lambda: self.samples.put(subscriptions.report(self.team)),
                             daemon=True).start()

    def receive(self):
        self.monitor()
        with board.database(self.path, False) as db:
            pending = db.execute("SELECT 1 FROM inbox WHERE note_id IS NULL LIMIT 1").fetchone()
            changed = board.memory(db) != self.pins or self.deadline is None and db.execute(
                "SELECT 1 FROM notes WHERE id>? LIMIT 1", (self.shown,)).fetchone()
        if changed:
            self.show_new()
            self.publish()
        if not pending:
            return
        with board.database(self.path) as db:
            db.execute("DELETE FROM inbox WHERE expires<=?", (time.time(),))
            for row in db.execute("SELECT inbox.*,source FROM inbox LEFT JOIN transfers USING(id) WHERE note_id IS NULL ORDER BY inbox.rowid").fetchall():
                if row["source"] and self.deadline is not None:
                    note = -1
                elif row["source"]:
                    note = self.dispatch_transfer(db, row["source"], row["target"], row["body"])
                else:
                    note = self.deliver(db, row["body"], row["target"])
                db.execute("UPDATE inbox SET note_id=?,body=NULL WHERE id=?", (note, row["id"]))

    def deliver(self, db, line, target):
        if target != "all" and not db.execute(
                "SELECT 1 FROM members WHERE name=? AND state!='paused'", (target,)).fetchone():
            raise ValueError("成员已暂停或离开")
        if self.deadline is None:
            self.invite_since = db.execute("SELECT coalesce(max(id),0) FROM notes").fetchone()[0]
            self.config["discovered"] = providers.discovered()
            membership.write_config(db, self.config)
            releases.refresh()
            self.deadline = time.monotonic() + self.config["timeout"]
            self.last_status = 0
            self.counts = dict.fromkeys(self.team, 0)
        for name in self.team:
            if name not in self.active and target in (name, "all"):
                db.execute("UPDATE members SET state='idle' WHERE name=? AND state!='paused'", (name,))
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
                if "不支持所选模型" in error and name in self.config.get("previous", {}):
                    error += f"。可用 /undo {name} 恢复或在网页选择其他模型"
                board.post(db, "system", f"{name} · {error}。消息 {turn.ids} 处理未确认。", "user")
                # A failed call may have read new input just before it died.
                # Re-show that context on the next explicit request, without
                # automatically replaying operations with side effects.
                db.execute("""UPDATE members SET seen_note=?,seen_task=? WHERE name=?""",
                           (turn.prior_note, turn.prior_task, name))
            else:
                db.execute("UPDATE handovers SET delivered=1 WHERE recipient=?", (name,))
                if turn.reply:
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
            db.execute("""UPDATE members SET state=CASE WHEN state='paused' THEN state ELSE 'idle' END,waiting=0,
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
            if provider in PROVIDERS:
                launch, turn_type = adapters.executable(provider), adapters.Turn
            else:
                launch, turn_type = providers.local_command(provider), adapters.TextTurn
            if time.monotonic() >= self.deadline:
                return
            ids = board.start_turn(self.path, name)
            remaining = max(1, int(self.deadline - time.monotonic()))
            if self.board_url and provider in ("codex", "agy"):
                turn = native.NativeTurn(self.path, member, launch, provider, ids, self.stats[name], self.board_url, self.approval_mode)
            else:
                turn = turn_type(self.path, member, launch, provider, ids, remaining, self.stats[name])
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
            self.auto_join(self.invite_since)
            self.next_export = 0
            print("全队空闲，可继续输入。", flush=True)
        if time.monotonic() >= self.next_export:
            self.publish()

    def handle(self, line):
        if line == "/exit":
            return False
        if line == "/stop":
            self.stop()
        elif line == "/usage":
            return self.handle("/quota")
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
        elif line and line.split()[0] in ("/pause", "/resume", "/duplicate", "/remove", "/replace", "/add", "/quota", "/memory", "/remember", "/forget", "/handoff", "/model", "/undo"):
            cmd, *args = line.split()
            try:
                if cmd in ("/pause", "/resume", "/duplicate", "/remove", "/replace"):
                    if len(args) != (2 if cmd in ("/remove", "/replace") else 1):
                        raise ValueError("/pause 成员 | /resume 成员 | /duplicate 成员 | /remove 成员 交接人 | /replace 成员 类型")
                    print(self.manage(cmd[1:], *args))
                elif cmd == "/add":
                    if len(args) != 1:
                        print("/add 类型，例如 /add dsh。加入后可读房间记录和文件，群发会消耗额度。")
                        print("可选", ", ".join(providers.discovered()))
                    else:
                        vendor = args[0]
                        result = self.add_member(board.next_name(self.config, vendor))
                        print(result["member"], "已加入，尚未唤醒")
                elif cmd == "/quota":
                    if args in (["on"], ["off"]):
                        self.watch_quota = args == ["on"]
                        self.next_quota = 0
                        print("本次打开期间每五分钟刷新" if self.watch_quota else "已停止监控")
                    elif args:
                        print("/quota [on|off]")
                    elif self.deadline is not None or self.sampling:
                        print("可输入 /quota on 开启后台监控")
                    else:
                        print(subscriptions.report(self.team))
                elif cmd == "/undo":
                    if len(args) != 1:
                        raise ValueError("/undo 成员")
                    self.undo_model(args[0])
                elif cmd == "/model":
                    if not args:
                        for name, row in self.stats.items():
                            print(name, row["model"] or "default", row["effort"] or "default")
                    elif len(args) in (2, 3):
                        self.set_model(*args)
                    else:
                        raise ValueError("/model 成员 模型 [强度]")
                elif cmd == "/handoff":
                    if len(args) == 1:
                        self.handoff(args[0].lstrip("@"))
                    elif len(args) >= 3:
                        self.transfer(args[0].lstrip("@"), args[1].lstrip("@"), line.split(maxsplit=3)[3])
                    else:
                        raise ValueError("/handoff 原成员 接手人 下一步任务")
                else:
                    with board.database(self.path) as db:
                        if cmd == "/remember" and args:
                            pins = board.edit_memory(db, text=line.split(maxsplit=1)[1])
                        elif cmd == "/forget" and len(args) == 1 and args[0].isascii() and args[0].isdigit():
                            pins = board.edit_memory(db, remove=int(args[0]))
                        elif cmd == "/memory":
                            pins = board.memory(db)
                        else:
                            raise ValueError("/remember 内容 或 /forget 编号")
                    print("\n".join(f"#{r['id']} {r['body']}" for r in pins) or "暂无公共记忆")
                    self.publish()
            except (ValueError, RuntimeError, OSError) as exc:
                print(exc)
        elif line.startswith("/"):
            print(HELP, flush=True)
        elif line:
            self.send(line)
        return True


def chat(room, ui=None):
    """Multiplex terminal lines and child events without a background service."""
    eof = closing = False
    if ui:
        lines_in = ui.lines
    elif runtime.WINDOWS:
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

    signals = [signal.SIGINT, signal.SIGTERM]
    if not runtime.WINDOWS:
        signals.append(signal.SIGHUP)
    previous = {sig: signal.signal(sig, close) for sig in signals}
    try:
        while not closing:
            room.receive()
            if room.deadline is not None:
                room.tick()
                prompt |= room.deadline is None
            if prompt and sys.stdin.isatty():
                print(ui.prompt(room) if ui else "You > ", end="", flush=True)
                prompt = False
            if eof:
                if room.deadline is None:
                    break
                time.sleep(0.2)
                continue
            if ui or runtime.WINDOWS:
                try:
                    line = lines_in.get(timeout=0.2)
                except queue.Empty:
                    continue
                if line is None:
                    eof = True
                    if ui:
                        ui.closed = True
                elif not (ui.handle(room, line.strip()) if ui else room.handle(line.strip())):
                    return 0
                prompt = bool(ui) or room.deadline is None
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
        for sig, handler in previous.items():
            signal.signal(sig, handler)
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
            choice = adapters.selected(provider)
        except RuntimeError as exc:
            print(exc)
            required_missing |= bool(getattr(args, provider))
        else:
            print(f"{provider}: {choice['version']} · {choice['source']} · {choice['path']}")
            found += 1
    required = {name for name in providers.TEXT if getattr(args, name, None)}
    excluded = {name for name in providers.TEXT if getattr(args, name, None) == 0}
    for row in providers.external_versions(exclude=excluded):
        print(f"{row['provider']}: {row['version']} · {row['path']} · {row['status']}")
        if row.get("runnable"):
            found += 1
            required.discard(row["provider"])
    for name in sorted(required):
        print(f"{name}: 未能验证启动")
        required_missing = True
    print("仅检查 CLI 启动。自定义程序不执行探测。账号登录、网络和额度未验证。")
    return int(not found or required_missing)


def mcp_config(sessions=False):
    argv = runtime.service_program() + ["--mcp"]
    if sessions:
        argv.append("--with-sessions")
    return {"mcpServers": {"personal-agent": {
        "type": "stdio", "command": argv[0], "args": argv[1:], "env": {"PERSONAL_AGENT_HOME": str(HOME)}
    }}}


def register(provider, sessions):
    """Let the selected CLI manage its own user-level MCP configuration."""
    try:
        if provider == "doubao":
            if sessions:
                raise RuntimeError("豆包插件仅开放基础房间工具")
            import doubao
            print(json.dumps(doubao.prepare(mcp_config()), ensure_ascii=False, indent=2))
            return 0
        if provider in ("workbuddy", "generic"):
            print(json.dumps(mcp_config(sessions), ensure_ascii=False, indent=2))
            return 0
        binary = adapters.executable(provider)
        args = ["mcp", "add"]
        if provider == "claude":
            args += ["--scope", "user"]
        cmd = adapters.launch(binary) + args + ["personal-agent", "--"]
        cmd += runtime.service_program() + ["--mcp"]
        if sessions:
            cmd.append("--with-sessions")
        return subprocess.run(cmd).returncode
    except (OSError, RuntimeError) as exc:
        print(exc, file=sys.stderr)
        return 1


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
    for extra in providers.text_types():
        parser.add_argument("--"+extra, type=int, help="Experimental text members (default 0)")
    parser.add_argument("--claude", type=int, help="Claude Code members (default 0)")
    parser.add_argument("--dsh", type=int, help="DeepSeek Harness members (default 0)")
    parser.add_argument("--dsh-model", choices=subscriptions.dsh.MODELS)
    parser.add_argument("--dsh-effort", choices=subscriptions.dsh.EFFORTS)
    parser.add_argument("--claude-model")
    parser.add_argument("--claude-effort", choices=["low", "medium", "high", "xhigh", "max"])
    parser.add_argument("--agy", type=int, help="Members on creation (default 1)")
    parser.add_argument("--timeout", type=int, help="Seconds per active period (default 600)")
    parser.add_argument("--max-turns", type=int, help="Calls per member per active period (default 4)")
    parser.add_argument("--codex-model")
    parser.add_argument("--agy-model")
    parser.add_argument("--codex-effort", choices=["none", "minimal", "low", "medium", "high", "xhigh"])
    parser.add_argument("--agy-effort", choices=["none", "low", "medium", "high", "xhigh", "max"])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--web", action="store_true", help="Open local browser UI")
    modes.add_argument("--menu", action="store_true", help="Open the interactive terminal")
    modes.add_argument("--register", choices=("codex","agy","claude","workbuddy","generic","doubao"), help="Register MCP, print generic stdio JSON or prepare Doubao plugin")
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
    if not (args.doctor or args.register or args.import_history or os.getenv("PERSONAL_AGENT_CHILD")):
        releases.refresh()
    if vars(args).pop("web") or (runtime.FROZEN and len(sys.argv) == 1 and (sys.stdin is None or "web" in Path(sys.executable).stem.lower())):
        import webui
        return webui.launch(sys.modules[__name__])
    if vars(args).pop("menu") or (len(sys.argv) == 1 and sys.stdin.isatty()):
        import terminal
        return terminal.Terminal(sys.modules[__name__]).run()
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
