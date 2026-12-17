"""Managed CLIs live separately from package managers, extensions and rooms."""
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import sys
import tarfile
import tempfile
import threading
import time
import urllib.request

import runtime

ROOT = Path.home()/".local/share/personal-agent/cli"
REGISTRY = "https://registry.npmjs.org/"
AGY = "https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/"
GOOGLE = "https://storage.googleapis.com/antigravity-public/antigravity-cli/"
PACKAGES = {"codex": "@openai/codex", "claude": "@anthropic-ai/claude-code"}
PROVIDERS = ("codex", "agy", "claude", "dsh")
STABLE = re.compile(r"\d+\.\d+\.\d+")
SUFFIX = ".exe" if runtime.WINDOWS else ""
ARCH = {"x86_64":"x64","amd64":"x64","aarch64":"arm64","arm64":"arm64"}.get(platform.machine().lower())


def metadata(url):
    with urllib.request.urlopen(url, timeout=15) as response:
        return json.loads(response.read(2**20))


def release(provider, target=sys.platform, arch=ARCH):
    if not arch or target not in ("linux","win32","darwin"):
        raise ValueError("暂不支持此平台的自动更新")
    if provider=="agy":
        name = "windows" if target=="win32" else target
        info = metadata(AGY+name+"_"+("amd64" if arch=="x64" else arch)+".json")
        version, url = info["version"], info["url"]
        digest = bytes.fromhex(info["sha512"])
        if not url.startswith(GOOGLE):
            raise ValueError("未知 AGY 来源")
    else:
        package = PACKAGES[provider].replace("/", "%2f")
        version = metadata(REGISTRY+package+"/latest")["version"]
        if not STABLE.fullmatch(version):
            raise ValueError("稳定版版本号异常")
        platform_id = target+"-"+arch
        endpoint = (package+"/"+version+"-"+platform_id if provider=="codex"
                    else package+"-"+platform_id+"/"+version)
        dist = metadata(REGISTRY+endpoint)["dist"]
        url = dist["tarball"]
        if not url.startswith(REGISTRY+PACKAGES[provider]) or not dist["integrity"].startswith("sha512-"):
            raise ValueError("发布来源或摘要异常")
        digest = base64.b64decode(dist["integrity"][7:],validate=True)
    if not STABLE.fullmatch(version) or len(digest)!=64:
        raise ValueError("发布清单异常")
    return version, url, digest


