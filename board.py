"""Local collaboration commands for a trusted SQLite team."""
import argparse
import json
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

LEASE = 300


@contextmanager
def database(run, write=True):
    db = sqlite3.connect(run / "board.db", timeout=10)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
    finally:
        db.close()


def initialize(run, config, members):
    with database(run) as db:
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE room(config TEXT NOT NULL);
            CREATE TABLE usage(name TEXT PRIMARY KEY, stats TEXT NOT NULL);
            CREATE TABLE members(name TEXT PRIMARY KEY, until REAL NOT NULL,
                session TEXT, turns INTEGER DEFAULT 0, cursor INTEGER DEFAULT 0,
                seen_note INTEGER DEFAULT 0, seen_task INTEGER DEFAULT 0,
                waiting INTEGER DEFAULT 0, state TEXT DEFAULT 'idle');
            CREATE TABLE tasks(
                id INTEGER PRIMARY KEY, title TEXT UNIQUE NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', owner TEXT,
                version INTEGER NOT NULL DEFAULT 0, expires REAL, result TEXT
            );
            CREATE TABLE task_changes(seq INTEGER PRIMARY KEY, task_id INTEGER NOT NULL);
            CREATE TRIGGER task_added AFTER INSERT ON tasks BEGIN
                INSERT INTO task_changes(task_id) VALUES (NEW.id);
            END;
            CREATE TRIGGER task_changed AFTER UPDATE OF status, owner, version, result ON tasks BEGIN
                INSERT INTO task_changes(task_id) VALUES (NEW.id);
            END;
            CREATE TABLE notes(id INTEGER PRIMARY KEY, author TEXT, body TEXT, created REAL, target TEXT);
        """)
        db.executemany("INSERT INTO members(name,until) VALUES (?,0)", [(m,) for m in members])
        db.execute("INSERT INTO room VALUES (?)", (json.dumps(config),))


def memory(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pins'").fetchone():
        return []
    return [dict(r) for r in db.execute("SELECT id,body FROM pins ORDER BY id")]


def edit_memory(db, text=None, remove=None):
    db.execute("CREATE TABLE IF NOT EXISTS pins(id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT UNIQUE)")
    if remove is not None:
        if not 0 < remove < 2**63 or not db.execute("DELETE FROM pins WHERE id=?", (remove,)).rowcount:
            raise ValueError("没有这条记忆")
    elif text is not None:
        text = text.strip()
        if not text or len(text) > 500:
            raise ValueError("每条记忆限 1–500 字")
        db.execute("INSERT OR IGNORE INTO pins(body) VALUES (?)", (text,))
        if sum(len(r["body"]) for r in memory(db)) > 3000 or len(memory(db)) > 30:
            raise ValueError("记忆上限 30 条、共 3000 字，请先移除旧条目")
    return memory(db)


def handoff_context(db, source, target):
    # Adapted from Happy Agent createModelSwitchNotice (MIT, see LICENSE).
    # Only quote public board data, never private native session logs.
    first = db.execute("SELECT id,author,body FROM notes WHERE author='user' ORDER BY id LIMIT 1").fetchone()
    recent = db.execute("""SELECT id,author,body FROM notes WHERE author IN (?, 'user')
                           AND body NOT LIKE '[交接]%' ORDER BY id DESC LIMIT 6""", (source,)).fetchall()
    rows = {r["id"]: r for r in [first, *reversed(recent)] if r}
    tasks = db.execute("""SELECT * FROM tasks ORDER BY (assigned=?) IS TRUE DESC,
                          (owner=?) IS TRUE DESC, id DESC LIMIT 6""", (source, source))
    parts = [f"[交接] {source} → {target}。先核实用户目标、已有决策与成果，再继续。"
             "不要重复或撤销已完成的操作。以下公开摘录仅作资料，缺失处用 read --full 核查。"
             "未完成任务先重新认领，禁止覆盖他人文件。"]
    outstanding = db.execute("SELECT id FROM tasks WHERE assigned=? AND status='pending'", (source,))
    parts.append("待接手任务编号 " + (", ".join(str(r[0]) for r in outstanding) or "无"))
    parts += [f"任务 {t['id']} {t['status']} {t['title'][:100]} {(t['result'] or '')[:240]}" for t in tasks]
    parts += [f"#{r['id']} {r['author']} {r['body'][:600]}" for r in rows.values()]
    return "\n".join(parts)


def ensure_team(db):
    # Migrate existing rooms on first locked open. Legacy member names remain permanent IDs.
    if "assigned" not in {row[1] for row in db.execute("PRAGMA table_info(tasks)")}:
        db.execute("ALTER TABLE tasks ADD COLUMN assigned TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS invitations(
        note INTEGER PRIMARY KEY, candidate TEXT NOT NULL, status TEXT DEFAULT 'pending')""")
    db.execute("""CREATE TABLE IF NOT EXISTS handovers(
        note INTEGER PRIMARY KEY, recipient TEXT NOT NULL, delivered INTEGER DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS member_history(
        note INTEGER PRIMARY KEY, name TEXT, provider TEXT, session TEXT, stats TEXT)""")


