"""Interactive room picker. One input reader survives room switches."""
import argparse
import json
import os
import queue
import shutil
import sqlite3
import subprocess
import threading
from datetime import datetime

import adapters
import board
import runtime
import transcripts
import subscriptions
import releases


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
        print("正在检测本机 CLI。同一 CLI 的成员可能共用账号额度。")
        detected = self.app.providers.discovered()
        counts.update({p: 0 for p in detected if p not in counts})
        for provider in counts:
            try:
                self.app.providers.validate(provider)
            except RuntimeError:
                print(f"  {provider} 未找到，跳过")
                continue
            default = "1" if provider in ("codex","agy","claude") else "0"
            value = self.ask(f"{provider} 人数（回车 {default}，0 不加入）") or default
            if value not in "0123456" or len(value) != 1:
                raise ValueError("请输入 0 到 6 的整数")
            counts[provider] = int(value)
        if not 1 <= sum(counts.values()) <= 6:
            print("房间需要 1 到 6 位成员，请先检查环境。")
            return
        self.enter(name, **counts)

    def divider(self):
        print("  " + "─" * max(12, min(64, shutil.get_terminal_size().columns - 5)))

    def home(self, rooms, recent):
        print(f"\n  Personal Agent   {self.app.VERSION}    ·    {len(rooms)} 个房间")
        self.divider()
        if recent:
            print(f"  继续  {recent}    ↵")
            try:
                with board.database(self.app.HOME / "rooms" / recent, False) as db:
                    cfg = json.loads(db.execute("SELECT config FROM room").fetchone()[0])
                    for row in db.execute("SELECT name FROM members ORDER BY rowid"):
                        name = row[0]
                        provider = cfg.get("bindings", {}).get(name, name.rsplit("-", 1)[0])
                        options = cfg.get("overrides", {}).get(name, {})
                        model = options.get("model", cfg.get(provider + "_model")) or "CLI 默认"
                        print(f"    {name}  ·  {provider}  ·  {model}")
                    print(f"  公共记忆 {len(board.memory(db))} 条    ·    7–9 操作此房间")
            except (sqlite3.Error, ValueError, TypeError, AttributeError, OSError):
                print("  无法读取预览，请选择其他房间。")
            self.divider()
        print("  1  新建群聊       2  我的房间       3  导入历史")
        print("  4  环境与登录     5  MCP 管理       6  订阅额度")
        if recent:
            print("  7  成员模型       8  公共记忆       9  交接任务")
        print("  0  退出           /  快捷命令       w  打开网页")

    def prompt(self, room):
        if self.action:
            return "  输入 › " if self.action in ("transfer", "memory", "choose") else "  选择 › "
        return f"  {self.target or room.path.name} › "

    def actions(self, room):
        monitor = "关闭监控" if room.watch_quota else "额度监控"
        print("  1 点名   2 历史   3 状态   4 停止   5 成果目录")
        print(f"  6 {monitor}   7 成员模型   8 公共记忆   9 交接   0 首页")

    def enter(self, name, shortcut=None, **counts):
        if not name:
            return
        with self.app.open_room(argparse.Namespace(room=name, **counts)) as values:
            room = self.app.Room(*values, interactive=True)
            self.recent = name
            self.action = self.target = None
            print(f"\n  {name}    ·    {len(room.team)} 位成员    ·    {len(room.pins)} 条公共记忆")
            self.divider()
            if shortcut:
                print("  操作后留在群聊，/exit 返回首页。")
            if not shortcut:
                for member, row in room.stats.items():
                    print(f"  {member}  ·  {row['model'] or 'CLI 默认'}  ·  强度 {row['effort'] or '默认'}")
                for note in self.app.history(room.path, limit=3):
                    body = " ".join(note["body"].split())
                    self.app.display([{**dict(note), "body": body[:96] + ("…" if len(body)>96 else "")}])
                self.divider()
                print("  直接输入发给全队，@成员 单独唤醒。空行或 / 打开数字菜单。")
                print("  /usage 额度   /model 模型   /memory 记忆   /handoff 交接")
                print("  /pause 暂停   /resume 恢复   /duplicate 复制   /replace 替换   /remove 移除并交接")
                print("  /history 完整记录   /help 帮助   /exit 首页")
            else:
                self.action = "menu"
                self.handle(room, shortcut)
            self.app.chat(room, self)

    def handle(self, room, line):
        action, self.action = self.action, None
        if line == "/exit":
            self.target = None
            action, line = "menu", "0"
        if not action and not self.target:
            if line in ("/", "/help", "?"):
                self.actions(room)
                print("  /usage 查看额度   /quota on|off 自动刷新   /status 用量")
                print("  /model 选模型   /memory 查记忆   /handoff 交接   /add 添加成员")
                print("  /pause 暂停   /resume 恢复   /duplicate 复制   /replace 替换   /remove 移除并交接")
                print("  /history 完整记录   /import 文件   /stop 停止   /exit 首页")
                self.action = "menu"
                return True
            if line in ("/model", "/handoff"):
                action, line = "menu", {"/model": "7", "/handoff": "9"}[line]
        if action == "menu" and line.startswith("/"):
            return self.handle(room, line)
        if action == "leave":
            return line.lower() != "y"
        if action in ("model-member", "source", "destination"):
            if line not in self.members or room.deadline is not None:
                print("已取消。" if not line else "请选择有效成员并确保团队空闲。")
                return True
            name = self.members[line]
            if action == "model-member":
                if room.team[name] not in self.app.PROVIDERS:
                    print("自定义成员使用本机命令配置的模型")
                    return True
                self.chosen = name
                print("读取模型候选，最终可用性以登录账号为准…")
                self.catalog = subscriptions.catalog(room.team[name])
                choices = list(self.catalog["choices"])
                current = room.stats[name]["model"] or "default"
                print(self.catalog["source"])
                if current not in choices:
                    print("当前模型未列出，请重新选择：", current)
                self.choices = {str(i): m for i, m in enumerate(choices, 1)}
                for k, model in self.choices.items():
                    print(k, model, "✓ 当前" if model == current else "")
                print("输入模型编号（回车取消），或输入 u 恢复上次配置")
                self.action = "choose"
            elif action == "source":
                self.source = name
                self.members = {k: n for k, n in self.members.items() if n != name}
                print("选择接手人（回车取消）")
                for k, member in self.members.items():
                    print(k, member)
                self.action = "destination"
            else:
                self.destination = name
                print(f"{self.source} → {name}，输入下一步要求并回车立即唤醒接手人（空行取消）")
                self.action = "transfer"
            return True
        if action == "choose":
            if line == "u":
                room.handle("/undo " + self.chosen)
            elif line in self.choices:
                self.model = self.choices[line]
                levels = self.catalog["choices"][self.model] or self.catalog["levels"]
                self.efforts = {str(i): level for i, level in enumerate(["default", *levels], 1)}
                for k, level in self.efforts.items():
                    print(k, level)
                print("选择推理强度（回车取消）")
                self.action = "effort"
            elif line:
                print("模型编号无效，已取消。")
            return True
        if action == "effort":
            if line in self.efforts:
                room.handle(f"/model {self.chosen} {self.model} {self.efforts[line]}")
            return True
        if action == "transfer":
            if line:
                room.handle(f"/handoff {self.source} {self.destination} {line}")
            return True
        if action == "memory":
            if line:
                room.handle("/forget " + line[1:] if line.startswith("-") else "/remember " + line)
            return True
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
            elif line == "6":
                room.handle("/quota off" if room.watch_quota else "/quota on")
            elif line == "8":
                room.handle("/memory")
                print("输入新记忆，或输入 -编号 移除，回车返回")
                self.action = "memory"
            elif line in ("7", "9"):
                if room.deadline is not None or (line == "9" and len(room.team) < 2):
                    print("需团队空闲，跨成员交接至少需两位成员")
                    return True
                self.members = {str(i): n for i, n in enumerate(room.team, 1)}
                for k, n in self.members.items():
                    row = room.stats[n]
                    print(f"  {k}  {n}  ·  {row['model'] or 'CLI 默认'}  ·  强度 {row['effort'] or '默认'}")
                self.action = "model-member" if line == "7" else "source"
                print("选择要设置的成员" if line == "7" else "选择交出工作的成员")
            elif line == "5":
                print(room.path)
                if runtime.WINDOWS:
                    os.startfile(room.path)
            elif line:
                print("请输入菜单编号。已回到聊天，未发送消息。")
            return True
        if not line:
            self.action = "menu"
            self.actions(room)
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
            info = adapters.selected(name)
            print(name, info["version"], info["source"], binary, flush=True)
            if name=="dsh":
                print("  使用 DeepSeek Harness 登录，实际状态以首次调用为准")
                continue
            args = {"codex": ["login", "status"], "agy": ["login", "--status"],
                    "claude": ["auth", "status"]}[name]
            try:
                result = subprocess.run(adapters.launch(binary)+args, capture_output=True,
                                        stdin=subprocess.DEVNULL, timeout=15)
                print("  已登录" if result.returncode == 0 else "  登录未确认，请检查网络和账号")
            except subprocess.TimeoutExpired:
                print("  登录检查超时")

        for row in self.app.providers.external_versions():
            print(row.get("label", row["provider"]), row["version"], row["path"], row["status"])

    def mcp(self):
        provider = self.pick(["通用配置（本机 stdio）", "codex", "agy", "claude"], "MCP 客户端")
        if not provider:
            return
        if provider == "通用配置（本机 stdio）":
            print("请合并到可信客户端的 MCP 设置。启用后可读写房间、启动计费任务。")
            return self.app.register("generic", False)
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
                recent = self.recent if any(p.name == self.recent for p in rooms) else (
                    rooms[0].name if rooms else None)
                self.home(rooms, recent)
                line = self.ask("  回车继续" if recent else "  回车新建群聊")
                shortcuts = {"/new": "1", "/resume": "2", "/usage": "6", "/quota": "6",
                             "/model": "7", "/memory": "8", "/handoff": "9", "/exit": "0"}
                line = shortcuts.get(line, line)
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
                elif line == "/update":
                    releases.refresh(force=True)
                    print("已启动检查，输入 /versions 查看进度")
                elif line == "/versions":
                    for row in releases.info():
                        print(row.get("label", row["provider"]), row["version"], row["source"], row["path"], row["status"])
                elif line in ("w", "/web"):
                    subprocess.Popen(runtime.program()+["--web"], **runtime.detached(),
                                     env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"))
                elif line == "6":
                    print("正在查询本机订阅额度…", flush=True)
                    print(subscriptions.report({p: p for p in (*self.app.PROVIDERS, *self.app.providers.discovered())}))
                elif line in ("7", "8", "9"):
                    if recent:
                        self.enter(recent, shortcut=line)
                    else:
                        print("请先新建群聊。")
                elif line in ("/", "/help", "?"):
                    print("  /versions 当前 CLI   /update 检查更新")
                    print("  /new 新建   /resume 房间列表   /usage 订阅额度   /exit 退出")
                    print("  当前房间   /model 成员模型   /memory 公共记忆   /handoff 交接")
                else:
                    print("请输入菜单编号。")
            except (EOFError, KeyboardInterrupt):
                break
            except (OSError, ValueError, SystemExit, RuntimeError, sqlite3.Error, subprocess.TimeoutExpired) as exc:
                print("操作未完成", exc)
        return 0
