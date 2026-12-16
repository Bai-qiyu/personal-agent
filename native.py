"""One subprocess per web turn. JSON-RPC decisions return to the requesting process."""
import json
import secrets
import subprocess
import threading
import time

import adapters
import runtime
import member_mcp


def choices(method, params):
    """Map supported native decisions to the original wire values."""
    if method == "session/request_permission":
        labels = {"allow_once": "允许一次", "reject_once": "拒绝",
                  "allow_always": "始终允许", "reject_always": "始终拒绝"}
        options = {}
        for i, item in enumerate(params.get("options", [])):
            kind, key = item.get("kind"), item.get("optionId")
            if kind in labels and isinstance(key, str) and key:
                label = labels[kind]
                if label in options:
                    label += f" · {i+1} {item.get('name', key)}"
                options[label] = dict(outcome=dict(outcome="selected", optionId=key))
        options["取消请求"] = dict(outcome=dict(outcome="cancelled"))
        return options
    if method == "mcpServer/elicitation/request":
        answers = {"拒绝": dict(action="decline", content=None, _meta=None),
                   "取消请求": dict(action="cancel", content=None, _meta=None)}
        schema = params.get("requestedSchema") or {}
        if params.get("mode") == "form" and not schema.get("required"):
            answers["允许一次"] = dict(action="accept", content={}, _meta=None)
            meta = params.get("_meta") or {}
            if meta.get("codex_approval_kind") == "mcp_tool_call":
                for scope, label in [("session", "会话内允许"), ("always", "始终允许")]:
                    if scope in (meta.get("persist") or []):
                        answers[label] = dict(action="accept", content={}, _meta=dict(persist=scope))
        return answers
    if method == "item/permissions/requestApproval":
        requested = params.get("permissions") or {}
        answers = {"拒绝": dict(permissions={}, scope="turn")}
        if requested and set(requested) <= {"fileSystem", "network"}:
            answers["允许本轮所列权限"] = dict(permissions=requested, scope="turn")
            answers["会话内允许所列权限"] = dict(permissions=requested, scope="session")
        return answers
    if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
        allowed = params.get("availableDecisions")
        if allowed is None:
            allowed = ["accept", "acceptForSession", "decline", "cancel"]
            if params.get("proposedExecpolicyAmendment"):
                allowed.append({"acceptWithExecpolicyAmendment": {
                    "execpolicy_amendment": params["proposedExecpolicyAmendment"]}})
            for rule in params.get("proposedNetworkPolicyAmendments") or []:
                allowed.append({"applyNetworkPolicyAmendment": {"network_policy_amendment": rule}})
        labels = {"accept": "允许一次", "acceptForSession": "会话内允许",
                  "decline": "拒绝", "cancel": "取消本轮"}
        answers = {}
        for key in allowed:
            if isinstance(key, str) and key in labels:
                answers[labels[key]] = dict(decision=key)
            elif isinstance(key, dict) and set(key) in ({"acceptWithExecpolicyAmendment"},
                                                       {"applyNetworkPolicyAmendment"}):
                label = "保存规则 · " + json.dumps(next(iter(key.values())), ensure_ascii=False)
                answers[label] = dict(decision=key)
        return answers
    return {}


def board_operation(method, params):
    if method == "mcpServer/elicitation/request" and params.get("serverName") == "room_board":
        meta = params.get("_meta") or {}
        if meta.get("codex_approval_kind") == "mcp_tool_call":
            return meta.get("tool_name")
    if method == "session/request_permission":
        name = params.get("toolCall", {}).get("name", "")
        if name.startswith("mcp_room_board_"):
            return name[len("mcp_room_board_"):]


