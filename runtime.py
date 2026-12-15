"""Local startup, network settings and scheduler ownership across platforms."""
from contextlib import contextmanager
import errno
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import urlsplit


FROZEN = bool(getattr(sys, "frozen", False))
WINDOWS = os.name == "nt"
PROXY_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")


def program():
    if FROZEN:
        return [sys.executable]
    return [sys.executable, str(Path(sys.argv[0]).resolve())]


def detached():
    if WINDOWS:
        return {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def valid_room(name):
    return (re.fullmatch(r"[\w-][\w.-]{0,79}", name) and not name.endswith(".")
            and not re.fullmatch(r"(?i:con|prn|aux|nul|com[0-9]|lpt[0-9])", name.split(".")[0]))


@contextmanager
def ownership(room):
    """Keep the lock handle open until the scheduler or probe exits."""
    if WINDOWS:
        import msvcrt
        fd = os.open(room / ".scheduler.lock", os.O_CREAT | os.O_RDWR, 0o600)
    else:
        import fcntl
        fd = os.open(room, os.O_DIRECTORY)
    try:
        try:
            if WINDOWS:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            if exc.errno not in (errno.EACCES, errno.EAGAIN, errno.EDEADLK):
                raise
            yield False
        else:
            yield True
    finally:
        os.close(fd)


def checked_proxy(values):
    if not isinstance(values, dict) or values.keys() - set(PROXY_KEYS):
        raise ValueError("代理配置只支持 HTTP_PROXY、HTTPS_PROXY、ALL_PROXY、NO_PROXY")
    for key, value in values.items():
        if not isinstance(value, str) or not value.strip() or "@" in value:
            raise ValueError("请使用不含账号及密码的代理地址")
        if key != "NO_PROXY":
            url = urlsplit(value)
            if (url.scheme not in ("http", "https", "socks5", "socks5h") or not url.hostname
                    or url.path not in ("", "/") or url.query or url.fragment):
                raise ValueError("代理地址格式无效")
            _ = url.port
    return values


def save_proxy(home):
    values = {key: os.getenv(key.lower()) or os.getenv(key) for key in PROXY_KEYS}
    values = checked_proxy({k: v for k, v in values.items() if v})
    if not values.keys() - {"NO_PROXY"}:
        raise ValueError("当前终端未设置代理")
    home.mkdir(parents=True, exist_ok=True)
    path = home / ".proxy.json"
    if path.is_symlink():
        raise ValueError("代理配置不能是符号链接")
    path.write_text(json.dumps(values, indent=2), encoding="utf-8")
    print(f"已保存本机代理设置 {path}")


def load_proxy(home):
    path = home / ".proxy.json"
    if not path.exists():
        return
    if path.is_symlink():
        raise ValueError("代理配置不能是符号链接")
    saved = checked_proxy(json.loads(path.read_text(encoding="utf-8")))
    for key, value in saved.items():
        if key not in os.environ and key.lower() not in os.environ:
            os.environ[key] = os.environ[key.lower()] = value


def service_program():
    """Pin frozen MCP registrations to a user-owned, versioned copy."""
    if not (WINDOWS and FROZEN):
        return program()
    import hashlib
    import shutil
    import tempfile
    source = Path(sys.executable)
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    folder = Path(os.environ["LOCALAPPDATA"])/"Programs"/"PersonalAgent"/digest[:16]
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "personal-agent.exe"
    if not target.exists():
        with tempfile.NamedTemporaryFile(dir=folder, delete=False) as stream:
            temp = Path(stream.name)
        try:
            shutil.copyfile(source, temp)
            if hashlib.sha256(temp.read_bytes()).hexdigest() != digest:
                raise RuntimeError("复制后校验失败")
            temp.replace(target)
        finally:
            temp.unlink(missing_ok=True)
    if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
        raise RuntimeError("固定目录的程序校验失败，已取消注册")
    return [str(target)]
