"""Interactive room picker. One input reader survives room switches."""
import argparse
import json
import os
import queue
import sqlite3
import subprocess
import threading
from datetime import datetime

import adapters
import board
import runtime
import transcripts


class Terminal:
    def __init__(self, app):
        self.app = app
        self.lines = queue.Queue()
        self.closed = False
        self.action = None
        self.target = None
        self.recent = None

    def reader(self):
        try:
            while True:
                self.lines.put(input())
        except (EOFError, OSError):
            self.lines.put(None)

    def ask(self, label):
        print(label + " > ", end="", flush=True)
        while not self.closed:
            try:
                line = self.lines.get(timeout=.25)
            except queue.Empty:
                continue
            if line is None:
                self.closed = True
                break
            return line.strip()
        raise EOFError

    def pick(self, items, title):
        if not items:
            print("暂无可选项。")
            return
        for i, item in enumerate(items, 1):
            print(f"  {i:2}  {item}")
        value = self.ask(title + "（0 返回）")
        if value.isdecimal() and len(value) < 7 and 1 <= int(value) <= len(items):
            return items[int(value)-1]

    def rooms(self):
        paths = [p for p in (self.app.HOME/"rooms").glob("*")
                 if runtime.valid_room(p.name) and not p.is_symlink() and (p/"board.db").is_file()]
        return sorted(paths, key=lambda p: (p/"board.db").stat().st_mtime, reverse=True)

    def choose_room(self):
        entries = {}
        for path in self.rooms():
            with board.database(path, False) as db:
                members = ", ".join(r[0] for r in db.execute("SELECT name FROM members"))
                last = db.execute("SELECT max(created) FROM notes").fetchone()[0]
            stamp = datetime.fromtimestamp(last).strftime("%m-%d %H:%M") if last else "新房间"
            entries[f"{path.name}   {stamp}   {members}"] = path.name
        return entries.get(self.pick(list(entries), "选择房间"))

    def create(self):
        name = self.ask("新房间名称（回车取消）")
        if not name:
            return
        if not runtime.valid_room(name) or (self.app.HOME/"rooms"/name).exists():
            print("名称不可用或已存在，请换一个名称。")
            return
        counts = dict.fromkeys(self.app.PROVIDERS, 0)
        print("正在检测本机 CLI。每位成员独立使用账号额度。")
        for provider in counts:
            try:
                adapters.executable(provider)
            except RuntimeError:
                print(f"  {provider} 未找到，跳过")
                continue
            value = self.ask(f"{provider} 人数（回车 1，0 不加入）") or "1"
            if value not in "0123456" or len(value) != 1:
                raise ValueError("请输入 0 到 6 的整数")
            counts[provider] = int(value)
        if not 1 <= sum(counts.values()) <= 6:
            print("房间需要 1 到 6 位成员，请先检查环境。")
            return
        self.enter(name, **counts)

    def enter(self, name, **counts):
        if not name:
            return
        with self.app.open_room(argparse.Namespace(room=name, **counts)) as values:
            room = self.app.Room(*values)
            self.recent = name
            self.action = self.target = None
            print("直接输入发给全体 · 空行回车打开菜单 · /exit 返回首页")
            self.app.chat(room, self)

    def handle(self, room, line):
        action, self.action = self.action, None
        if action == "leave":
            return line.lower() != "y"
        if action == "members":
            if line in self.members:
                self.target = self.members[line]
                print(f"下一条发给 {self.target}，空行取消")
            return True
        if self.target:
            target, self.target = self.target, None
            if line:
                room.send(f"@{target} {line}")
            return True
        if action == "menu":
            if line == "0":
                if room.deadline is None:
                    return False
                self.action = "leave"
                print("还有成员在工作。停止并返回首页？[y/N]")
            elif line == "1":
                self.members = {str(i): n for i, n in enumerate(room.team, 1)}
                print("选择下一条消息的收件人（回车取消）")
                for k, v in self.members.items():
                    print(k, v)
                self.action = "members"
            elif line in ("2", "3", "4"):
                room.handle({"2": "/history", "3": "/status", "4": "/stop"}[line])
            elif line == "5":
                print(room.path)
                if runtime.WINDOWS:
                    os.startfile(room.path)
            return True
        if not line:
            self.action = "menu"
            print("  1 点名   2 历史   3 状态与用量   4 停止任务   5 成果目录   0 返回首页")
            return True
        return room.handle(line)

    def import_history(self):
        name = self.choose_room()
        if not name:
            return
        source = self.pick(["选择本机历史会话", "输入文件路径"], "导入方式")
        if not source:
            return
        if source.startswith("选择"):
            provider = self.pick(list(transcripts.PROVIDERS), "来源")
            if not provider:
                return
            query = self.ask("搜索关键词（回车显示最近会话）")
            offset = 0
            while True:
                page = transcripts.sessions(provider, query, offset)
                rows = {f"{item['updated'][:16]} UTC  {item['session']}": item["session"]
                        for item in page["sessions"]}
                offset = page["next_offset"]
                selected = self.pick(list(rows) + (["下一页"] if offset else []), "选择记录")
                if selected != "下一页":
                    break
            if not selected:
                return
            source = rows[selected]
        else:
            source = self.ask("UTF-8 文件路径").strip('"')
        if source and self.ask(f"将 {source} 复制到 {name}，房间成员均可读取。确认？[y/N]").lower() == "y":
            with self.app.open_room(argparse.Namespace(room=name)) as values:
                result = transcripts.save(values[0], transcripts.load(source))
                self.app.Room(*values)
                print("导入完成" if result["added"] else "已存在", result["file"])

    def check(self):
        for name in self.app.PROVIDERS:
            try:
                binary = adapters.executable(name)
            except RuntimeError:
                print(name, "未找到可用 CLI")
                continue
            print(name, binary, flush=True)
            args = {"codex": ["login", "status"], "agy": ["login", "--status"],
                    "claude": ["auth", "status"]}[name]
            try:
                result = subprocess.run(adapters.launch(binary)+args, capture_output=True,
                                        stdin=subprocess.DEVNULL, timeout=15)
                print("  已登录" if result.returncode == 0 else "  登录未确认，请检查网络和账号")
            except subprocess.TimeoutExpired:
                print("  登录检查超时")

    def mcp(self):
        provider = self.pick(["codex", "agy", "claude"], "MCP 客户端")
        if not provider:
            return
        cmd = adapters.launch(adapters.executable(provider))
        probe = ["list"] if provider == "agy" else ["get", "personal-agent"]
        result = subprocess.run(cmd + ["mcp"] + probe, stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=20)
        print("检测到注册记录" if result.returncode == 0 and b"personal-agent" in result.stdout
              else "未确认注册")
        choice = self.pick(["注册基础工具", "注册并允许跨项目历史访问", "取消注册"], "操作")
        if not choice:
            return
        if choice != "取消注册":
            print("将添加或替换用户级注册。客户端可读写房间并启动计费任务。")
            if runtime.FROZEN:
                print("程序会复制到固定的本地应用目录。")
        if self.ask(f"确认对 {provider} 执行「{choice}」？[y/N]").lower() != "y":
            return
        if choice == "取消注册":
            status = subprocess.run(cmd+["mcp", "remove"]+(["--scope", "user"] if provider == "claude" else [])+["personal-agent"]).returncode
        else:
            status = self.app.register(provider, choice.startswith("注册并"))
        print("操作成功，请重启客户端。" if status == 0 else "操作失败，请检查上方提示。")

    def run(self):
        threading.Thread(target=self.reader, daemon=True).start()
        while not self.closed:
            try:
                rooms = self.rooms()
                recent = self.recent or (rooms[0].name if rooms else None)
                print(f"\n  Personal Agent   {self.app.VERSION}     {len(rooms)} 个房间")
                print("  ──────────────────────────────────────────────────────")
                print("  1  新建群聊       2  我的房间       3  导入历史")
                print("  4  环境与登录     5  MCP 管理       0  退出")
                line = self.ask(f"回车继续 {recent}" if recent else "回车新建群聊")
                if line in ("0", "q", "Q"):
                    break
                if not line and recent:
                    self.enter(recent)
                elif line in ("", "1"):
                    self.create()
                elif line == "2":
                    self.enter(self.choose_room())
                elif line == "3":
                    self.import_history()
                elif line == "4":
                    self.check()
                elif line == "5":
                    self.mcp()
                else:
                    print("请输入菜单编号。")
            except (EOFError, KeyboardInterrupt):
                break
            except (OSError, ValueError, SystemExit, RuntimeError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
                print("操作未完成", exc)
        return 0