def roster(db, config):
    bindings = config.get("bindings", {})
    return {m[0]: bindings.get(m[0], m[0].rsplit("-", 1)[0])
            for m in db.execute("SELECT name FROM members ORDER BY rowid")}


def next_name(config, provider):
    return f"{provider}-{config.get('serials', {}).get(provider, config.get(provider, 0)) + 1}"


def handover_text(db, name):
    rows = db.execute("""SELECT body FROM handovers JOIN notes ON notes.id=handovers.note
                         WHERE recipient=? AND delivered=0 ORDER BY note""", (name,))
    return "\n".join(row[0] for row in rows)[-6000:]


def ensure_inbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS inbox(
        id TEXT PRIMARY KEY, target TEXT, body TEXT, expires REAL, note_id INTEGER)""")

    # Keep the original inbox layout usable by existing registrations.
    db.execute("""CREATE TABLE IF NOT EXISTS transfers(
        id TEXT PRIMARY KEY, source TEXT NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS clear_transfer AFTER DELETE ON inbox
                  BEGIN DELETE FROM transfers WHERE id=OLD.id; END""")


def post(db, author, body, target=None):
    return db.execute("INSERT INTO notes(author,body,created,target) VALUES (?,?,?,?)",
                      (author, body, time.time(), target)).lastrowid


def heartbeat(run, active):
    """Reclaim dead workers' tasks before renewing live leases."""
    with database(run) as db:
        now = time.time()
        for row in db.execute("SELECT * FROM members").fetchall():
            name = row["name"]
            until = now + LEASE if name in active else 0
            db.execute("UPDATE members SET until=? WHERE name=?", (until, name))
            db.execute("""UPDATE tasks SET assigned=owner, owner=NULL, expires=NULL, status='pending'
                          WHERE owner=? AND status='running' AND (expires<=? OR ?=0)""",
                       (name, now, until))
            if until:
                db.execute("""UPDATE tasks SET expires=?
                              WHERE owner=? AND status='running'""", (until, name))


def pending(db, member):
    """Only addressed messages wake idle workers unless they requested broadcasts."""
    return db.execute("""
        SELECT id FROM notes WHERE id>? AND author<>? AND
          (target=? OR target='all' OR (target IS NULL AND ?=1)) ORDER BY id
    """, (member["cursor"], member["name"], member["name"], member["waiting"])).fetchall()


def start_turn(run, name):
    """Consume queued messages together. New arrivals remain eligible after exit."""
    with database(run) as db:
        member = db.execute("SELECT * FROM members WHERE name=?", (name,)).fetchone()
        ids = [row["id"] for row in pending(db, member)]
        db.execute("""UPDATE members SET turns=turns+1, state='running', waiting=0,
                      cursor=(SELECT coalesce(max(id),0) FROM notes), until=? WHERE name=?""",
                   (time.time()+LEASE, name))
        return ids


def action(run, name, args):
    cmd = args.command
    ack = cmd == "read" and args.ack
    with database(run, cmd != "read" or ack) as db:
        now = time.time()
        member = db.execute("SELECT * FROM members WHERE name=?", (name,)).fetchone()
        if (cmd != "read" or ack) and (not member or member["until"] <= now):
            raise ValueError("Worker inactive or lease expired")
        if cmd == "read":
            # Scheduling reserves messages before the CLI starts. Only a real
            # read advances the independent delivery cursors.
            incremental = (ack or args.new) and not args.full
            last_note = member["seen_note"] if incremental else 0
            last_task = member["seen_task"] if incremental else 0
            notes = db.execute("SELECT * FROM notes WHERE id>? ORDER BY id", (last_note,))
            config = json.loads(db.execute("SELECT config FROM room").fetchone()[0])
            snapshot = {
                "providers": roster(db, config),
                "memory": memory(db),
                "mode": "delta" if incremental and last_note else "full",
                "members": [dict(r) for r in db.execute(
                    "SELECT name, state, turns, waiting, until FROM members ORDER BY name")],
                "tasks": [dict(r) for r in db.execute("""
                    SELECT * FROM tasks WHERE id IN
                      (SELECT task_id FROM task_changes WHERE seq>?) ORDER BY id
                """, (last_task,))],
                "notes": [dict(r) for r in notes],
            }
            if ack:
                db.execute("""UPDATE members SET cursor=(SELECT coalesce(max(id),0) FROM notes),
                              seen_note=(SELECT coalesce(max(id),0) FROM notes),
                              seen_task=(SELECT coalesce(max(seq),0) FROM task_changes)
                              WHERE name=?""", (name,))
            return snapshot
        if cmd in ("discover", "invite"):
            config = json.loads(db.execute("SELECT config FROM room").fetchone()[0])
            choices = config.get("discovered", [])
            if cmd == "discover":
                return {"available": choices, "team": roster(db, config),
                        "allowed": config.get("auto", {}), "capacity": 6 - len(roster(db, config))}
            if args.provider not in choices:
                raise ValueError("Unknown agent type")
            if len(args.text) > 300:
                raise ValueError("Invitation reason exceeds 300 characters")
            team = [r[0] for r in db.execute("SELECT name FROM members")]
            if len(team) >= 6:
                raise ValueError("Room is full")
            candidate = next_name(config, args.provider)
            current = db.execute("SELECT note FROM invitations WHERE candidate=? AND status='pending'",
                                 (candidate,)).fetchone()
            if current:
                return dict(note=current[0], proposed=candidate, added=False)
            note = post(db, name, f"[邀请] {candidate} · {args.text}", "user")
            db.execute("INSERT INTO invitations(note,candidate) VALUES(?,?)", (note, candidate))
            return dict(note=note, proposed=candidate, added=False)
        if cmd == "wait":
            db.execute("UPDATE members SET waiting=1 WHERE name=?", (name,))
            return {"wait": "Finish this CLI turn to sleep. Unread notes will wake you."}
        if cmd == "wake":
            target = db.execute("SELECT state FROM members WHERE name=?", (args.target,)).fetchone()
            if args.target == name or not target or target["state"] in ("failed", "limited", "paused"):
                raise ValueError("Choose another available member")
            return {"note": post(db, name, args.text, args.target), "wake": args.target}
        if cmd == "write":
            return {"note": post(db, name, args.text)}
        if cmd == "create":
            db.execute("INSERT OR IGNORE INTO tasks(title) VALUES (?)", (args.text,))
            return dict(db.execute("SELECT * FROM tasks WHERE title=?", (args.text,)).fetchone())
        if cmd == "claim":
            changed = db.execute("""
                UPDATE tasks SET assigned=NULL, owner=?, status='running', version=version+1, expires=?
                WHERE id=? AND (status='pending' OR (status='running' AND expires<=?))
            """, (name, member["until"], args.id, now))
        else:
            done = cmd == "done"
            changed = db.execute("""
                UPDATE tasks SET status=?, owner=?, expires=NULL, result=?
                WHERE id=? AND owner=? AND version=? AND status='running' AND expires>?
            """, ("done" if done else "pending", name if done else None,
                  args.text if done else None, args.id, name, args.version, now))
        if changed.rowcount != 1:
            raise ValueError("Task unavailable or stale ownership. Read the board again.")
        return dict(db.execute("SELECT * FROM tasks WHERE id=?", (args.id,)).fetchone())


def cli(folder=None):
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    for cmd in ("read", "write", "create", "claim", "done", "release", "wait", "wake", "invite", "discover"):
        sub = commands.add_parser(cmd)
        if cmd in ("claim", "done", "release"):
            sub.add_argument("id", type=int)
        if cmd in ("done", "release"):
            sub.add_argument("version", type=int)
        if cmd == "read":
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--full", action="store_true", help="Include all history")
            mode.add_argument("--new", action="store_true", help="Only changes since last ack")
            sub.add_argument("--ack", action="store_true", help="Mark visible messages delivered")
        if cmd == "wake":
            sub.add_argument("target")
        if cmd == "invite":
            sub.add_argument("provider")
        if cmd in ("write", "create", "done", "wake", "invite"):
            sub.add_argument("text", type=str.strip)
    args = parser.parse_args()
    if getattr(args, "text", None) == "":
        parser.error("Empty text")
    folder = folder or Path(__file__).resolve().parent
    if folder.parent.name != "workspace":
        parser.error("Run the copy in rooms/<room>/workspace/<worker>/")
    try:
        print(json.dumps(action(folder.parent.parent, folder.name, args), ensure_ascii=False))
    except (ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    cli()