def download(path, url, digest, progress=None):
    """Bound each transfer. Retry truncated parts, verify the entire artifact."""
    import http.client
    import queue
    block = 4*1024**2
    limit = 1024**3
    def request(start, end):
        req = urllib.request.Request(url, headers={"Range":f"bytes={start}-{end}"})
        return urllib.request.urlopen(req, timeout=60)
    with request(0,0) as response:
        if response.status==200:
            with path.open("xb") as out:
                while chunk := response.read(1024**2):
                    if out.tell()+len(chunk)>limit:
                        raise ValueError("下载过大")
                    out.write(chunk)
            size=0
        else:
            match=re.fullmatch(r"bytes 0-0/(\d+)",response.getheader("Content-Range",""))
            if not match or not 0<int(match[1])<=limit:
                raise ValueError("发布文件长度异常")
            size=int(match[1])
            response.read(1)
    if size:
        with path.open("xb") as out:
            out.truncate(size)
        def part(start):
            end=min(size,start+block)-1
            for attempt in range(3):
                try:
                    with request(start,end) as response:
                        if response.getheader("Content-Range") != f"bytes {start}-{end}/{size}":
                            raise ValueError("下载范围异常")
                        payload=response.read(end-start+1)
                        if len(payload)!=end-start+1:
                            raise OSError("分段下载不完整")
                        with path.open("r+b") as out:
                            out.seek(start)
                            out.write(payload)
                    return
                except (OSError, ValueError, http.client.HTTPException):
                    if attempt==2:
                        raise
                    time.sleep(1+attempt)
        completed = 0
        lock = threading.Lock()
        jobs = queue.Queue()
        errors = queue.Queue()
        for start in range(0,size,block):
            jobs.put(start)

        def worker():
            nonlocal completed
            while errors.empty():
                try:
                    start = jobs.get_nowait()
                except queue.Empty:
                    return
                try:
                    part(start)
                    with lock:
                        completed += min(block,size-start)
                        if progress:
                            progress(completed*100//size)
                except Exception as exc:
                    errors.put(exc)
        threads = [threading.Thread(target=worker,daemon=True) for _ in range(4)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        if not errors.empty():
            raise errors.get()
    verify(path, digest)


def verify(path, digest):
    h=hashlib.sha512()
    with path.open("rb") as src:
        while chunk := src.read(1024**2):
            h.update(chunk)
    if h.digest()!=digest:
        raise ValueError("SHA-512 校验失败")


def binary(provider, root):
    return root/"bin"/(provider+SUFFIX)


def extract(package, provider, root, url):
    exe = binary(provider, root)
    exe.parent.mkdir(parents=True,exist_ok=True)
    if provider=="agy" and not url.split("?")[0].endswith(".tar.gz"):
        package.replace(exe)
    else:
        total = 0
        with tarfile.open(package, mode="r|gz") as archive:
            for entry in archive:
                if not entry.isfile():
                    continue
                parts = PurePosixPath(entry.name).parts
                if provider=="codex":
                    if len(parts)<5 or parts[:2]!=("package","vendor"):
                        continue
                    rel = parts[3:]
                elif provider=="claude" and parts in (("package","claude"+SUFFIX), ("package","bin","claude"+SUFFIX)):
                    rel = ("bin", "claude"+SUFFIX)
                elif provider=="agy" and parts==("antigravity",):
                    rel = ("bin", "agy"+SUFFIX)
                else:
                    continue
                total += entry.size
                if total>1500*1024*1024 or any(not re.fullmatch(r"[A-Za-z0-9_+.-]+",s) or s==".." for s in rel):
                    raise ValueError("压缩包内容异常")
                path = root.joinpath(*rel)
                path.parent.mkdir(parents=True,exist_ok=True)
                with archive.extractfile(entry) as src, path.open("xb") as out:
                    shutil.copyfileobj(src,out,1024*1024)
                path.chmod(0o755)
    exe.chmod(0o755)
    return exe


def version_key(text):
    match = re.search(r"(?<!\d)(\d+)\.(\d+)\.(\d+)(?:-([A-Za-z0-9.-]+))?", text)
    if not match:
        return (-1,)
    pre = match[4]
    suffix = tuple((0,int(p)) if p.isdigit() else (1,p) for p in (pre or "").split("."))
    return (int(match[1]), int(match[2]), int(match[3]), not pre, suffix)


def managed(provider):
    folder = ROOT/provider
    return [binary(provider,p) for p in folder.glob("*") if STABLE.fullmatch(p.name) and not (p/".pending").exists()]


_status = {}
_guard = threading.Lock()
_next_check = 0


def pinned(provider):
    """Keep custom wrappers explicit. A standard installation path is a discovery hint."""
    value = os.getenv(provider.upper()+"_BIN")
    if not value:
        return False
    if os.getenv("PERSONAL_AGENT_PIN_BIN")=="1":
        return True
    home = Path.home()
    standard = {home/".local/bin"/(provider+SUFFIX)}
    if provider=="agy":
        standard.add(home/".gemini/bin"/("agy"+SUFFIX))
        standard.add(home/"AppData/Local/agy/bin/agy.exe")
    if runtime.WINDOWS:
        standard.add(home/"AppData/Roaming/npm"/(provider+".cmd"))
    return Path(value) not in standard


def update(provider, force=False):
    import adapters
    if pinned(provider):
        return "已指定路径"
    try:
        current = adapters.selected(provider)
    except RuntimeError:
        return "未安装"
    if provider=="dsh":
        return "由 DeepSeek Harness 管理更新"
    base = ROOT/provider
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    with runtime.ownership(base) as locked:
        if not locked:
            return "其他窗口正在检查"
        # A previous shutdown may have interrupted a staged, unpublished download.
        for stale in base.glob(".stage-*"):
            if stale.is_dir() and not stale.is_symlink() and time.time()-stale.stat().st_mtime>86400:
                shutil.rmtree(stale, ignore_errors=True)
        stamp = base/"checked"
        if not force and stamp.exists():
            age = time.time() - stamp.stat().st_mtime
            # Filesystem and Python clocks can differ slightly on Windows.
            if -2 <= age < 86400:
                return "最近 24 小时已检查"
        v,url,digest = release(provider)
        target = base/v
        pending = target/".pending"
        if version_key(v)>version_key(current["version"]):
            if target.is_symlink() or (target.exists() and not pending.is_file()):
                if (not target.is_symlink() and
                        adapters.probe_version(str(binary(provider, target))) == v):
                    stamp.touch()
                    return "已是最新或更高版本"
                raise ValueError("同版本目录已存在，保留原文件")
            _status[provider]="正在下载 "+v
            with tempfile.TemporaryDirectory(dir=base, prefix=".stage-") as tmp:
                tmp = Path(tmp)
                archive = tmp/"download"
                def progress(percent):
                    _status[provider]=f"正在下载 {v} · {percent}%"
                download(archive,url,digest,progress)
                _status[provider]="正在验证 "+v
                extract(archive, provider, tmp/"ready", url)
                # Windows can hold a lock on the parent directory after --version.
                # Stage at the final path first. Only remove the marker after validation.
                (tmp/"ready"/".pending").touch()
                if target.exists():
                    if not pending.is_file() or target.is_symlink():
                        raise ValueError("同版本目录已存在，保留原文件")
                    target.rename(tmp/"interrupted")
                for attempt in range(6):
                    try:
                        (tmp/"ready").rename(target)
                        break
                    except PermissionError:
                        if attempt==5:
                            raise
                        time.sleep(.5 * (attempt+1))
                if adapters.probe_version(str(binary(provider,target)))!=v:
                    raise ValueError("新版 CLI 启动验证失败")
                pending.unlink()
            message = "已更新到 "+v
        else:
            message = "已是最新或更高版本"
        stamp.touch()
        return message


def refresh(force=False):
    global _next_check
    if not force and (os.getenv("PERSONAL_AGENT_AUTO_UPDATE")=="0" or time.monotonic() < _next_check):
        return
    if not _guard.acquire(blocking=False):
        return
    _next_check = time.monotonic()+3600

    def check(provider):
        _status[provider]="检查中"
        try:
            _status[provider]=update(provider,force)
        except Exception as exc:
            error = str(exc) if type(exc) is ValueError else type(exc).__name__
            _status[provider]="更新失败，继续使用本机版本 · "+error
    def run():
        try:
            workers=[threading.Thread(target=check,args=(p,),daemon=True) for p in PROVIDERS]
            for thread in workers:
                thread.start()
            for thread in workers:
                thread.join()
        finally:
            _guard.release()
    threading.Thread(target=run,daemon=True).start()


def info(force=False):
    import adapters
    import providers
    rows=[]
    for p in PROVIDERS:
        try:
            current=adapters.selected(p)
        except RuntimeError:
            current={"version":"未安装","path":"","source":""}
        rows.append(dict(current,provider=p,status=_status.get(p,""),checking=_guard.locked()))
    rows.extend(providers.external_versions(force=force))
    return rows
