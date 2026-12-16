"""Local provider discovery. Room data can select an ID, never a command."""
import json
import os
from pathlib import Path
import re
import stat

import adapters
import releases

LABELS = {"codex": "Codex", "agy": "AGY", "claude": "Claude Code", "dsh": "DeepSeek Harness"}
LOCAL = re.compile(r"local_[a-z][a-z0-9_]{0,23}")
CONFIG = Path.home() / ".config/personal-agent/agents.json"


def profiles():
    """Read the user's fixed argv lists outside the writable room directory."""
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError
        for key, argv in data.items():
            if (not LOCAL.fullmatch(key) or not isinstance(argv, list) or not argv
                    or not all(isinstance(a, str) and "\0" not in a for a in argv)
                    or not Path(argv[0]).is_absolute()
                    or Path(argv[0]).suffix.lower() in (".cmd", ".bat")):
                raise ValueError
        return data
    except FileNotFoundError:
        return {}
    except (ValueError, OSError, RecursionError) as exc:
        raise RuntimeError("请检查 ~/.config/personal-agent/agents.json 的格式和可执行文件路径") from exc


def executable(path):
    try:
        return stat.S_ISREG(Path(path).stat().st_mode) and os.access(path, os.X_OK)
    except OSError:
        return False


def local_command(provider):
    argv = profiles().get(provider)
    if not argv or not executable(argv[0]):
        raise RuntimeError(f"{provider} 未配置或程序不可执行，请检查 agents.json")
    return argv


def available():
    """Show candidates without starting CLI processes or exposing local paths."""
    result = []
    for name in releases.PROVIDERS:
        found = any(executable(path) or (path.suffix.lower() == ".py" and path.is_file()) for path, _ in adapters.candidates(name))
        result.append(dict(provider=name, label=LABELS[name], detected=found, native=True))
    warning = ""
    try:
        for name, argv in profiles().items():
            found = executable(argv[0])
            result.append(dict(provider=name, label=name, detected=found, native=False))
    except RuntimeError as exc:
        warning = str(exc)
    return dict(providers=result, warning=warning)