class NativeTurn:
    def __init__(self, room, member, binary, provider, ids, options, url, policy):
        self.name = member["name"]
        self.provider = provider
        self.number = member["turns"] + 1
        self.ids = ids
        self.prior_note, self.prior_task = member["seen_note"], member["seen_task"]
        self.expected = member["session"]
        self.session = self.turn_id = None
        self.started = time.monotonic()
        self.progress = "连接原生客户端"
        self.error = self.reply = ""
        self.complete = False
        self.usage = {}
        self.pending = {}
        self.policy = policy
        self.trust_board = False
        self.denied = False
        self.lock = threading.RLock()
        self.token = secrets.token_urlsafe(32)
        self.folder = str((room / "workspace" / self.name).resolve())
        self.options = options.copy()
        self.url = url
        self.serial = 0
        self.files = {}
        self.prompt = adapters.prompt_for(provider, self.name, room, ids, native=True)
        env = dict(adapters.cli_env(binary), PERSONAL_AGENT_CHILD="1", PYTHONUTF8="1")
        env["NO_PROXY"] = env["no_proxy"] = "127.0.0.1,localhost," + env.get("NO_PROXY", "")
        cmd = adapters.launch(binary)
        if provider == "codex":
            env["PA_BOARD_TOKEN"] = self.token
            cmd += ["app-server", "-c", f'mcp_servers.room_board.url="{url}"',
                    "-c", 'mcp_servers.room_board.bearer_token_env_var="PA_BOARD_TOKEN"',
                    "-c", "mcp_servers.room_board.required=true"]
        else:
            cmd += ["acp", "--process-per-session", "--sandbox"]
        with (room / "logs" / (self.name + ".err")).open("ab") as err:
            self.proc = subprocess.Popen(cmd, cwd=self.folder, env=env, stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=err, **runtime.detached())
        self.reader = threading.Thread(target=self.run, daemon=True)
        self.reader.start()

    def send(self, **packet):
        with self.lock:
            self.proc.stdin.write(json.dumps(dict(jsonrpc="2.0", **packet)).encode() + b"\n")
            self.proc.stdin.flush()

    def approvals(self):
        with self.lock:
            return [row for row, _, _ in self.pending.values()]

    def decide(self, key, label):
        with self.lock:
            record = self.pending.get(key)
            if not record or label not in record[2] or self.proc.poll() is not None:
                raise ValueError("审批已失效或选项不可用")
            _, request, answers = self.pending.pop(key)
            if label == "本次调用允许常规看板操作":
                self.trust_board = True
            if label in ("拒绝", "始终拒绝", "取消请求", "取消本轮"):
                self.denied = True
            self.send(id=request, result=answers[label])

    def request(self, packet):
        method, p, request = packet["method"], packet.get("params") or {}, packet["id"]
        valid = (self.provider == "agy" and method == "session/request_permission"
                 and self.session and p.get("sessionId") == self.session) or (
                 self.provider == "codex" and self.session
                 and p.get("threadId") == self.session
                 and (not self.turn_id or not p.get("turnId") or p.get("turnId") == self.turn_id))
        answers = choices(method, p) if valid else {}
        if not answers:
            self.send(id=request, error={"code": -32601, "message": "Unsupported request"})
            return
        op = board_operation(method, p)
        regular = op in ("read", "write", "claim", "create", "done", "release", "wait", "discover")
        if (self.policy != "ask" and isinstance(op, str) and op in member_mcp.TOOLS
                and "允许一次" in answers):
            self.send(id=request, result=answers["允许一次"])
            return
        if self.policy == "trusted":
            # Choose the shortest grant on every request. Never fabricate form
            # responses or persist a rule when only a permanent grant is available.
            choice = None
            if method == "item/permissions/requestApproval":
                choice = "允许本轮所列权限"
            elif method == "mcpServer/elicitation/request":
                if (p.get("_meta") or {}).get("codex_approval_kind") == "mcp_tool_call":
                    choice = "允许一次"
            elif method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval",
                            "session/request_permission"):
                choice = "允许一次" if "允许一次" in answers else "会话内允许"
            if choice in answers:
                self.send(id=request, result=answers[choice])
                return
        if regular and "允许一次" in answers:
            if self.trust_board:
                self.send(id=request, result=answers["允许一次"])
                return
            answers["本次调用允许常规看板操作"] = answers["允许一次"]
        details = dict(p)
        if p.get("itemId") in self.files:
            details["changes"] = self.files[p["itemId"]]
        card = dict(id=secrets.token_hex(16), member=self.name, method=method,
                    cwd=p.get("cwd") or self.folder, details=details, options=list(answers))
        with self.lock:
            self.pending[card["id"]] = (card, request, answers)

    def receive(self, expected=None):
        for line in self.proc.stdout:
            msg = json.loads(line)
            method = msg.get("method")
            if not method and msg.get("id") == expected and expected is not None:
                if "error" in msg:
                    raise RuntimeError(str(msg["error"].get("message", "协议错误"))[:300])
                return msg.get("result") or {}
            if not method:
                continue
            if "id" in msg:
                self.request(msg)
                continue
            p = msg.get("params") or {}
            if method == "serverRequest/resolved":
                with self.lock:
                    self.pending = {k: v for k, v in self.pending.items() if v[1] != p.get("requestId")}
            if method == "session/update" and self.session and p.get("sessionId") == self.session:
                update = p["update"]
                if update.get("sessionUpdate") == "agent_message_chunk":
                    self.reply += update.get("content", {}).get("text", "")
            if self.provider != "codex" or not self.session or p.get("threadId") != self.session:
                continue
            item = p.get("item") or {}
            if method == "turn/started":
                self.turn_id = p["turn"]["id"]
            elif method == "item/started" and item.get("type") == "fileChange":
                self.files[item["id"]] = item.get("changes", [])
            elif method == "item/completed" and item.get("type") == "agentMessage":
                if item.get("phase") != "commentary":
                    self.reply = item.get("text", "")
            elif method == "thread/tokenUsage/updated":
                u = p["tokenUsage"]["total"]
                self.usage = adapters.usage_snapshot("codex", dict(input_tokens=u.get("inputTokens"),
                    output_tokens=u.get("outputTokens"), cached_input_tokens=u.get("cachedInputTokens")))
            elif method == "turn/completed" and p["turn"].get("id") == self.turn_id:
                if p["turn"]["status"] != "completed":
                    raise RuntimeError(str(p["turn"].get("error") or p["turn"]["status"]))
                self.complete = True
                if expected is None:
                    return
        raise RuntimeError("原生协议连接中断，请检查成员日志和 CLI 版本")

    def call(self, method, **params):
        self.serial += 1
        self.send(id=self.serial, method=method, params=params)
        return self.receive(self.serial)

    def bind(self, sid):
        if not sid or (self.expected and sid != self.expected):
            raise RuntimeError("原生会话 ID 不匹配，已停止")
        self.session = sid
        self.progress = "正在工作"

    def codex(self):
        self.call("initialize", clientInfo=dict(name="personal_agent", version="1.0"))
        self.send(method="initialized", params={})
        config = dict(cwd=self.folder, approvalPolicy="on-request",
                      approvalsReviewer="user", sandbox="workspace-write")
        if self.options.get("model"):
            config["model"] = self.options["model"]
        if self.expected:
            data = self.call("thread/resume", threadId=self.expected, **config)
        else:
            data = self.call("thread/start", **config)
        self.bind(data["thread"]["id"])
        start = self.call("turn/start", threadId=self.session, effort=self.options.get("effort"),
                          input=[dict(type="text", text=self.prompt, text_elements=[])])
        self.turn_id = start["turn"]["id"]
        if not self.complete:
            self.receive()

    def agy(self):
        init = self.call("initialize", protocolVersion=1, clientCapabilities={})
        if not init["agentCapabilities"].get("mcpCapabilities", {}).get("http"):
            raise RuntimeError("当前 AGY 不支持 HTTP MCP，请更新 CLI")
        server = dict(type="http", name="room_board", url=self.url,
                      headers=[dict(name="Authorization", value="Bearer " + self.token)])
        args = dict(cwd=self.folder, mcpServers=[server],
                    _meta={"antigravity": {"eagerMcpServers": ["room_board"]}})
        if self.expected:
            data = self.call("session/load", sessionId=self.expected, **args)
        else:
            data = self.call("session/new", **args)
        self.bind(data.get("sessionId", self.expected))
        for key, value in [("model", self.options.get("model")),
                           ("thought_level", self.options.get("effort")), ("mode", "default")]:
            if value:
                self.call("session/set_config_option", sessionId=self.session, configId=key, value=value)
        self.reply = ""
        data = self.call("session/prompt", sessionId=self.session,
                         prompt=[dict(type="text", text=self.prompt)])
        if data.get("stopReason") != "end_turn":
            raise RuntimeError("AGY 停止：" + str(data.get("stopReason")))
        self.complete = True

    def run(self):
        try:
            self.codex() if self.provider == "codex" else self.agy()
            if not self.reply.strip():
                raise RuntimeError("原生客户端未返回文字，请查看成员日志")
        except Exception as exc:
            self.error = str(exc).replace(self.token, "[redacted]")[:300]
        finally:
            with self.lock:
                self.pending.clear()
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=2)
            except (OSError, subprocess.TimeoutExpired):
                if self.proc.poll() is None:
                    adapters.terminate({self.name: self.proc})
            self.proc.stdout.close()

    def update(self, finished):
        if finished:
            self.reader.join(timeout=2)
            if self.reader.is_alive() or not (self.complete or self.error):
                self.error = "原生客户端退出，结果未确认"
