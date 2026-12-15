"""Local collaboration commands for a trusted SQLite team."""
import argparse
import json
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


def ensure_inbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS inbox(
        id TEXT PRIMARY KEY, target TEXT, body TEXT, expires REAL, note_id INTEGER)""")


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
            db.execute("""UPDATE tasks SET owner=NULL, expires=NULL, status='pending'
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
            snapshot = {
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
        if cmd == "wait":
            db.execute("UPDATE members SET waiting=1 WHERE name=?", (name,))
            return {"wait": "Finish this CLI turn to sleep. Unread notes will wake you."}
        if cmd == "wake":
            target = db.execute("SELECT state FROM members WHERE name=?", (args.target,)).fetchone()
            if args.target == name or not target or target["state"] in ("failed", "limited"):
                raise ValueError("Choose another available member")
            return {"note": post(db, name, args.text, args.target), "wake": args.target}
        if cmd == "write":
            return {"note": post(db, name, args.text)}
        if cmd == "create":
            db.execute("INSERT OR IGNORE INTO tasks(title) VALUES (?)", (args.text,))
            return dict(db.execute("SELECT * FROM tasks WHERE title=?", (args.text,)).fetchone())
        if cmd == "claim":
            changed = db.execute("""
                UPDATE tasks SET owner=?, status='running', version=version+1, expires=?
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
    for cmd in ("read", "write", "create", "claim", "done", "release", "wait", "wake"):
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
        if cmd in ("write", "create", "done", "wake"):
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
