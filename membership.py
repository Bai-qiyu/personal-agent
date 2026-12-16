"""Room membership changes run under the scheduler lock, at idle boundaries."""
from copy import deepcopy
import json
import time

import board
import providers


def write_config(db, config):
    db.execute("UPDATE room SET config=?", (json.dumps(config),))


def check_queue(db):
    if db.execute("SELECT 1 FROM inbox WHERE note_id IS NULL AND expires>?", (time.time(),)).fetchone():
        raise ValueError("房间有待投递消息，请处理后再试")


def change_count(config, provider, delta):
    config.setdefault("serials", {}).setdefault(provider, config.get(provider, 0))
    config[provider] = config.get(provider, 0) + delta


class Membership:
    def check_idle(self):
        if self.deadline is not None:
            raise ValueError("请先等待房间空闲或停止当前任务")

    def set_policy(self, allowed, limit):
        self.check_idle()
        available = providers.discovered()
        if (not isinstance(allowed, list) or type(limit) is not int or not 1 <= limit <= 6
                or any(p not in available for p in allowed)):
            raise ValueError("请选择可用的 Agent 和 1–6 人的上限")
        policy = {"allowed": allowed, "limit": limit}
        config = dict(self.config, auto=policy)
        with board.database(self.path) as db:
            write_config(db, config)
        self.config = config
        return policy

    def auto_join(self, since):
        policy = self.config.get("auto", {})
        if not policy.get("allowed"):
            return
        with board.database(self.path, False) as db:
            rows = db.execute("""SELECT candidate FROM invitations WHERE status='pending'
                                 AND note>? ORDER BY note""", (since,)).fetchall()
        for row in rows:
            name = row["candidate"]
            if len(self.team) >= policy["limit"]:
                break
            if name.rpartition("-")[0] not in policy["allowed"]:
                continue
            try:
                self.add_member(name)
            except (OSError, ValueError, RuntimeError) as exc:
                with board.database(self.path) as db:
                    board.post(db, "system", f"邀请 {name} 未完成。{exc}", "user")

    def decline(self, note):
        with board.database(self.path) as db:
            changed = db.execute("UPDATE invitations SET status='declined' WHERE note=? AND status='pending'", (note,))
            if not changed.rowcount:
                raise ValueError("邀请已经处理")
        return dict(declined=note)

    def manage(self, action, member, target=None):
        self.check_idle()
        if member not in self.team:
            raise ValueError("成员不存在")
        if action == "duplicate":
            return self.add_member(board.next_name(self.config, self.team[member]), copy_from=member)
        if action in ("pause", "resume"):
            paused = action == "pause"
            with board.database(self.path) as db:
                check_queue(db)
                if paused and not db.execute("SELECT 1 FROM members WHERE name<>? AND state!='paused'", (member,)).fetchone():
                    raise ValueError("请至少保留一位未暂停的成员")
                db.execute("""UPDATE members SET state=?, waiting=0, cursor=(SELECT coalesce(max(id),0)
                              FROM notes) WHERE name=?""", ("paused" if paused else "idle", member))
            self.states[member] = "已暂停" if paused else "休眠"
        elif action in ("remove", "replace"):
            self.retire(member, target, action == "replace")
        else:
            raise ValueError("无效的成员操作")
        self.publish()
        return dict(action=action, member=member, target=target, members=list(self.team))

    def retire(self, name, target, replace):
        old = self.team[name]
        if not isinstance(target, str) or not target:
            raise ValueError("请明确选择交接人或替换类型")
        if replace:
            if target == old:
                raise ValueError("请选择不同的 Agent 类型")
            providers.validate(target)
            successor = name
        else:
            if target == name or target not in self.team:
                raise ValueError("请指定房间内的另一位成员，最后一位可用替换")
            successor = target
            providers.validate(self.team[target])

        config = deepcopy(self.config)
        change_count(config, old, -1)
        bindings = config.setdefault("bindings", {})
        bindings.pop(name, None)
        for key in ("overrides", "previous"):
            config.get(key, {}).pop(name, None)
        if replace:
            change_count(config, target, 1)
            bindings[name] = target
            row = dict(self.stats[name], model=config.get(target+"_model"), effort=config.get(target+"_effort"))
            row["archived"] = {k: row[k] for k in ("input_tokens", "output_tokens", "cache_read_tokens") if k in row}

        with board.database(self.path) as db:
            check_queue(db)
            if not replace and db.execute("SELECT state FROM members WHERE name=?", (target,)).fetchone()[0] == "paused":
                raise ValueError("请先恢复交接人")
            action = f"{name} 从 {old} 切换到 {target}" if replace else f"{name} 退出，交接给 {target}"
            summary = board.handoff_context(db, name, successor)
            note = board.post(db, "system", f"{action}。原工作目录 workspace/{name}/ 保留。\n{summary}", "user")
            db.execute("""INSERT INTO member_history(note,name,provider,session,stats)
                          SELECT ?,name,?,session,? FROM members WHERE name=?""",
                       (note, old, json.dumps(self.stats[name]), name))
            db.execute("UPDATE handovers SET recipient=? WHERE recipient=? AND delivered=0", (successor, name))
            db.execute("INSERT INTO handovers(note,recipient) VALUES (?,?)", (note, successor))
            db.execute("""UPDATE tasks SET assigned=?, owner=NULL, status='pending', expires=NULL,
                          version=version+1 WHERE (status='pending' AND assigned=?) OR
                          (status='running' AND owner=?)""", (successor, name, name))
            if replace:
                db.execute("UPDATE members SET session=NULL,seen_note=0,seen_task=0,cursor=? WHERE name=?", (note, name))
                db.execute("UPDATE usage SET stats=? WHERE name=?", (json.dumps(row), name))
            else:
                db.execute("DELETE FROM members WHERE name=?", (name,))
            db.execute("""UPDATE invitations SET status='expired' WHERE status='pending'
                          AND note IN (SELECT id FROM notes WHERE author=?)""", (name,))
            write_config(db, config)
        self.config = config
        if replace:
            self.team[name] = target
            self.stats[name] = row
        else:
            del self.team[name], self.stats[name], self.states[name]
