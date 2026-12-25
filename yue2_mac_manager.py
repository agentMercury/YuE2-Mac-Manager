#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""YuE2 Mac Manager

在 Apple Silicon Mac 本机管理 mlx-Yue2-3B 8-bit CLI 的依赖、国内镜像、
HTTP 桥接、生成测试、输出文件与卸载。单文件、仅依赖 Python 标准库。

模型下载辅助代码会在项目虚拟环境中执行，因此本模块顶层不导入 tkinter。
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import secrets
import shlex
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

APP_NAME = "YuE2 Mac Manager"
APP_VERSION = "1.0.0"
STATE_DIR_NAME = ".yue2_mac_manager"

# Studio Light 视觉调色板：统一管理界面颜色，页面构建时不得散落颜色字面量。
STUDIO_PALETTE: Dict[str, str] = {
    "bg": "#F3F5F9",
    "surface": "#FFFFFF",
    "surface_alt": "#F8FAFC",
    "border": "#E2E8F0",
    "sidebar": "#0F172A",
    "sidebar_hover": "#172033",
    "sidebar_active": "#1E293B",
    "sidebar_text": "#94A3B8",
    "sidebar_text_active": "#FFFFFF",
    "text": "#0F172A",
    "text_secondary": "#475569",
    "muted": "#64748B",
    "accent": "#F59E0B",
    "accent_hover": "#D97706",
    "accent_active": "#B45309",
    "accent_soft": "#FFF7E6",
    "on_accent": "#1C1204",
    "success": "#047857",
    "success_soft": "#ECFDF5",
    "danger": "#DC2626",
    "danger_hover": "#B91C1C",
    "on_danger": "#FFFFFF",
    "danger_soft": "#FEF2F2",
    "warning": "#B45309",
    "warning_soft": "#FFFBEB",
    "info": "#2563EB",
    "info_soft": "#EFF6FF",
    "terminal_bg": "#0B1220",
    "terminal_border": "#1E293B",
    "terminal_text": "#E2E8F0",
    "terminal_muted": "#94A3B8",
    "terminal_env": "#7DD3FC",
    "terminal_ok": "#4ADE80",
    "terminal_warn": "#FBBF24",
    "terminal_err": "#FB7185",
    "terminal_stderr": "#FCA5A5",
    "success_bright": "#34D399",
    "danger_bright": "#FB7185",
}

STUDIO_FONT_UI_CANDIDATES: Dict[str, List[str]] = {
    "Darwin": ["PingFang SC", "Helvetica Neue", "Helvetica"],
    "Windows": ["Microsoft YaHei UI", "Segoe UI", "Arial"],
    "Linux": ["Noto Sans CJK SC", "DejaVu Sans", "Arial"],
}
STUDIO_FONT_MONO_CANDIDATES: Dict[str, List[str]] = {
    "Darwin": ["SF Mono", "Menlo", "Monaco"],
    "Windows": ["Cascadia Mono", "Consolas", "Courier New"],
    "Linux": ["DejaVu Sans Mono", "monospace"],
}

NAV_PAGE_TITLES: Dict[str, Tuple[str, str]] = {
    "overview": ("工作台", "mlx-Yue2-3B 8-bit CLI · Apple Silicon 原生音乐生成"),
    "mirrors": ("网络与镜像", "配置、测试与回退国内镜像，保持可复制的官方源兜底"),
    "deps": ("依赖管理", "十项运行时组件的状态、路径、版本与单项操作"),
    "bridge": ("HTTP 桥接", "启动本地生成服务，管理 PID、Token、地址与日志"),
    "generate": ("生成测试", "提交风格与歌词，轮询任务并下载完成的音频"),
    "outputs": ("输出目录", "浏览、播放、复制与清理 CLI 与桥接任务的音频"),
    "logs": ("日志", "查看命令、环境变量、输出、退出码与错误原因"),
    "uninstall": ("卸载", "按明确范围安全删除文件，危险操作不可撤销"),
}
AUDIO_EXTS = (".flac", ".wav", ".mp3", ".m4a", ".ogg")
ACTIVE_JOB_STATUSES = ("queued", "running")
REQUIRED_DEP_IDS = (
    "uv", "python312", "git", "repo", "venv", "ar8bit", "nar_bf16", "vae", "bridge_script",
)
DEPENDENCY_ORDER = REQUIRED_DEP_IDS + ("ffmpeg",)

PYPI_OFFICIAL = "https://pypi.org/simple"
PYPI_MIRROR_DEFAULT = "https://pypi.tuna.tsinghua.edu.cn/simple"
HF_OFFICIAL = "https://huggingface.co"
HF_MIRROR_DEFAULT = "https://hf-mirror.com"
GITHUB_OFFICIAL_PREFIX = "https://github.com/"
GITHUB_MIRROR_DEFAULT = "https://ghfast.top/"
REPO_OFFICIAL_URL = "https://github.com/vanch007/mlx-Yue.git"
REPO_ARCHIVE_URL = "https://github.com/vanch007/mlx-Yue/archive/refs/heads/main.tar.gz"
GITHUB_EXTRA_MIRRORS = ["https://gh-proxy.com/", "https://ghproxy.net/", "https://github.moeyy.xyz/"]
GITHUB_PRESET_MIRRORS = [GITHUB_MIRROR_DEFAULT] + [p for p in GITHUB_EXTRA_MIRRORS if p.rstrip("/") != GITHUB_MIRROR_DEFAULT.rstrip("/")]
HF_REPO_ID = "vanch007/mlx-Yue2-3B"
BREW_OFFICIAL_REMOTE = "https://github.com/Homebrew/brew.git"
CORE_OFFICIAL_REMOTE = "https://github.com/Homebrew/homebrew-core.git"
BREW_MIRROR_DEFAULT = "https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/brew.git"
CORE_MIRROR_DEFAULT = "https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/homebrew-core.git"

MANAGED_ENV_KEYS = (
    "PIP_INDEX_URL", "UV_INDEX_URL", "UV_DEFAULT_INDEX", "UV_PYTHON_INSTALL_MIRROR",
    "HF_ENDPOINT", "HOMEBREW_BREW_GIT_REMOTE", "HOMEBREW_CORE_GIT_REMOTE",
)

# mlx-yue 的 verify_conversion() 会严格校验转换目录的完整文件集合，
# 因此必须下载 conversion.json 声明的全部文件（含 ar-bf16 与许可证）。
# VAE 必须放在转换目录之外，避免被 verify_conversion() 判定为 unexpected 子目录。
MODEL_PATTERNS: Dict[str, List[str]] = {
    "ar8bit": [
        "LICENSE", "THIRD_PARTY_NOTICES.md", "ar-8bit.safetensors", "ar-bf16.safetensors",
        "config.json", "licenses/SnakeBeta-NVIDIA-MIT.txt", "licenses/stable-audio-tools-MIT.txt",
        "nar-bf16.safetensors", "qwen.tiktoken", "conversion.json",
    ],
    "nar_bf16": [
        "nar-bf16.safetensors", "config.json", "conversion.json",
    ],
    "vae": [
        "vae/model.safetensors", "vae/config.json", "vae/weights_manifest.json",
        "vae/LICENSE", "vae/THIRD_PARTY_NOTICES.md",
        "vae/licenses/SnakeBeta-NVIDIA-MIT.txt", "vae/licenses/stable-audio-tools-MIT.txt",
    ],
}
MODEL_REQUIRED_FILES = [
    "LICENSE", "THIRD_PARTY_NOTICES.md", "ar-8bit.safetensors", "ar-bf16.safetensors",
    "config.json", "licenses/SnakeBeta-NVIDIA-MIT.txt", "licenses/stable-audio-tools-MIT.txt",
    "nar-bf16.safetensors", "qwen.tiktoken", "conversion.json",
]

tk = None
ttk = None
messagebox = None
filedialog = None
simpledialog = None


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def now_clock() -> str:
    return datetime.now().strftime("%H:%M:%S")


def format_size(num: Optional[int]) -> str:
    if num is None:
        return "—"
    try:
        value = float(max(0, int(num)))
    except Exception:
        return "—"
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} B"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return "—"


def format_mtime(ts: float) -> str:
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return "—"


def redact_text(text: str, secret_values: Iterable[str]) -> str:
    out = str(text)
    for secret in sorted({str(s) for s in secret_values if s and len(str(s)) >= 3}, key=len, reverse=True):
        out = out.replace(secret, "***")
    out = re.sub(r"(MLX_YUE_TOKEN\s*=\s*)[^\s'\"]+", r"\1***", out)
    out = re.sub(r"(Authorization\s*[:=]\s*Bearer\s+)[^\s'\"]+", r"\1***", out, flags=re.IGNORECASE)
    return out


def tail_file(path: Path, max_lines: int = 200) -> str:
    try:
        data = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = data.splitlines()
    return "\n".join(lines[-max_lines:])


def atomic_write_text(path: Path, text: str, mode: int = 0o600) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.chmod(tmp_name, mode)
        except OSError:
            pass
        os.replace(tmp_name, path)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass


def atomic_write_json(path: Path, obj: Any, mode: int = 0o600) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=2) + "\n", mode=mode)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sanitize_model_dir_for_mlx_yue(model_dir: Path, vae_dir: Optional[Path], logger: AppLogger) -> None:
    """清理上游 verify_conversion() 不接受的多余文件（.DS_Store / .cache / 已迁移的旧 vae/）。"""
    model_dir = Path(model_dir).expanduser()
    if not model_dir.is_dir():
        return
    removed = 0
    for root, dirs, files in os.walk(model_dir, topdown=False):
        current = Path(root)
        for name in files:
            if name == ".DS_Store":
                try:
                    (current / name).unlink()
                    removed += 1
                except OSError:
                    pass
        keep_dirs = []
        for name in dirs:
            path = current / name
            if name == ".cache":
                shutil.rmtree(path, ignore_errors=True)
                removed += 1
                continue
            if name == "vae" and current == model_dir:
                migrated_ok = bool(
                    vae_dir is not None
                    and vae_dir.is_dir()
                    and (vae_dir / "model.safetensors").is_file()
                    and (vae_dir / "config.json").is_file()
                )
                if migrated_ok:
                    shutil.rmtree(path, ignore_errors=True)
                    removed += 1
                    logger.log(f"已清理迁移后的旧 VAE 目录：{path}", "INFO")
                    continue
                logger.log(f"发现旧 VAE 目录 {path}，但新 VAE 目录尚不完整，暂不删除以免丢数据。", "WARN")
            keep_dirs.append(name)
        dirs[:] = keep_dirs
    if removed:
        logger.log(f"已清理模型目录 {model_dir} 中 {removed} 个上游校验不允许的残留项（.DS_Store/.cache/旧 vae）。", "OK")


def bundled_bridge_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "mlx_yue_http_server.py"
    return Path(__file__).resolve().parent / "mlx_yue_http_server.py"


def bundled_runner_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "mlx_yue_runner.py"
    return Path(__file__).resolve().parent / "mlx_yue_runner.py"


def bundled_sitecustomize_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "sitecustomize.py"
    return Path(__file__).resolve().parent / "sitecustomize.py"


def bundled_icon_path() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(getattr(sys, "_MEIPASS")) / "AppIcon_1024.png"
    return Path(__file__).resolve().parent / "AppIcon_1024.png"


def add_tool_paths(env: Dict[str, str], home: Path, project_dir: Optional[Path] = None) -> Dict[str, str]:
    result = dict(env)
    additions: List[str] = [str(home / ".local" / "bin")]
    if project_dir is not None:
        additions.append(str(Path(project_dir) / ".venv" / "bin"))
    additions.extend(["/opt/homebrew/bin", "/usr/local/bin"])
    existing = [p for p in str(result.get("PATH", "")).split(os.pathsep) if p]
    merged: List[str] = []
    for item in additions + existing:
        if item and item not in merged:
            merged.append(item)
    result["PATH"] = os.pathsep.join(merged)
    return result


class AppLogger:
    """线程安全日志：同时追加到 gui.log 并推送界面队列，敏感值统一脱敏。"""

    def __init__(self, path: Path, sink: Optional[Callable[[str], None]] = None,
                 secrets_: Optional[Iterable[str]] = None):
        self.path = Path(path)
        self.sink = sink
        self._lock = threading.RLock()
        self._secrets = {str(s) for s in (secrets_ or []) if s}

    def set_secrets(self, values: Iterable[str]) -> None:
        with self._lock:
            self._secrets = {str(v) for v in values if v}

    def redact(self, text: str) -> str:
        with self._lock:
            return redact_text(text, tuple(self._secrets))

    def log(self, message: Any, level: str = "INFO") -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with self._lock:
            safe = self.redact(str(message))
            lines = safe.splitlines() or [""]
            block = "\n".join(f"[{stamp}] [{level}] {line}" for line in lines) + "\n"
            # 配置目录可能随完整卸载被删除；此时只推送界面，不擅自重新创建项目目录。
            try:
                if self.path.parent.is_dir():
                    with open(self.path, "a", encoding="utf-8") as handle:
                        handle.write(block)
            except OSError:
                pass
            if self.sink is not None:
                try:
                    self.sink(block)
                except Exception:
                    pass


@dataclass
class ProbeResult:
    ok: bool
    detail: str
    latency_ms: int = 0
    status_code: int = 0


@dataclass
class MirrorConfig:
    use_domestic_mirrors: bool = True
    fallback_to_official: bool = True
    pypi_index_url: str = PYPI_MIRROR_DEFAULT
    hf_endpoint: str = HF_MIRROR_DEFAULT
    github_mirror_prefix: str = GITHUB_MIRROR_DEFAULT
    brew_git_remote: str = BREW_MIRROR_DEFAULT
    brew_core_remote: str = CORE_MIRROR_DEFAULT
    uv_python_mirror: str = ""

    # 官方安装脚本地址（不属于 PyPI 镜像范围）；只由 DepManager 引用。
    UV_INSTALL_URL = "https://astral.sh/uv/install.sh"

    @classmethod
    def from_config(cls, cfg: Dict[str, Any]) -> "MirrorConfig":
        return cls(
            use_domestic_mirrors=bool(cfg.get("use_domestic_mirrors", True)),
            fallback_to_official=bool(cfg.get("fallback_to_official", True)),
            pypi_index_url=str(cfg.get("pypi_index_url", PYPI_MIRROR_DEFAULT) or "").strip(),
            hf_endpoint=str(cfg.get("hf_endpoint", HF_MIRROR_DEFAULT) or "").strip(),
            github_mirror_prefix=str(cfg.get("github_mirror_prefix", GITHUB_MIRROR_DEFAULT) or "").strip(),
            brew_git_remote=str(cfg.get("brew_git_remote", BREW_MIRROR_DEFAULT) or "").strip(),
            brew_core_remote=str(cfg.get("brew_core_remote", CORE_MIRROR_DEFAULT) or "").strip(),
            uv_python_mirror=str(cfg.get("uv_python_mirror", "") or "").strip(),
        )

    def env(self, official: bool = False) -> Dict[str, str]:
        """生成托管网络环境变量。official=True 强制使用官方源。"""
        env = {k: v for k, v in os.environ.items() if k not in MANAGED_ENV_KEYS}
        domestic = self.use_domestic_mirrors and not official
        pypi = (self.pypi_index_url or PYPI_OFFICIAL) if domestic else PYPI_OFFICIAL
        hf = (self.hf_endpoint.rstrip("/") or HF_OFFICIAL) if domestic else HF_OFFICIAL
        env["PIP_INDEX_URL"] = pypi
        env["UV_INDEX_URL"] = pypi
        env["UV_DEFAULT_INDEX"] = pypi
        env["HF_ENDPOINT"] = hf
        if domestic:
            if self.brew_git_remote:
                env["HOMEBREW_BREW_GIT_REMOTE"] = self.brew_git_remote
            if self.brew_core_remote:
                env["HOMEBREW_CORE_GIT_REMOTE"] = self.brew_core_remote
            if self.uv_python_mirror:
                env["UV_PYTHON_INSTALL_MIRROR"] = self.uv_python_mirror
        else:
            env["HOMEBREW_BREW_GIT_REMOTE"] = BREW_OFFICIAL_REMOTE
            env["HOMEBREW_CORE_GIT_REMOTE"] = CORE_OFFICIAL_REMOTE
        return env

    def managed_env_vars(self, official: bool = False) -> Dict[str, str]:
        full = self.env(official=official)
        return {k: full[k] for k in MANAGED_ENV_KEYS if k in full}

    def github_candidates(self) -> List[Tuple[str, str, bool]]:
        official = ("GitHub 官方", REPO_OFFICIAL_URL, True)
        if not self.use_domestic_mirrors:
            return [official]
        prefixes: List[str] = []
        primary = self.github_mirror_prefix.strip()
        if primary:
            prefixes.append(primary if primary.endswith("/") else primary + "/")
        for extra in GITHUB_EXTRA_MIRRORS:
            normalized = extra.rstrip("/") + "/"
            if normalized not in prefixes:
                prefixes.append(normalized)
        mirrors = [(f"GitHub 加速前缀 {prefix}", prefix + REPO_OFFICIAL_URL, False) for prefix in prefixes]
        if not mirrors:
            return [official]
        return mirrors + [official] if self.fallback_to_official else mirrors

    def github_archive_candidates(self) -> List[Tuple[str, str, bool]]:
        """tarball 直下通道：不依赖 git，适合 gh 前缀只代理网页下载的情况。"""
        official = ("GitHub 官方归档", REPO_ARCHIVE_URL, True)
        if not self.use_domestic_mirrors:
            return [official]
        prefixes: List[str] = []
        primary = self.github_mirror_prefix.strip()
        if primary:
            prefixes.append(primary if primary.endswith("/") else primary + "/")
        for extra in GITHUB_EXTRA_MIRRORS:
            normalized = extra.rstrip("/") + "/"
            if normalized not in prefixes:
                prefixes.append(normalized)
        mirrors = [(f"GitHub 归档加速 {prefix}", prefix + REPO_ARCHIVE_URL, False) for prefix in prefixes]
        if not mirrors:
            return [official]
        return mirrors + [official] if self.fallback_to_official else mirrors

    def hf_endpoints(self) -> List[Tuple[str, str, bool]]:
        official = ("Hugging Face 官方", HF_OFFICIAL, True)
        if not self.use_domestic_mirrors:
            return [official]
        endpoint = (self.hf_endpoint or HF_OFFICIAL).rstrip("/")
        if endpoint == HF_OFFICIAL.rstrip("/"):
            return [official]
        mirror = (f"Hugging Face 镜像（{endpoint}）", endpoint, False)
        return [mirror, official] if self.fallback_to_official else [mirror]

    def url_help(self) -> str:
        return "请输入以 http:// 或 https:// 开头的完整地址"


def validate_url(value: str, label: str, required: bool = True) -> Optional[str]:
    text = (value or "").strip()
    if not text:
        return f"{label} 不能为空。" if required else None
    parsed = urllib.parse.urlparse(text)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return f"{label} 不是有效的 http(s) 地址：{text}"
    return None


def validate_bridge_fields(cfg: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    host = str(cfg.get("bridge_host", "")).strip()
    if not host or any(ch.isspace() for ch in host):
        errors.append("监听地址不能为空，也不能包含空白字符。")
    try:
        port = int(cfg.get("bridge_port", 0))
        if not 1 <= port <= 65535:
            errors.append("端口必须在 1–65535 之间。")
    except Exception:
        errors.append("端口必须是 1–65535 的整数。")
    token = cfg.get("bridge_token", "")
    if not isinstance(token, str):
        errors.append("Token 必须是文本。")
    elif any(ch in token for ch in ("\n", "\r", "\x00")):
        errors.append("Token 不能包含换行或空字符。")
    return errors


def validate_mirror_fields(cfg: Dict[str, Any]) -> List[str]:
    errors: List[str] = []
    checks = [
        ("pypi_index_url", "PyPI / uv 包索引", True),
        ("hf_endpoint", "Hugging Face Endpoint", True),
        ("github_mirror_prefix", "GitHub 加速前缀", False),
        ("brew_git_remote", "Homebrew BREW 远端", False),
        ("brew_core_remote", "Homebrew CORE 远端", False),
        ("uv_python_mirror", "uv Python 下载镜像", False),
    ]
    for key, label, required in checks:
        err = validate_url(str(cfg.get(key, "") or ""), label, required=required)
        if err:
            errors.append(err)
    return errors


def normalize_mirror_fields(cfg: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(cfg)
    out["use_domestic_mirrors"] = bool(out.get("use_domestic_mirrors"))
    out["fallback_to_official"] = bool(out.get("fallback_to_official"))
    for key in ("pypi_index_url", "hf_endpoint", "github_mirror_prefix", "brew_git_remote",
                "brew_core_remote", "uv_python_mirror"):
        out[key] = str(out.get(key, "") or "").strip()
    prefix = out["github_mirror_prefix"]
    if prefix and not prefix.endswith("/"):
        out["github_mirror_prefix"] = prefix + "/"
    out["hf_endpoint"] = out["hf_endpoint"].rstrip("/")
    out["uv_python_mirror"] = out["uv_python_mirror"].rstrip("/")
    return out


def default_config(home: Optional[Path] = None) -> Dict[str, Any]:
    base = Path(home).expanduser() if home is not None else Path.home()
    project = base / "mlx-Yue"
    model_dir = project / "models" / "mlx-Yue2-3B"
    return {
        "project_dir": str(project),
        "model_dir": str(model_dir),
        "vae_dir": str(model_dir.parent / "mlx-Yue2-3B-vae"),
        "cli_output_dir": str(project / "output"),
        "bridge_jobs_dir": str(project / "mlx_yue_server_jobs"),
        "bridge_host": "0.0.0.0",
        "bridge_port": 8765,
        "bridge_token": secrets.token_urlsafe(24),
    "require_ac": True,
    "memory_budget_gib": None,
    "max_pressure_level": 1,
        "use_domestic_mirrors": True,
        "fallback_to_official": True,
        "pypi_index_url": PYPI_MIRROR_DEFAULT,
        "hf_endpoint": HF_MIRROR_DEFAULT,
        "github_mirror_prefix": GITHUB_MIRROR_DEFAULT,
        "brew_git_remote": BREW_MIRROR_DEFAULT,
        "brew_core_remote": CORE_MIRROR_DEFAULT,
        "uv_python_mirror": "",
    }


def config_path(cfg: Dict[str, Any], key: str) -> Path:
    return Path(str(cfg.get(key, ""))).expanduser()


class ConfigStore:
    def __init__(self, home: Optional[Path] = None, config_dir: Optional[Path] = None):
        self.home = Path(home).expanduser() if home is not None else Path.home()
        if config_dir is not None:
            self.config_dir = Path(config_dir).expanduser()
        else:
            self.config_dir = self.home / "mlx-Yue" / STATE_DIR_NAME
        self.config_path_file = self.config_dir / "config.json"
        self.state_path = self.config_dir / "state.json"
        self.gui_log_path = self.config_dir / "gui.log"
        self.bridge_pid_path = self.config_dir / "bridge.pid"
        self.bridge_log_path = self.config_dir / "bridge.log"

    def ensure_config_dir(self) -> None:
        self.config_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.config_dir, 0o700)
        except OSError:
            pass

    def _backup_corrupt(self, path: Path) -> None:
        try:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            backup = path.with_name(path.name + f".corrupt-{stamp}")
            os.replace(path, backup)
        except OSError:
            pass

    def load_config(self) -> Dict[str, Any]:
        defaults = default_config(self.home)
        if not self.config_path_file.exists():
            return defaults
        try:
            loaded = json.loads(self.config_path_file.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("config.json 顶层不是对象")
        except Exception:
            self._backup_corrupt(self.config_path_file)
            return defaults
        merged = dict(defaults)
        for key in defaults:
            if key in loaded and loaded[key] is not None:
                merged[key] = loaded[key]
        # 迁移旧配置：早期版本把 VAE 放在转换模型目录内部的 vae/ 子目录，
        # 但 mlx-yue 的 verify_conversion() 会把它当成 unexpected 文件。
        old_vae = config_path(merged, "model_dir") / "vae"
        new_vae = config_path(defaults, "vae_dir")
        if Path(str(merged.get("vae_dir", ""))).expanduser() == old_vae:
            merged["vae_dir"] = str(new_vae)
        return merged

    def save_config(self, cfg: Dict[str, Any]) -> None:
        self.ensure_config_dir()
        atomic_write_json(self.config_path_file, cfg, mode=0o600)

    def load_state(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            return {"deps": {}}
        try:
            loaded = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict) or not isinstance(loaded.get("deps", {}), dict):
                raise ValueError("state.json 格式错误")
            return loaded
        except Exception:
            self._backup_corrupt(self.state_path)
            return {"deps": {}}

    def save_state(self, state: Dict[str, Any]) -> None:
        if not self.config_dir.is_dir():
            return
        try:
            atomic_write_json(self.state_path, state, mode=0o600)
        except OSError:
            pass


class CommandResult:
    def __init__(self, returncode: int, duration: float = 0.0):
        self.returncode = returncode
        self.duration = duration

    @property
    def ok(self) -> bool:
        return self.returncode == 0


class AsyncRunner:
    """线程池 + 子进程流式日志。所有 UI 回调通过 post 队列回到 Tk 主线程。"""

    def __init__(self, logger: AppLogger, post: Callable[[Tuple[str, Any]], None], max_workers: int = 6):
        self.logger = logger
        self.post = post
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="yue2-worker")
        self._active_processes: set = set()
        self._active_lock = threading.RLock()
        self._stop_all = threading.Event()

    def submit(self, fn: Callable[..., Any], *args: Any, on_done: Optional[Callable[[Any], None]] = None,
               on_error: Optional[Callable[[BaseException], None]] = None, task_kind: str = "", **kwargs: Any):
        def task() -> None:
            if task_kind == "install_all":
                self._stop_all.clear()
            try:
                result = fn(*args, **kwargs)
            except BaseException as exc:
                self.logger.log("后台任务异常：" + traceback.format_exc().rstrip(), "ERR")
                if on_error is not None:
                    try:
                        self.post(("call", (on_error, (exc,), {})))
                    except Exception:
                        pass
                return
            if on_done is not None:
                try:
                    self.post(("call", (on_done, (result,), {})))
                except Exception:
                    pass
        future = self._pool.submit(task)
        if task_kind == "install_all":
            with self._active_lock:
                self._install_future = future
        return future

    def stop_install_all(self) -> None:
        self._stop_all.set()
        self.logger.log("收到停止请求：将在当前命令结束后停止后续安装步骤。", "WARN")
        with self._active_lock:
            procs = list(self._active_processes)
        for proc in procs:
            pid = getattr(proc, "pid", None)
            if pid is None:
                continue
            self.logger.log(f"停止安装进程组 {pid}（先 SIGTERM，2 秒后必要时 SIGKILL）。", "WARN")
            def _kill(sig: int) -> None:
                try:
                    if hasattr(os, "killpg"):
                        os.killpg(pid, sig)
                    else:
                        proc.kill()
                except Exception:
                    pass
            _kill(getattr(signal, "SIGTERM", 15))
            time.sleep(2.0)
            if proc.poll() is None:
                _kill(getattr(signal, "SIGKILL", getattr(signal, "SIGTERM", 15)))

    @property
    def stop_requested(self) -> bool:
        return self._stop_all.is_set()

    @property
    def is_active(self) -> bool:
        with self._active_lock:
            future = getattr(self, "_install_future", None)
        return bool(future is not None and not future.done())

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def capture(self, args: Sequence[str], env: Optional[Dict[str, str]] = None, cwd: Optional[Path] = None,
                timeout: float = 15.0) -> Tuple[int, str]:
        """后台检查用短命令，不逐条写入界面日志。"""
        try:
            cp = subprocess.run(
                [str(a) for a in args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                env=env, cwd=str(cwd) if cwd else None, timeout=timeout,
            )
            return cp.returncode, (cp.stdout or "").strip()
        except FileNotFoundError as exc:
            return 127, str(exc)
        except subprocess.TimeoutExpired:
            return 124, "命令执行超时"
        except Exception as exc:
            return 126, repr(exc)

    def run_command(self, args: Sequence[str], env: Optional[Dict[str, str]] = None,
                    cwd: Optional[Path] = None, title: Optional[str] = None,
                    log_env: Optional[Dict[str, str]] = None, input_text: Optional[str] = None,
                    timeout: Optional[float] = None, on_output: Optional[Callable[[str, str], None]] = None) -> CommandResult:
        argv = [str(a) for a in args]
        shown = shlex.join(argv)
        started = time.monotonic()
        if title:
            self.logger.log(f"任务：{title}", "CMD")
        self.logger.log(f"$ {shown}", "CMD")
        if cwd:
            self.logger.log(f"  工作目录：{cwd}", "INFO")
        if log_env:
            for key in sorted(log_env):
                self.logger.log(f"  {key}={log_env[key]}", "ENV")
        try:
            proc = subprocess.Popen(
                argv, cwd=str(cwd) if cwd else None, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                encoding="utf-8", errors="replace", bufsize=1, start_new_session=True,
            )
            with self._active_lock:
                self._active_processes.add(proc)
        except FileNotFoundError as exc:
            self.logger.log(f"无法启动命令：{exc}", "ERR")
            return CommandResult(127, time.monotonic() - started)
        except Exception as exc:
            self.logger.log(f"启动命令失败：{exc!r}", "ERR")
            return CommandResult(126, time.monotonic() - started)

        def pump(stream: Any, level: str) -> None:
            try:
                for raw in iter(stream.readline, ""):
                    line = raw.rstrip("\r\n")
                    if line:
                        self.logger.log(line, level)
                        if on_output is not None:
                            try:
                                on_output(line, level)
                            except Exception:
                                pass
            except Exception as exc:
                self.logger.log(f"读取 {level} 输出失败：{exc!r}", "ERR")
            finally:
                try:
                    stream.close()
                except Exception:
                    pass

        threads: List[threading.Thread] = []
        if proc.stdout is not None:
            t_out = threading.Thread(target=pump, args=(proc.stdout, "STDOUT"), daemon=True)
            t_out.start()
            threads.append(t_out)
        if proc.stderr is not None:
            t_err = threading.Thread(target=pump, args=(proc.stderr, "STDERR"), daemon=True)
            t_err.start()
            threads.append(t_err)
        try:
            if timeout is None:
                rc = proc.wait()
            else:
                rc = proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self.logger.log(f"命令超时（{timeout:.0f} 秒），正在终止进程组 {proc.pid}。", "ERR")
            def _kill(sig: int) -> None:
                try:
                    if hasattr(os, "killpg"):
                        os.killpg(proc.pid, sig)
                    else:
                        proc.kill()
                except Exception:
                    pass
            _kill(getattr(signal, "SIGTERM", 15))
            time.sleep(1.0)
            _kill(getattr(signal, "SIGKILL", getattr(signal, "SIGTERM", 15)))
            try:
                proc.wait(timeout=5.0)
            except Exception:
                pass
            for thread in threads:
                thread.join(timeout=2.0)
            with self._active_lock:
                self._active_processes.discard(proc)
            duration = time.monotonic() - started
            self.logger.log(f"退出码：124（命令超时，耗时 {duration:.1f} 秒）", "ERR")
            return CommandResult(124, duration)
        for thread in threads:
            thread.join(timeout=2.0)
        with self._active_lock:
            self._active_processes.discard(proc)
        duration = time.monotonic() - started
        self.logger.log(f"退出码：{rc}（耗时 {duration:.1f} 秒）", "OK" if rc == 0 else "ERR")
        return CommandResult(rc, duration)


# ---------------------------------------------------------------------------
# 远端探测
# ---------------------------------------------------------------------------

def classify_exception(exc: BaseException) -> str:
    if isinstance(exc, urllib.error.HTTPError):
        return f"HTTP {exc.code} {exc.reason}"
    if isinstance(exc, urllib.error.URLError):
        reason = exc.reason
        if isinstance(reason, ssl.SSLError) or "SSL" in str(reason) or "CERTIFICATE" in str(reason).upper():
            return f"TLS/证书错误：{reason}"
        if isinstance(reason, socket.gaierror):
            return f"DNS 解析失败：{reason}"
        if isinstance(reason, (socket.timeout, TimeoutError)) or "timed out" in str(reason).lower():
            return "连接超时"
        if isinstance(reason, ConnectionRefusedError) or "refused" in str(reason).lower():
            return "连接被拒绝"
        return f"连接失败：{reason}"
    if isinstance(exc, ssl.SSLError):
        return f"TLS/证书错误：{exc}"
    if isinstance(exc, socket.gaierror):
        return f"DNS 解析失败：{exc}"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return "连接超时"
    return f"连接失败：{exc!r}"


def http_probe(url: str, timeout: float = 8.0) -> ProbeResult:
    started = time.monotonic()
    request = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            code = int(getattr(response, "status", 200) or 200)
            response.read(2048)
        elapsed = int((time.monotonic() - started) * 1000)
        if 200 <= code < 400:
            return ProbeResult(True, f"HTTP {code}，用时 {elapsed} ms", elapsed, code)
        return ProbeResult(False, f"HTTP {code}", elapsed, code)
    except Exception as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        return ProbeResult(False, classify_exception(exc), elapsed, getattr(exc, "code", 0) or 0)


def git_probe(url: str, env: Dict[str, str], timeout: float = 15.0) -> ProbeResult:
    started = time.monotonic()
    try:
        cp = subprocess.run(
            ["git", "ls-remote", "--heads", url], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=timeout,
        )
    except FileNotFoundError:
        return ProbeResult(False, "未找到 git，无法探测 Git 远端")
    except subprocess.TimeoutExpired:
        return ProbeResult(False, "连接超时（git ls-remote）", int(timeout * 1000))
    except Exception as exc:
        return ProbeResult(False, f"探测失败：{exc!r}")
    elapsed = int((time.monotonic() - started) * 1000)
    if cp.returncode == 0:
        return ProbeResult(True, f"Git 远端可达，远端分支响应正常，用时 {elapsed} ms", elapsed)
    detail = (cp.stderr or cp.stdout or "").strip().splitlines()
    last = detail[-1] if detail else f"git 退出码 {cp.returncode}"
    lowered = last.lower()
    if "could not resolve" in lowered or "name or service not known" in lowered:
        last = "DNS 解析失败：" + last
    elif "certificate" in lowered or "ssl" in lowered:
        last = "TLS/证书错误：" + last
    elif "timed out" in lowered:
        last = "连接超时：" + last
    return ProbeResult(False, last[:300], elapsed)


def probe_mirror(kind: str, mirror: MirrorConfig, home: Optional[Path] = None) -> ProbeResult:
    base_home = home or Path.home()
    domestic = mirror.use_domestic_mirrors
    if kind == "pypi":
        url = (mirror.pypi_index_url or PYPI_OFFICIAL) if domestic else PYPI_OFFICIAL
        return http_probe(url)
    if kind == "hf":
        endpoint = (mirror.hf_endpoint or HF_OFFICIAL).rstrip("/") if domestic else HF_OFFICIAL
        target = f"{endpoint}/{HF_REPO_ID}/resolve/main/config.json"
        return http_probe(target)
    if kind == "github":
        env = add_tool_paths(mirror.env(official=True), base_home)
        details: List[str] = []
        for label, url, official in mirror.github_candidates():
            if official and details:
                # 前面镜像都不可用时才测官方，避免无谓地把整体测试拖长
                pass
            result = git_probe(url, env)
            if result.ok:
                return ProbeResult(True, f"{label} 可达，用时 {result.latency_ms} ms", result.latency_ms)
            details.append(f"{label}: {result.detail}")
        return ProbeResult(False, "；".join(details[-3:]))
    if kind == "brew":
        if domestic:
            brew = mirror.brew_git_remote or BREW_OFFICIAL_REMOTE
            core = mirror.brew_core_remote or CORE_OFFICIAL_REMOTE
        else:
            brew, core = BREW_OFFICIAL_REMOTE, CORE_OFFICIAL_REMOTE
        env = add_tool_paths(mirror.env(official=not domestic), base_home)
        r1 = git_probe(brew, env)
        r2 = git_probe(core, env)
        ok = r1.ok and r2.ok
        detail = f"BREW：{'可达' if r1.ok else r1.detail}；CORE：{'可达' if r2.ok else r2.detail}"
        return ProbeResult(ok, detail, r1.latency_ms + r2.latency_ms)
    if kind == "uv_python":
        if domestic and mirror.uv_python_mirror:
            return http_probe(mirror.uv_python_mirror)
        return ProbeResult(True, "未配置镜像，使用 uv 默认下载策略（无自定义端点可测）")
    return ProbeResult(False, f"未知探测类型：{kind}")


# ---------------------------------------------------------------------------
# 依赖数据与安装/移除
# ---------------------------------------------------------------------------

@dataclass
class Dependency:
    id: str
    order: int
    name: str
    desc: str
    optional: bool = False
    check_cmd: str = ""
    install_cmd: str = ""
    uninstall_cmd: str = ""
    install_label: str = "安装"
    remove_label: str = "删除"
    can_install: bool = True
    can_remove: bool = True
    can_open: bool = True
    path: str = ""
    version: str = ""
    size_bytes: int = 0
    status: str = "missing"
    note: str = ""

    def to_state(self) -> Dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


def make_dependencies() -> List[Dependency]:
    return [
        Dependency(
            id="uv", order=1, name="uv 包管理器", desc="Astral 的 Python 包与环境管理器；安装到 ~/.local/bin。",
            check_cmd="command -v uv && uv --version",
            install_cmd=f"curl -LsSf {MirrorConfig.UV_INSTALL_URL} | sh（官方安装脚本）",
            uninstall_cmd="仅删除 ~/.local/bin/uv 与 uvx；可能影响其他项目",
            install_label="安装", remove_label="卸载", can_open=True,
        ),
        Dependency(
            id="python312", order=2, name="Python 3.12 arm64", desc="uv 管理的原生 Apple Silicon Python 3.12；Rosetta x86 解释器不被接受。",
            check_cmd="uv python find 3.12，并以 arm64 解释器运行 platform.machine()",
            install_cmd="uv python install 3.12（可注入 uv Python 镜像）",
            uninstall_cmd="uv python uninstall 3.12（可能影响其他项目）",
            install_label="安装", remove_label="移除", can_open=True,
        ),
        Dependency(
            id="git", order=3, name="git / Xcode CLT", desc="克隆仓库所需；由系统 xcode-select --install 提供，本程序不自动卸载。",
            check_cmd="git --version && xcode-select -p",
            install_cmd="xcode-select --install（仅显示指引，由用户在系统对话框操作）",
            uninstall_cmd="不自动卸载 Xcode Command Line Tools",
            install_label="安装指引", remove_label="", can_remove=False, can_open=False,
        ),
        Dependency(
            id="repo", order=4, name="mlx-Yue 仓库", desc="上游 Apple Silicon 原生 MLX 推理实现及其配置。",
            check_cmd="test -f ~/mlx-Yue/README.md",
            install_cmd="git clone --depth 1 <GitHub 加速前缀 + 官方仓库 URL> ~/mlx-Yue（失败回退官方）",
            uninstall_cmd="确认并输入 DELETE 后删除整个项目目录（含模型、输出与本管理器配置）",
            install_label="克隆", remove_label="删除", can_open=True,
        ),
        Dependency(
            id="venv", order=5, name="Python 虚拟环境", desc="项目的隔离 MLX 运行时，生成 CLI 位于 .venv/bin/mlx-yue。",
            check_cmd="test -x ~/mlx-Yue/.venv/bin/mlx-yue",
            install_cmd="uv sync --frozen --no-dev（注入 PyPI 国内镜像，失败回退官方）",
            uninstall_cmd="删除 ~/mlx-Yue/.venv",
            install_label="创建", remove_label="删除", can_open=True,
        ),
        Dependency(
            id="ar8bit", order=6, name="AR 8-bit 模型", desc="自回归规划权重，约 2.66 GB；只下载 8-bit，不下载 ar-bf16。",
            check_cmd="test -f ~/mlx-Yue/models/mlx-Yue2-3B/ar-8bit.safetensors",
            install_cmd="huggingface_hub.snapshot_download：ar-8bit.safetensors + config.json + qwen.tiktoken + conversion.json",
            uninstall_cmd="确认后仅删除 ar-8bit.safetensors",
            install_label="下载", remove_label="删除", can_open=True,
        ),
        Dependency(
            id="nar_bf16", order=7, name="NAR BF16 模型", desc="声学 Flow-Matching NAR 权重，约 2.93 GB。",
            check_cmd="test -f ~/mlx-Yue/models/mlx-Yue2-3B/nar-bf16.safetensors",
            install_cmd="huggingface_hub.snapshot_download：nar-bf16.safetensors + config.json",
            uninstall_cmd="确认后仅删除 nar-bf16.safetensors",
            install_label="下载", remove_label="删除", can_open=True,
        ),
        Dependency(
            id="vae", order=8, name="VAE 解码器", desc="48kHz FP32 Oobleck VAE 解码器，约 0.53 GB。",
            check_cmd="test -f models/mlx-Yue2-3B-vae/model.safetensors && test -f .../config.json",
            install_cmd="huggingface_hub.snapshot_download：vae/ 目录内清单文件，下载后移到独立 VAE 目录",
            uninstall_cmd="确认后仅删除独立 VAE 目录 models/mlx-Yue2-3B-vae",
            install_label="下载", remove_label="删除", can_open=True,
        ),
        Dependency(
            id="ffmpeg", order=9, name="ffmpeg（可选）", desc="音频转录/转换可选工具；生成音乐不强制需要，默认不安装。",
            optional=True, check_cmd="ffmpeg -version",
            install_cmd="brew install ffmpeg（仅在已装 Homebrew 时；可注入镜像并回退官方）",
            uninstall_cmd="brew uninstall ffmpeg",
            install_label="安装", remove_label="卸载", can_open=True,
        ),
        Dependency(
            id="bridge_script", order=10, name="HTTP 桥接脚本", desc="内置 mlx_yue_http_server.py 的副本，提供局域网生成 API。",
            check_cmd="test -f ~/mlx-Yue/mlx_yue_http_server.py",
            install_cmd="复制程序内置副本到 ~/mlx-Yue/mlx_yue_http_server.py",
            uninstall_cmd="确认后仅删除 ~/mlx-Yue/mlx_yue_http_server.py",
            install_label="安装", remove_label="删除", can_open=True,
        ),
    ]


MODEL_DOWNLOAD_HELPER = r'''
import json
import os
import sys

dep_id = sys.argv[1]
model_dir = sys.argv[2]
patterns = json.loads(sys.argv[3])
repo_id = sys.argv[4]
endpoint = os.environ["HF_ENDPOINT"]
final_dir = sys.argv[5] if len(sys.argv) > 5 else model_dir
print("HF_ENDPOINT =", endpoint, flush=True)
for rel in patterns:
    print("resolve URL:", endpoint.rstrip("/") + "/" + repo_id + "/resolve/main/" + rel, flush=True)
from huggingface_hub import snapshot_download
result = snapshot_download(repo_id=repo_id, local_dir=model_dir, allow_patterns=patterns)
print("snapshot_download 返回:", result, flush=True)
# 清理 huggingface_hub 下载元数据，避免 mlx-yue 的严格目录校验报 unexpected files。
import shutil
cache_dir = os.path.join(model_dir, ".cache")
if dep_id == "vae" and os.path.isdir(cache_dir):
    shutil.rmtree(cache_dir, ignore_errors=True)
# VAE 下载到模型的 vae/ 子目录后，移到独立目录并清理空子目录，避免 verify_conversion 误判。
if dep_id == "vae":
    src_root = os.path.join(model_dir, "vae")
    dst_root = final_dir
    os.makedirs(dst_root, exist_ok=True)
    for root, dirs, files in os.walk(src_root):
        rel = os.path.relpath(root, src_root)
        dst_dir = dst_root if rel == "." else os.path.join(dst_root, rel)
        os.makedirs(dst_dir, exist_ok=True)
        for name in files:
            src = os.path.join(root, name)
            dst = os.path.join(dst_dir, name)
            if os.path.abspath(src) != os.path.abspath(dst):
                os.replace(src, dst)
    shutil.rmtree(src_root, ignore_errors=True)
missing = []
check_root = final_dir if dep_id == "vae" else model_dir
for rel in patterns:
    normalized = rel[4:] if dep_id == "vae" and rel.startswith("vae/") else rel
    if normalized.endswith((".safetensors", ".json", ".tiktoken", ".md", ".txt")) or normalized.startswith("licenses/"):
        if not os.path.exists(os.path.join(check_root, normalized)):
            missing.append(normalized)
if missing:
    print("下载后缺少文件:", ", ".join(missing), flush=True)
    sys.exit(1)
print("模型文件校验通过:", dep_id, flush=True)
'''


class DepManager:
    def __init__(self, store: ConfigStore, runner: AsyncRunner, logger: AppLogger,
                 config_provider: Callable[[], Dict[str, Any]]):
        self.store = store
        self.runner = runner
        self.logger = logger
        self.config_provider = config_provider
        self.home = store.home
        self.deps: List[Dependency] = make_dependencies()
        self.by_id: Dict[str, Dependency] = {d.id: d for d in self.deps}
        loaded = store.load_state()
        self._records: Dict[str, Dict[str, Any]] = dict(loaded.get("deps", {}) or {})
        self.bridge_running: Callable[[], bool] = lambda: False
        self._used_label = ""
        self.progress_callback: Optional[Callable[[str, float, str], None]] = None
        self._current_dep_name = ""
        self._current_progress_base = 0.0
        self._current_progress_span = 100.0

    @property
    def config(self) -> Dict[str, Any]:
        return self.config_provider()

    def mirror(self) -> MirrorConfig:
        return MirrorConfig.from_config(self.config)

    def get(self, dep_id: str) -> Dependency:
        return self.by_id[dep_id]

    def _env(self, mirror: MirrorConfig, official: bool = False) -> Dict[str, str]:
        cfg = self.config
        return add_tool_paths(mirror.env(official=official), self.home, config_path(cfg, "project_dir"))

    def _which(self, name: str, env: Dict[str, str]) -> Optional[Path]:
        found = shutil.which(name, path=env.get("PATH", ""))
        return Path(found) if found else None

    def _emit_progress(self, phase: str, percent: float, detail: str = "") -> None:
        if self.progress_callback is None:
            return
        try:
            self.progress_callback(phase, min(100.0, max(0.0, float(percent))), detail)
        except Exception:
            pass

    def _emit_subprogress(self, fraction: float, detail: str = "") -> None:
        """把当前步骤内的 0–1 进度映射到整体进度区间。"""
        name = self._current_dep_name or "当前步骤"
        base = self._current_progress_base
        span = max(0.0, self._current_progress_span)
        percent = base + span * max(0.0, min(1.0, float(fraction)))
        self._emit_progress(name, percent, detail)

    def _find_uv(self, env: Optional[Dict[str, str]] = None) -> Optional[Path]:
        env = env or self._env(self.mirror(), official=True)
        found = self._which("uv", env)
        if found:
            return found
        candidate = self.home / ".local" / "bin" / "uv"
        return candidate if candidate.is_file() else None

    @staticmethod
    def _tree_size(root: Path, skip_top: Optional[Iterable[str]] = None) -> int:
        skip = set(skip_top or ())
        total = 0
        try:
            if not root.exists():
                return 0
            if root.is_file() or root.is_symlink():
                return root.lstat().st_size
            for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
                current = Path(dirpath)
                if current == root and skip:
                    dirnames[:] = [d for d in dirnames if d not in skip]
                for fname in filenames:
                    try:
                        total += (current / fname).lstat().st_size
                    except OSError:
                        pass
        except OSError:
            pass
        return total

    @staticmethod
    def _file_size(path: Path) -> int:
        try:
            return path.stat().st_size if path.is_file() else 0
        except OSError:
            return 0

    def _record_action(self, dep: Dependency, action: str, ok: bool, used: str = "") -> None:
        rec = dict(self._records.get(dep.id, {}))
        rec["last_action"] = f"{action}:{'ok' if ok else 'failed'}"
        rec["used_mirror"] = used
        rec["last_action_at"] = now_iso()
        self._records[dep.id] = rec

    def _save_state(self) -> None:
        stamp = now_iso()
        deps_state: Dict[str, Dict[str, Any]] = {}
        for dep in self.deps:
            rec = dict(self._records.get(dep.id, {}))
            rec.update({
                "status": dep.status, "version": dep.version, "path": dep.path,
                "size_bytes": dep.size_bytes, "last_checked": stamp,
                "last_action": rec.get("last_action", ""),
                "used_mirror": rec.get("used_mirror", ""),
            })
            deps_state[dep.id] = rec
        self._records = deps_state
        self.store.save_state({"updated_at": stamp, "deps": deps_state})

    def reset_statuses_no_save(self) -> None:
        for dep in self.deps:
            dep.path = ""
            dep.version = ""
            dep.size_bytes = 0
            dep.status = "missing"
            dep.note = "已随项目目录卸载，等待重新检查"
        self._records = {}

    def refresh_all(self) -> List[Dependency]:
        for dep in self.deps:
            self._refresh_one(dep)
        self._save_state()
        installed = sum(1 for d in self.deps if d.status == "installed")
        self.logger.log(f"环境检查完成：{installed}/{len(self.deps)} 项已就绪。", "INFO")
        return self.deps

    def refresh_one(self, dep_id: str) -> Dependency:
        dep = self.get(dep_id)
        self._refresh_one(dep)
        return dep

    def _refresh_one(self, dep: Dependency) -> None:
        dep.note = ""
        dep.version = ""
        dep.size_bytes = 0
        try:
            checker = getattr(self, "_check_" + dep.id)
            checker(dep)
        except Exception as exc:
            dep.status = "missing"
            dep.note = f"检查异常：{exc!r}"
            self.logger.log(f"检查 {dep.name} 失败：{exc!r}", "ERR")

    def _check_uv(self, dep: Dependency) -> None:
        env = self._env(self.mirror(), official=True)
        uv = self._find_uv(env)
        if not uv:
            dep.status = "missing"
            dep.path = str(self.home / ".local" / "bin" / "uv")
            return
        rc, out = self.runner.capture([str(uv), "--version"], env=env)
        dep.path = str(uv)
        if rc == 0:
            dep.status = "installed"
            dep.version = out.splitlines()[0].strip() if out else "uv"
            size = self._file_size(uv)
            uvx = uv.with_name("uvx")
            if uvx.is_file() and uvx != uv:
                size += self._file_size(uvx)
            dep.size_bytes = size
        else:
            dep.status = "missing"
            dep.note = out[:160]

    def _check_python312(self, dep: Dependency) -> None:
        env = self._env(self.mirror(), official=True)
        uv = self._find_uv(env)
        if not uv:
            dep.status = "missing"
            dep.note = "需要先安装 uv"
            return
        rc, out = self.runner.capture([str(uv), "python", "find", "3.12"], env=env)
        if rc != 0 or not out:
            dep.status = "missing"
            dep.note = "尚未通过 uv 安装 Python 3.12"
            return
        candidate = Path(out.strip().splitlines()[-1].strip())
        dep.path = str(candidate)
        if not candidate.exists():
            dep.status = "missing"
            dep.note = "uv 返回的 Python 路径不存在"
            return
        rc2, machine = self.runner.capture([str(candidate), "-c", "import platform; print(platform.machine())"], env=env)
        if rc2 != 0:
            dep.status = "missing"
            dep.note = "解释器无法运行：" + machine[:120]
            return
        machine = machine.strip().splitlines()[-1] if machine.strip() else ""
        if machine != "arm64":
            dep.status = "missing"
            dep.version = machine
            dep.note = f"检测到 {machine or '未知架构'}，不是原生 arm64，不会被采用"
            return
        rc3, ver = self.runner.capture([str(candidate), "--version"], env=env)
        dep.status = "installed"
        dep.version = (ver.splitlines()[0].strip() if rc3 == 0 and ver else "Python 3.12 arm64") + " · arm64"
        try:
            resolved = candidate.resolve()
            install_root = resolved.parent.parent
            if "uv" in str(resolved).lower() or "python" in install_root.name.lower():
                dep.size_bytes = self._tree_size(install_root)
            else:
                dep.size_bytes = self._file_size(resolved)
        except OSError:
            dep.size_bytes = self._file_size(candidate)

    def _check_git(self, dep: Dependency) -> None:
        env = self._env(self.mirror(), official=True)
        git_path = self._which("git", env)
        dep.path = str(git_path) if git_path else "/usr/bin/git"
        if not git_path:
            dep.status = "missing"
            dep.note = "未找到 git"
            return
        rc, out = self.runner.capture([str(git_path), "--version"], env=env)
        rc_clt, clt_out = self.runner.capture(["/usr/bin/xcode-select", "-p"], env=env)
        if rc != 0:
            dep.status = "missing"
            dep.note = out[:160]
            return
        dep.version = out.splitlines()[0].strip()
        dep.size_bytes = self._file_size(git_path.resolve()) if git_path.exists() else 0
        if rc_clt != 0:
            dep.status = "missing"
            dep.note = "git 可用，但未检测到 Xcode Command Line Tools（xcode-select -p 失败）"
            return
        dep.status = "installed"
        dep.note = "CLT: " + (clt_out.splitlines()[-1].strip() if clt_out else "已安装")

    def _check_repo(self, dep: Dependency) -> None:
        project = config_path(self.config, "project_dir")
        dep.path = str(project)
        readme = project / "README.md"
        if not readme.is_file():
            dep.status = "missing"
            if project.exists():
                dep.note = "目录已存在，但未发现 README.md"
            return
        dep.status = "installed"
        env = self._env(self.mirror(), official=True)
        git_path = self._which("git", env)
        version = ""
        if git_path:
            rc, out = self.runner.capture([str(git_path), "-C", str(project), "rev-parse", "--short", "HEAD"], env=env)
            if rc == 0 and out:
                version = "commit " + out.strip().splitlines()[-1]
        dep.version = version or "README.md 存在"
        dep.size_bytes = self._tree_size(project, skip_top={".venv", "models", STATE_DIR_NAME})

    def _check_venv(self, dep: Dependency) -> None:
        project = config_path(self.config, "project_dir")
        venv = project / ".venv"
        cli = venv / "bin" / "mlx-yue"
        dep.path = str(venv)
        if not cli.is_file():
            dep.status = "missing"
            return
        if not os.access(cli, os.X_OK):
            dep.status = "missing"
            dep.note = ".venv/bin/mlx-yue 存在但不可执行"
            return
        dep.status = "installed"
        dep.version = "mlx-yue CLI 就绪"
        cfg_file = venv / "pyvenv.cfg"
        try:
            for line in cfg_file.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("version_info"):
                    dep.version += " · Python " + line.split("=", 1)[1].strip()
                    break
        except OSError:
            pass
        dep.size_bytes = self._tree_size(venv)

    def _check_model_file(self, dep: Dependency, filename: str) -> None:
        model_dir = config_path(self.config, "model_dir")
        target = model_dir / filename
        dep.path = str(target)
        if target.is_file():
            dep.status = "installed"
            dep.version = filename
            dep.size_bytes = self._file_size(target)
        else:
            dep.status = "missing"

    def _check_ar8bit(self, dep: Dependency) -> None:
        self._check_model_file(dep, "ar-8bit.safetensors")

    def _check_nar_bf16(self, dep: Dependency) -> None:
        self._check_model_file(dep, "nar-bf16.safetensors")

    def _check_vae(self, dep: Dependency) -> None:
        vae = config_path(self.config, "vae_dir")
        model = vae / "model.safetensors"
        config_file = vae / "config.json"
        dep.path = str(vae)
        if model.is_file() and config_file.is_file():
            dep.status = "installed"
            dep.version = "Oobleck VAE 48kHz FP32"
            dep.size_bytes = self._tree_size(vae)
        else:
            dep.status = "missing"
            if vae.exists():
                dep.note = "VAE 文件不完整（需要 model.safetensors 与 config.json）"

    def _check_ffmpeg(self, dep: Dependency) -> None:
        env = self._env(self.mirror(), official=True)
        ff = self._which("ffmpeg", env)
        if not ff:
            dep.status = "missing"
            dep.path = "/opt/homebrew/bin/ffmpeg"
            dep.note = "可选组件，不影响音乐生成"
            return
        rc, out = self.runner.capture([str(ff), "-version"], env=env)
        dep.path = str(ff)
        if rc == 0:
            dep.status = "installed"
            dep.version = out.splitlines()[0].strip()[:100] if out else "ffmpeg"
            dep.size_bytes = self._file_size(ff.resolve()) if ff.exists() else 0
        else:
            dep.status = "missing"
            dep.note = out[:160]

    def _check_bridge_script(self, dep: Dependency) -> None:
        project = config_path(self.config, "project_dir")
        target = project / "mlx_yue_http_server.py"
        dep.path = str(target)
        if not target.is_file():
            dep.status = "missing"
            return
        dep.status = "installed"
        dep.size_bytes = self._file_size(target)
        try:
            source = bundled_bridge_path()
            if source.is_file() and file_sha256(source) == file_sha256(target):
                dep.version = "与内置副本一致"
            else:
                dep.version = "与内置副本不同"
                dep.note = "磁盘上的桥接脚本是旧版本，功能修复不会生效；请重新安装此依赖"
        except OSError:
            dep.version = "已安装"

    # ---- 安装动作 ---------------------------------------------------------

    def _host_ok(self, action: str) -> bool:
        if sys.platform != "darwin":
            self.logger.log(f"拒绝{action}：该操作只在 macOS 上执行（当前系统 {sys.platform}）。", "ERR")
            return False
        machine = platform.machine()
        if machine != "arm64":
            self.logger.log(f"拒绝{action}：当前 Python 架构为 {machine}（Rosetta/x86_64）。请用原生 arm64 Python 重新打开 {APP_NAME}。", "ERR")
            return False
        return True

    def guide_for(self, dep_id: str) -> Optional[str]:
        if dep_id == "git":
            return ("安装 git 需要 Xcode Command Line Tools。\n\n"
                    "请在 Mac 终端运行：\n    xcode-select --install\n\n"
                    "随后在系统弹出的窗口完成安装。本程序不会自动卸载 Xcode CLT，也不会调用 sudo。")
        if dep_id == "ffmpeg":
            mirror = self.mirror()
            env = self._env(mirror, official=True)
            if not self._which("brew", env):
                return ("未检测到 Homebrew（/opt/homebrew/bin/brew）。本程序不会自动安装 Homebrew。\n\n"
                        "如需要 ffmpeg，请先自行安装 Homebrew（参见 Homebrew 官网 brew.sh），然后执行：\n    brew install ffmpeg\n\n"
                        "ffmpeg 是可选项，不安装不影响 mlx-Yue2 生成音乐。")
        return None

    def _make_attempts(self, mirror: MirrorConfig, kind: str) -> List[Tuple[str, Dict[str, str], Dict[str, str]]]:
        attempts: List[Tuple[str, Dict[str, str], Dict[str, str]]] = []
        if kind == "pypi":
            if mirror.use_domestic_mirrors and mirror.pypi_index_url.rstrip("/") != PYPI_OFFICIAL.rstrip("/"):
                env_d = self._env(mirror, official=False)
                attempts.append((f"国内 PyPI 镜像 {mirror.pypi_index_url}", env_d, mirror.managed_env_vars(False)))
                if mirror.fallback_to_official:
                    env_o = self._env(mirror, official=True)
                    attempts.append(("官方 PyPI（失败回退）", env_o, mirror.managed_env_vars(True)))
            else:
                env_o = self._env(mirror, official=True)
                attempts.append(("官方 PyPI", env_o, mirror.managed_env_vars(True)))
        elif kind == "uvpython":
            if mirror.use_domestic_mirrors and mirror.uv_python_mirror:
                env_d = self._env(mirror, official=False)
                attempts.append((f"uv Python 镜像 {mirror.uv_python_mirror}", env_d, mirror.managed_env_vars(False)))
                if mirror.fallback_to_official:
                    env_o = self._env(mirror, official=True)
                    attempts.append(("uv 默认官方策略（失败回退）", env_o, mirror.managed_env_vars(True)))
            else:
                env_o = self._env(mirror, official=True)
                attempts.append(("uv 默认官方策略", env_o, mirror.managed_env_vars(True)))
        elif kind == "brew":
            if mirror.use_domestic_mirrors and (mirror.brew_git_remote or mirror.brew_core_remote):
                env_d = self._env(mirror, official=False)
                attempts.append(("国内 Homebrew 镜像", env_d, mirror.managed_env_vars(False)))
                if mirror.fallback_to_official:
                    env_o = self._env(mirror, official=True)
                    attempts.append(("Homebrew 官方源（失败回退）", env_o, mirror.managed_env_vars(True)))
            else:
                env_o = self._env(mirror, official=True)
                attempts.append(("Homebrew 官方源", env_o, mirror.managed_env_vars(True)))
        return attempts

    def _run_attempts(self, command: Sequence[str], attempts: List[Tuple[str, Dict[str, str], Dict[str, str]]],
                      title: str, cwd: Optional[Path]) -> CommandResult:
        last = CommandResult(127)
        for index, (label, env, log_env) in enumerate(attempts):
            self.logger.log(f"尝试来源 [{index + 1}/{len(attempts)}]：{label}", "INFO")
            last = self.runner.run_command(command, env=env, cwd=cwd, title=f"{title} · {label}", log_env=log_env)
            if last.ok:
                self._used_label = label
                return last
            if index + 1 < len(attempts):
                self.logger.log(f"来源失败（退出码 {last.returncode}）：{label}；按策略切换下一个来源重试。", "WARN")
        return last

    def _install_uv(self, dep: Dependency) -> bool:
        del dep
        mirror = self.mirror()
        env = self._env(mirror, official=True)
        env["CARGO_HOME"] = env.get("CARGO_HOME", str(self.home / ".cargo"))
        url = MirrorConfig.UV_INSTALL_URL
        script = f"set -o pipefail; curl -fsSL {shlex.quote(url)} | sh"
        self.logger.log("uv 安装脚本固定使用官方地址；安装后的包/环境依赖走所选 PyPI 镜像。", "INFO")
        result = self.runner.run_command(
            ["/bin/bash", "-c", script], env=env, cwd=self.home,
            title="安装 uv（官方 install.sh）", log_env={"UV_INSTALL_URL": url},
        )
        if not result.ok:
            return False
        if not self._find_uv(env):
            self.logger.log("安装脚本退出码为 0，但未在 ~/.local/bin 或 PATH 中找到 uv。请查看上面的安装输出。", "ERR")
            return False
        self._used_label = "官方 uv install.sh"
        return True

    def _install_python312(self, dep: Dependency) -> bool:
        del dep
        mirror = self.mirror()
        env = self._env(mirror, official=True)
        uv = self._find_uv(env)
        if not uv:
            self.logger.log("需要先安装 uv，才能安装 Python 3.12。", "ERR")
            return False
        attempts = self._make_attempts(mirror, "uvpython")
        result = self._run_attempts([str(uv), "python", "install", "3.12"], attempts, "安装 Python 3.12（uv）", self.home)
        return result.ok

    def _install_git(self, dep: Dependency) -> bool:
        del dep
        guide = self.guide_for("git")
        self.logger.log(guide or "请运行 xcode-select --install。", "INFO")
        return False

    def _merge_staging_into_project(self, staging: Path, project: Path) -> bool:
        """把 staging 里的内容并入目标项目目录；目标已有同名文件时直接失败，避免覆盖用户数据。"""
        try:
            if project.exists():
                for child in list(staging.iterdir()):
                    target = project / child.name
                    if target.exists():
                        self.logger.log(f"目标已存在，拒绝覆盖：{target}", "ERR")
                        return False
                    os.replace(str(child), str(target))
                staging.rmdir()
            else:
                os.replace(str(staging), str(project))
            return True
        except Exception as exc:
            self.logger.log(f"落盘到项目目录失败：{exc!r}", "ERR")
            return False

    def _extract_archive(self, archive: Path, staging: Path) -> bool:
        import tarfile

        try:
            with tarfile.open(archive, "r:gz") as tar:
                try:
                    tar.extractall(staging, filter="data")
                except TypeError:
                    tar.extractall(staging)
        except Exception as exc:
            self.logger.log(f"解压归档失败：{exc!r}", "ERR")
            return False
        entries = [p for p in staging.iterdir()]
        if len(entries) == 1 and entries[0].is_dir():
            inner = entries[0]
            for child in list(inner.iterdir()):
                os.replace(str(child), str(staging / child.name))
            inner.rmdir()
        return (staging / "README.md").is_file()

    def _probe_repo_url(self, label: str, url: str, env: Dict[str, str], git_path: Optional[Path]) -> bool:
        """克隆前先做轻量探测，避免在不可达的镜像上耗掉整个克隆超时。"""
        if git_path is not None:
            probe = git_probe(url, env, timeout=10.0)
            if probe.ok:
                return True
            self.logger.log(f"镜像探测失败（{label}）：{probe.detail}", "WARN")
            return False
        result = http_probe(url, timeout=10.0)
        if result.ok:
            return True
        self.logger.log(f"镜像探测失败（{label}）：{result.detail}", "WARN")
        return False

    def _install_repo(self, dep: Dependency) -> bool:
        mirror = self.mirror()
        env_base = self._env(mirror, official=True)
        git_path = self._which("git", env_base)
        if not git_path:
            self.logger.log("未找到 git，将只尝试 tarball 归档下载通道（无需 git）。", "WARN")
        project = config_path(self.config, "project_dir")
        if (project / "README.md").is_file():
            self.logger.log(f"仓库已存在于 {project}，跳过克隆。", "INFO")
            self._used_label = "已存在（跳过）"
            return True
        if project.exists():
            try:
                entries = set(os.listdir(project))
            except OSError as exc:
                self.logger.log(f"无法读取已存在的项目目录：{exc!r}", "ERR")
                return False
            if entries - {STATE_DIR_NAME}:
                self.logger.log(f"拒绝覆盖：{project} 已存在且包含非管理器文件 {sorted(entries - {STATE_DIR_NAME})}。", "ERR")
                return False
        parent = project.parent
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.logger.log(f"无法创建父目录 {parent}：{exc!r}", "ERR")
            return False

        all_git = mirror.github_candidates()
        git_mirrors = [item for item in all_git if not item[2]]
        git_official = [item for item in all_git if item[2]]
        archive_sources = mirror.github_archive_candidates()
        # 先试镜像 git，再试归档（含官方归档），最后才用官方 git；避免官方 git 长时间卡住时用户干等。
        sources = ([("git", label, url, official) for label, url, official in git_mirrors]
                   + [("archive", label, url, official) for label, url, official in archive_sources]
                   + [("git", label, url, official) for label, url, official in git_official])
        total = len(sources)
        self._emit_progress("克隆仓库", 5.0, "准备下载源")

        for index, (kind, label, url, official) in enumerate(sources, start=1):
            percent = 5.0 + 80.0 * (index - 1) / float(max(1, total))
            self._emit_progress("克隆仓库" if kind == "git" else "下载归档", percent, f"{label} [{index}/{total}]")
            if kind == "git":
                if git_path is None:
                    self.logger.log(f"跳过 git 通道 [{index}/{total}]（未安装 git）：{label}", "INFO")
                    continue
                env = self._env(mirror, official=official)
                env["GIT_TERMINAL_PROMPT"] = "0"
                if not self._probe_repo_url(label, url, env, git_path):
                    self.logger.log(f"跳过不可达的 git 通道：{url}", "WARN")
                    continue
                staging = parent / f"{project.name}.clone-tmp-{os.getpid()}-{int(time.time() * 1000)}"
                self.logger.log(f"克隆来源 [{index}/{total}]：{label}；最终 clone URL: {url}", "INFO")
                result = self.runner.run_command(
                    [str(git_path), "clone", "--depth", "1", url, str(staging)],
                    env=env, cwd=parent, title=f"克隆 mlx-Yue 仓库 · {label}",
                    log_env={"GIT_TERMINAL_PROMPT": "0", "GIT_CLONE_URL": url}, timeout=600.0,
                )
                if result.ok and (staging / "README.md").is_file():
                    if self._merge_staging_into_project(staging, project):
                        self._used_label = label
                        self.logger.log(f"仓库克隆完成：{project}（来源：{label}，URL：{url}）", "OK")
                        self._emit_progress("克隆仓库", 95.0, "克隆完成")
                        return True
                    shutil.rmtree(staging, ignore_errors=True)
                else:
                    if result.ok:
                        self.logger.log("克隆命令成功但目标目录缺少 README.md，视为无效结果。", "WARN")
                    else:
                        self.logger.log(f"克隆失败（退出码 {result.returncode}）：{url}", "WARN")
                    shutil.rmtree(staging, ignore_errors=True)
                continue
            # 归档通道
            if not self._probe_repo_url(label, url, self._env(mirror, official=official), None):
                self.logger.log(f"跳过不可达的归档通道：{url}", "WARN")
                continue
            staging = parent / f"{project.name}.archive-tmp-{os.getpid()}-{int(time.time() * 1000)}"
            staging.mkdir(parents=True, exist_ok=True)
            archive = parent / f"{project.name}.download-{os.getpid()}-{int(time.time() * 1000)}.tar.gz"
            self.logger.log(f"归档来源 [{index}/{total}]：{label}；最终 download URL: {url}", "INFO")
            if not self._download_file(url, archive):
                shutil.rmtree(staging, ignore_errors=True)
                continue
            try:
                ok_extract = self._extract_archive(archive, staging)
            finally:
                try:
                    archive.unlink()
                except OSError:
                    pass
            if ok_extract and self._merge_staging_into_project(staging, project):
                self._used_label = label
                self.logger.log(f"仓库归档解压完成：{project}（来源：{label}，URL：{url}）", "OK")
                self._emit_progress("下载归档", 95.0, "归档解压完成")
                return True
            self.logger.log(f"归档处理失败或缺少 README.md：{url}", "WARN")
            shutil.rmtree(staging, ignore_errors=True)

        self.logger.log(
            "仓库获取失败：所有 git 与归档通道都不可用。请检查网络/DNS（例如镜像域名能否解析）、"
            "在“网络与镜像”页把 GitHub 加速前缀清空或改成可用镜像后重试；也可在 Mac 终端手动执行 "
            f"git clone {REPO_OFFICIAL_URL} ~/mlx-Yue 后回到本页点“重新检查”。",
            "ERR",
        )
        self._emit_progress("克隆仓库", 100.0, "全部通道失败")
        return False

    def _download_file(self, url: str, target: Path) -> bool:
        request = urllib.request.Request(url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
        try:
            with urllib.request.urlopen(request, timeout=120) as response, open(target, "wb") as handle:
                total = 0
                while True:
                    chunk = response.read(1024 * 128)
                    if not chunk:
                        break
                    handle.write(chunk)
                    total += len(chunk)
            if total <= 0:
                self.logger.log(f"归档下载内容为空：{url}", "ERR")
                return False
            self.logger.log(f"归档下载完成：{target.name}（{format_size(total)}）", "OK")
            return True
        except Exception as exc:
            self.logger.log(f"归档下载失败：{url} → {classify_exception(exc)}", "ERR")
            try:
                target.unlink()
            except OSError:
                pass
            return False

    def _install_venv(self, dep: Dependency) -> bool:
        del dep
        mirror = self.mirror()
        env_probe = self._env(mirror, official=True)
        uv = self._find_uv(env_probe)
        if not uv:
            self.logger.log("需要先安装 uv，才能创建虚拟环境。", "ERR")
            return False
        project = config_path(self.config, "project_dir")
        if not (project / "README.md").is_file():
            self.logger.log(f"未找到项目 {project}（缺少 README.md），请先克隆仓库。", "ERR")
            return False
        attempts = self._make_attempts(mirror, "pypi")
        result = self._run_attempts([str(uv), "sync", "--frozen", "--no-dev"], attempts, "同步项目虚拟环境（uv sync）", project)
        if not result.ok:
            return False
        cli = project / ".venv" / "bin" / "mlx-yue"
        if not cli.is_file():
            self.logger.log("uv sync 已成功，但未生成 .venv/bin/mlx-yue，请检查仓库锁定文件与上方输出。", "ERR")
            return False
        return True

    def _model_complete(self, dep_id: str) -> bool:
        if dep_id == "vae":
            vae = config_path(self.config, "vae_dir")
            required = [
                "model.safetensors", "config.json", "weights_manifest.json", "LICENSE",
                "THIRD_PARTY_NOTICES.md", "licenses/SnakeBeta-NVIDIA-MIT.txt",
                "licenses/stable-audio-tools-MIT.txt",
            ]
            return all((vae / name).is_file() for name in required)
        model_dir = config_path(self.config, "model_dir")
        if dep_id == "ar8bit":
            return all((model_dir / name).is_file() for name in MODEL_REQUIRED_FILES)
        if dep_id == "nar_bf16":
            return (model_dir / "nar-bf16.safetensors").is_file() and (model_dir / "conversion.json").is_file()
        return False

    def _install_model(self, dep: Dependency) -> bool:
        project = config_path(self.config, "project_dir")
        venv_py = project / ".venv" / "bin" / "python"
        if not venv_py.is_file():
            self.logger.log(f"下载模型需要项目虚拟环境里的 {venv_py}。请先完成“Python 虚拟环境”。", "ERR")
            return False
        model_dir = config_path(self.config, "model_dir")
        patterns = MODEL_PATTERNS[dep.id]
        command = [
            str(venv_py), "-c", MODEL_DOWNLOAD_HELPER, dep.id, str(model_dir),
            json.dumps(patterns, ensure_ascii=False), HF_REPO_ID, str(config_path(self.config, "vae_dir")),
        ]
        mirror = self.mirror()
        endpoints = mirror.hf_endpoints()
        total = len(endpoints)
        for index, (label, endpoint, is_official) in enumerate(endpoints):
            env = self._env(mirror, official=is_official)
            env["HF_ENDPOINT"] = endpoint
            log_env = mirror.managed_env_vars(official=is_official)
            log_env["HF_ENDPOINT"] = endpoint
            self.logger.log(f"模型下载来源 [{index + 1}/{total}]：{label}", "INFO")
            for rel in patterns:
                resolve_url = endpoint.rstrip("/") + "/" + HF_REPO_ID + "/resolve/main/" + rel
                self.logger.log(f"最终 resolve URL: {resolve_url}", "INFO")
            def _model_output(line: str, level: str) -> None:
                del level
                # huggingface_hub 的 tqdm 进度在同一行用 \r 刷新，日志里会拆成多段；
                # 这里只取百分比数字 / Fetching N files，映射成当前步骤内的细粒度进度。
                match = re.search(r"(\d+)\s*%", line)
                if match:
                    self._emit_subprogress(int(match.group(1)) / 100.0, f"{label} · 下载 {match.group(1)}%")
                    return
                match = re.search(r"Fetching\s+(\d+)\s+files?:.*?(\d+)/(\d+)", line)
                if match:
                    current = int(match.group(2)); total_files = max(1, int(match.group(3)))
                    self._emit_subprogress(current / total_files, f"{label} · {current}/{total_files} 个文件")
                    return
                if "You have used a large amount of egress" in line:
                    self._emit_subprogress(0.02, f"{label} · 镜像提示配额/限流，正在继续")

            self._emit_subprogress(0.0, f"{label} · 开始连接模型端点")
            result = self.runner.run_command(command, env=env, cwd=project if project.is_dir() else self.home,
                                             title=f"下载 {dep.name} · {label}", log_env=log_env,
                                             on_output=_model_output)
            self._emit_subprogress(1.0, f"{label} · 下载命令结束")
            sanitize_model_dir_for_mlx_yue(model_dir, config_path(self.config, "vae_dir"), self.logger)
            if result.ok and self._model_complete(dep.id):
                self._used_label = label
                self.logger.log(f"{dep.name} 下载完成并通过存在性校验。", "OK")
                return True
            if result.returncode == 0 and not self._model_complete(dep.id):
                self.logger.log(f"下载命令退出码为 0，但 {dep.name} 的必需文件仍不完整。", "ERR")
            if index + 1 < total:
                self.logger.log("模型端点失败；按策略切换官方端点续传重试（已下载的部分文件保留）。", "WARN")
            else:
                self.logger.log("模型下载未完成；已写入的部分文件不会自动删除。可重试续传，或在卸载页明确选择删除模型。", "WARN")
        return False

    def _install_ffmpeg(self, dep: Dependency) -> bool:
        mirror = self.mirror()
        env_probe = self._env(mirror, official=True)
        brew = self._which("brew", env_probe)
        if not brew:
            guide = self.guide_for("ffmpeg")
            self.logger.log(guide or "未找到 Homebrew，无法自动安装 ffmpeg。", "INFO")
            return False
        attempts = self._make_attempts(mirror, "brew")
        result = self._run_attempts([str(brew), "install", "ffmpeg"], attempts, "安装可选组件 ffmpeg（Homebrew）", self.home)
        return result.ok

    def _install_bridge_script(self, dep: Dependency) -> bool:
        del dep
        source = bundled_bridge_path()
        if not source.is_file():
            self.logger.log(f"内置桥接脚本不存在：{source}", "ERR")
            return False
        project = config_path(self.config, "project_dir")
        target = project / "mlx_yue_http_server.py"
        try:
            project.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
            os.chmod(target, 0o644)
        except OSError as exc:
            self.logger.log(f"复制桥接脚本失败：{exc!r}", "ERR")
            return False
        runner_source = bundled_runner_path()
        if runner_source.is_file():
            try:
                runner_target = project / "mlx_yue_runner.py"
                shutil.copy2(runner_source, runner_target)
                os.chmod(runner_target, 0o644)
                self.logger.log(f"内存压力放宽 runner 已安装：{runner_target}", "OK")
            except OSError as exc:
                self.logger.log(f"复制内存压力 runner 失败（放宽功能不可用）：{exc!r}", "WARN")
        self._used_label = "程序内置副本"
        self.logger.log(f"桥接脚本已安装：{target}", "OK")
        return True

    def bridge_script_outdated(self) -> bool:
        """磁盘上的桥接脚本是否落后于程序内置副本。"""
        target = config_path(self.config, "project_dir") / "mlx_yue_http_server.py"
        source = bundled_bridge_path()
        if not target.is_file() or not source.is_file():
            return False
        try:
            return file_sha256(source) != file_sha256(target)
        except OSError:
            return False

    def refresh_bridge_script_if_outdated(self) -> bool:
        """检测到旧桥接脚本时自动覆盖安装，避免功能修复不生效。"""
        if not self.bridge_script_outdated():
            return False
        source = bundled_bridge_path()
        target = config_path(self.config, "project_dir") / "mlx_yue_http_server.py"
        try:
            shutil.copy2(source, target)
            os.chmod(target, 0o644)
        except OSError as exc:
            self.logger.log(f"自动更新桥接脚本失败：{exc!r}", "ERR")
            return False
        self.logger.log(f"检测到桥接脚本为旧版本，已自动更新为内置副本：{target}", "OK")
        self._sync_runner_to_project()
        return True

    def _sync_runner_to_project(self) -> bool:
        """同步内存压力放宽相关文件到项目目录。

        - mlx_yue_runner.py：包装器通道（作为 sys.executable 显式调用）；
        - sitecustomize.py：sitecustomize 通道（通过 PYTHONPATH 自动加载，
          不依赖桥接脚本是否为新版，作为 runner 失效时的兜底）。
        """
        ok = True
        project = config_path(self.config, "project_dir")
        for source, name in ((bundled_runner_path(), "mlx_yue_runner.py"),
                             (bundled_sitecustomize_path(), "sitecustomize.py")):
            if not source.is_file():
                continue
            target = project / name
            try:
                if target.is_file() and file_sha256(source) == file_sha256(target):
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                os.chmod(target, 0o644)
                self.logger.log(f"已同步内存压力放宽文件：{target}", "OK")
            except OSError as exc:
                self.logger.log(f"同步 {name} 失败：{exc!r}", "WARN")
                ok = False
        return ok

    def install_dep(self, dep_id: str) -> bool:
        dep = self.get(dep_id)
        self._used_label = ""
        guide = self.guide_for(dep_id)
        if guide is not None:
            self.logger.log(guide, "INFO")
            self._record_action(dep, "install", False, "未安装（需要手动指引）")
            self._save_state()
            return False
        if not self._host_ok(f"安装 {dep.name}"):
            self._record_action(dep, "install", False, "宿主机不满足 Apple Silicon macOS")
            self._save_state()
            return False
        self.logger.log(f"开始安装/获取：{dep.name}", "INFO")
        try:
            # 三个模型依赖共用按文件清单下载的实现，需要显式分派，不能按 dep_id 直接拼方法名。
            model_ids = {"ar8bit", "nar_bf16", "vae"}
            method_name = "_install_model" if dep_id in model_ids else "_install_" + dep_id
            action = getattr(self, method_name)
            ok = bool(action(dep))
        except Exception:
            self.logger.log(f"安装 {dep.name} 出现异常：\n{traceback.format_exc().rstrip()}", "ERR")
            ok = False
        self._record_action(dep, "install", ok, self._used_label)
        self._refresh_one(dep)
        if ok and dep.status != "installed":
            self.logger.log(f"{dep.name} 命令已完成，但最终状态检查仍未通过：{dep.note or '路径/架构不符'}", "ERR")
            ok = False
            self._record_action(dep, "install", False, self._used_label)
        self._save_state()
        self.logger.log(f"{dep.name}：{'安装/获取成功' if ok else '安装/获取未完成'}", "OK" if ok else "ERR")
        return ok

    def install_all(self, include_ffmpeg: bool = False) -> List[Tuple[str, str, bool]]:
        """串行一键安装。返回 [(id, name, ok)]。必需项失败即停止；可选 ffmpeg 失败不阻断。"""
        results: List[Tuple[str, str, bool]] = []
        if not self._host_ok("一键安装"):
            return results
        self.logger.log("===== 一键安装全部开始 =====", "INFO")
        ordered = [d for d in sorted(self.deps, key=lambda d: d.order)
                   if not (d.id == "ffmpeg" and not include_ffmpeg)]
        if not include_ffmpeg:
            self.logger.log("未勾选可选组件 ffmpeg，本次跳过该步骤。", "INFO")
        total = len(ordered)
        self._emit_progress("准备开始", 0.0, f"共 {total} 个步骤")
        stop_requested = getattr(self.runner, "stop_requested", False)
        if callable(stop_requested):
            stop_requested = stop_requested()
        for index, dep in enumerate(ordered):
            stop_requested = getattr(self.runner, "stop_requested", False)
            if callable(stop_requested):
                stop_requested = stop_requested()
            if stop_requested:
                self.logger.log("用户请求停止安装：已停止进入后续步骤，已完成的文件保持原样。", "WARN")
                self._emit_progress("安装已停止", 100.0, "已停止后续步骤")
                break
            base = index / float(total) * 100.0 if total else 0.0
            self._emit_progress(dep.name, base, f"步骤 {index + 1}/{total}")
            self._refresh_one(dep)
            if dep.status == "installed":
                self.logger.log(f"跳过已就绪项：{dep.name}", "INFO")
                results.append((dep.id, dep.name, True))
                self._emit_progress(dep.name, (index + 1) / float(total) * 100.0, "已就绪，跳过")
                continue
            if dep.id == "git":
                guide = self.guide_for("git")
                self.logger.log(guide or "缺少 git", "ERR")
                results.append((dep.id, dep.name, False))
                self.logger.log("必需项 git 未就绪，停止后续必需项安装。", "ERR")
                break
            if dep.id == "ffmpeg":
                guide = self.guide_for("ffmpeg")
                if guide:
                    self.logger.log(guide, "WARN")
                    results.append((dep.id, dep.name, False))
                    continue
            self._current_dep_name = dep.name
            self._current_progress_base = base
            self._current_progress_span = 100.0 / float(total) if total else 100.0
            ok = self.install_dep(dep.id)
            results.append((dep.id, dep.name, ok))
            self._emit_progress(dep.name, (index + 1) / float(total) * 100.0, "完成" if ok else "未完成")
            if not ok:
                if dep.optional:
                    self.logger.log(f"可选组件 {dep.name} 失败，不阻断其余流程。", "WARN")
                    continue
                self.logger.log(f"必需项 {dep.name} 失败，停止后续必需项安装。", "ERR")
                break
        ok_count = sum(1 for _, _, ok in results if ok)
        stop_requested = getattr(self.runner, "stop_requested", False)
        if callable(stop_requested):
            stop_requested = stop_requested()
        log_label = "一键安装已停止" if stop_requested else "一键安装结束"
        self.logger.log(f"===== {log_label}：{ok_count}/{len(results)} 项成功 =====", "INFO" if not stop_requested else "WARN")
        self._emit_progress(log_label, 100.0, f"成功 {ok_count}/{len(results)}")
        return results

# ---------------------------------------------------------------------------
# HTTP 桥接进程管理与客户端
# ---------------------------------------------------------------------------

def detect_lan_ip() -> str:
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("10.255.255.255", 1))
        ip = sock.getsockname()[0]
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    return "127.0.0.1"


class BridgeManager:
    """每次仅管理由本程序启动的 mlx-Yue HTTP 桥接进程（独立进程组）。"""

    def __init__(self, store: ConfigStore, runner: AsyncRunner, logger: AppLogger,
                 config_provider: Callable[[], Dict[str, Any]]):
        self.store = store
        self.runner = runner
        self.logger = logger
        self.config_provider = config_provider
        self.home = store.home
        self._lock = threading.RLock()          # 串行化生命周期操作（启动/停止/重启）
        self._state_lock = threading.RLock()    # 只保护 status 与 PID 文件的短读取，避免界面被启动轮询阻塞
        self._proc: Optional[subprocess.Popen] = None
        self._last_returncode: Optional[int] = None
        # 启动前同步项目目录里的桥接脚本（程序更新后旧副本不会自动更新）。
        self.sync_bridge_script: Optional[Callable[[], bool]] = None
        self.sync_runner: Optional[Callable[[], bool]] = None
        # 防休眠守护：锁屏后保持系统唤醒，避免远程任务卡在 queued。
        self._caffeinate_proc: Optional[subprocess.Popen] = None
        self._caffeinate_pid: Optional[int] = None

    @property
    def config(self) -> Dict[str, Any]:
        return self.config_provider()

    def _host_ok(self, action: str) -> bool:
        if sys.platform != "darwin":
            self.logger.log(f"拒绝{action}：只在 macOS 上可用（当前 {sys.platform}）。", "ERR")
            return False
        if platform.machine() != "arm64":
            self.logger.log(f"拒绝{action}：当前 Python 为 {platform.machine()}，请用原生 arm64 Python。", "ERR")
            return False
        return True

    def _read_pid(self) -> Optional[int]:
        try:
            text = self.store.bridge_pid_path.read_text(encoding="utf-8").strip()
            pid = int(text.splitlines()[0].strip())
            return pid if pid > 0 else None
        except Exception:
            return None

    def _clear_pid_if(self, pid: Optional[int]) -> None:
        with self._state_lock:
            try:
                if self._read_pid() == pid or self._read_pid() is None:
                    if self.store.bridge_pid_path.exists():
                        self.store.bridge_pid_path.unlink()
            except OSError:
                pass

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    @staticmethod
    def _pid_is_ours(pid: int) -> bool:
        """用 ps 验证 PID 仍属于独立的 mlx_yue_http_server.py 进程组，避免 PID 复用误杀。"""
        if not BridgeManager._pid_alive(pid):
            return False
        try:
            cp = subprocess.run(
                ["ps", "-p", str(pid), "-o", "pgid=,command="], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace", timeout=4,
            )
        except Exception:
            return False
        if cp.returncode != 0:
            return False
        line = cp.stdout.strip()
        if not line:
            return False
        parts = line.split(None, 1)
        if len(parts) < 2:
            return False
        try:
            pgid = int(parts[0])
        except ValueError:
            return False
        command = parts[1]
        return pgid == pid and "mlx_yue_http_server.py" in command

    def status(self) -> Dict[str, Any]:
        with self._state_lock:
            if self._proc is not None:
                rc = self._proc.poll()
                if rc is None:
                    return {"running": True, "pid": self._proc.pid, "state": "running", "returncode": None}
                pid = self._proc.pid
                self._last_returncode = rc
                self._proc = None
                self._clear_pid_if(pid)
                return {"running": False, "pid": pid, "state": "exited", "returncode": rc}
            pid = self._read_pid()
            if pid is not None and self._pid_is_ours(pid):
                return {"running": True, "pid": pid, "state": "running", "returncode": None}
            if pid is not None:
                # 陈旧 PID 或被其他进程复用：只清理自己的 PID 文件，不发任何信号。
                self._clear_pid_if(pid)
                if self._pid_alive(pid):
                    self.logger.log(f"bridge.pid 中的 PID {pid} 已属于其他进程；不会向它发送信号，仅清理陈旧记录。", "WARN")
                    return {"running": False, "pid": None, "state": "stale", "returncode": None}
            return {"running": False, "pid": None, "state": "stopped", "returncode": self._last_returncode}

    def is_running(self) -> bool:
        return bool(self.status().get("running"))

    def _local_host(self, cfg: Optional[Dict[str, Any]] = None) -> str:
        cfg = cfg or self.config
        host = str(cfg.get("bridge_host", "127.0.0.1")).strip()
        if host in ("", "0.0.0.0", "::", "[::]"):
            return "127.0.0.1"
        return host

    def local_base_url(self, cfg: Optional[Dict[str, Any]] = None) -> str:
        cfg = cfg or self.config
        return f"http://{self._local_host(cfg)}:{int(cfg.get('bridge_port', 8765))}"

    def local_health_url(self, cfg: Optional[Dict[str, Any]] = None) -> str:
        return self.local_base_url(cfg) + "/health"

    def lan_base_url(self, cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
        cfg = cfg or self.config
        host = str(cfg.get("bridge_host", "")).strip()
        port = int(cfg.get("bridge_port", 8765))
        if host in ("127.0.0.1", "localhost", "::1"):
            return None
        if host in ("0.0.0.0", "::", "[::]", ""):
            host = detect_lan_ip()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        return f"http://{host}:{port}"

    def lan_health_url(self, cfg: Optional[Dict[str, Any]] = None) -> Optional[str]:
        base = self.lan_base_url(cfg)
        return base + "/health" if base else None

    @staticmethod
    def _probe_health(base_url: str, timeout: float = 1.2) -> Optional[Dict[str, Any]]:
        try:
            request = urllib.request.Request(base_url + "/health", headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                if int(getattr(response, "status", 0) or 0) != 200:
                    return None
                data = json.loads(response.read().decode("utf-8"))
                return data if isinstance(data, dict) and data.get("ok") is True else None
        except Exception:
            return None

    @staticmethod
    def _port_open(host: str, port: int) -> bool:
        target = host
        if host in ("0.0.0.0", "::", "", "localhost"):
            target = "127.0.0.1"
        try:
            with socket.create_connection((target, port), timeout=0.8):
                return True
        except OSError:
            return False

    def _signal_group(self, pid: int, sig: int) -> None:
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            pass
        except PermissionError:
            self.logger.log(f"无权限向进程组 {pid} 发送信号 {sig}。", "ERR")
            raise

    def _terminate_pid(self, pid: int, proc: Optional[subprocess.Popen] = None, timeout: float = 5.0) -> bool:
        def alive() -> bool:
            if proc is not None:
                return proc.poll() is None
            return self._pid_alive(pid) and self._pid_is_ours(pid)

        if not alive():
            return True
        self.logger.log(f"向桥接进程组 {pid} 发送 SIGTERM（优雅停止）。", "INFO")
        try:
            self._signal_group(pid, signal.SIGTERM)
        except PermissionError:
            return False
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not alive():
                return True
            time.sleep(0.15)
        if alive():
            self.logger.log(f"等待 {timeout:.0f} 秒仍未退出，向进程组 {pid} 发送 SIGKILL。", "WARN")
            try:
                self._signal_group(pid, signal.SIGKILL)
            except PermissionError:
                return False
            deadline2 = time.monotonic() + 3.0
            while time.monotonic() < deadline2:
                if not alive():
                    return True
                time.sleep(0.1)
        return not alive()

    def tail_log(self, max_lines: int = 200) -> str:
        return tail_file(self.store.bridge_log_path, max_lines=max_lines)

    def start(self) -> Dict[str, Any]:
        with self._lock:
            if not self._host_ok("启动 HTTP 桥接"):
                return {"ok": False, "message": "仅支持原生 arm64 macOS。"}
            st = self.status()
            if st.get("running"):
                msg = f"桥接已在运行（PID {st['pid']}），无需重复启动。"
                self.logger.log(msg, "INFO")
                return {"ok": True, "pid": st["pid"], "message": msg}
            cfg = self.config
            errors = validate_bridge_fields(cfg)
            if errors:
                msg = "桥接设置无效：" + "；".join(errors)
                self.logger.log(msg, "ERR")
                return {"ok": False, "message": msg}
            project = config_path(cfg, "project_dir")
            python = project / ".venv" / "bin" / "python"
            cli = project / ".venv" / "bin" / "mlx-yue"
            script = project / "mlx_yue_http_server.py"
            model = config_path(cfg, "model_dir")
            vae = config_path(cfg, "vae_dir")
            sanitize_model_dir_for_mlx_yue(model, vae, self.logger)
            # 桥接脚本是安装时复制到项目目录的一份，程序更新不会自动同步；
            # 这里在启动前检测落后版本并自动覆盖，避免修复不生效。
            if self.sync_bridge_script is not None:
                try:
                    if self.sync_bridge_script():
                        script = config_path(cfg, "project_dir") / "mlx_yue_http_server.py"
                except Exception as exc:
                    self.logger.log(f"检查桥接脚本版本失败：{exc!r}", "WARN")
            # 内存压力放宽 runner 也要随启动同步；否则即使压力上限设为 2/4 也不生效。
            if self.sync_runner is not None:
                try:
                    self.sync_runner()
                except Exception as exc:
                    self.logger.log(f"同步内存压力 runner 失败：{exc!r}", "WARN")
            checks = [
                (python.is_file(), f"虚拟环境解释器不存在：{python}"),
                (cli.is_file(), f"mlx-yue CLI 不存在：{cli}（请先创建虚拟环境）"),
                (script.is_file(), f"桥接脚本不存在：{script}（请先安装 HTTP 桥接脚本）"),
                (model.is_dir(), f"模型目录不存在：{model}（请先下载模型）"),
                (vae.is_dir(), f"VAE 目录不存在：{vae}（请先下载 VAE）"),
            ]
            for ok, msg in checks:
                if not ok:
                    self.logger.log("无法启动桥接：" + msg, "ERR")
                    return {"ok": False, "message": msg}
            host = str(cfg.get("bridge_host", "0.0.0.0")).strip()
            port = int(cfg.get("bridge_port", 8765))
            token = str(cfg.get("bridge_token", "") or "")
            if self._port_open(host, port):
                msg = (f"端口 {port} 已被占用。可能已有其他桥接或未知进程在监听；"
                       "本程序不会杀未知进程。请停止占用端口的服务或更换端口后重试。")
                self.logger.log(msg, "ERR")
                return {"ok": False, "message": msg, "port_occupied": True}
            try:
                self.store.ensure_config_dir()
                env = add_tool_paths(MirrorConfig.from_config(cfg).env(official=True), self.home, project)
                env["MLX_ENABLE_TF32"] = "0"
                env["MLX_YUE_MODEL"] = str(model)
                env["MLX_YUE_VAE"] = str(vae)
                env["MLX_YUE_CLI"] = str(cli)
                env["MLX_YUE_TOKEN"] = token
                env["MLX_YUE_REQUIRE_AC"] = "1" if cfg.get("require_ac", True) else "0"
                budget = cfg.get("memory_budget_gib", None)
                if budget is not None:
                    env["MLX_YUE_MEMORY_BUDGET_GIB"] = ("%g" % float(budget))
                else:
                    env.pop("MLX_YUE_MEMORY_BUDGET_GIB", None)
                try:
                    pressure_level = int(cfg.get("max_pressure_level", 1))
                except Exception:
                    pressure_level = 1
                if pressure_level not in (1, 2, 4):
                    pressure_level = 1
                env["MLX_YUE_MAX_PRESSURE_LEVEL"] = str(pressure_level)
                argv = [str(python), str(script), "--host", host, "--port", str(port)]
                self.logger.log("任务：启动 HTTP 桥接", "CMD")
                self.logger.log("$ " + shlex.join(argv), "CMD")
                for key in ("MLX_ENABLE_TF32", "MLX_YUE_MODEL", "MLX_YUE_VAE", "MLX_YUE_CLI", "MLX_YUE_TOKEN", "MLX_YUE_REQUIRE_AC", "MLX_YUE_MAX_PRESSURE_LEVEL"):
                    shown = "***" if key == "MLX_YUE_TOKEN" and token else env[key]
                    self.logger.log(f"  {key}={shown}", "ENV")
                self.logger.log(f"  HF_ENDPOINT={env.get('HF_ENDPOINT', '')}", "ENV")
                log_header = (f"\n===== {now_iso()} 启动桥接 host={host} port={port} =====\n").encode("utf-8")
                with open(self.store.bridge_log_path, "ab") as log_handle:
                    log_handle.write(log_header)
                    log_handle.flush()
                    self._start_caffeinate()
                    proc = subprocess.Popen(
                        argv, cwd=str(project), env=env, stdin=subprocess.DEVNULL,
                        stdout=log_handle, stderr=subprocess.STDOUT, start_new_session=True, close_fds=True,
                    )
                self._proc = proc
                self._last_returncode = None
                atomic_write_text(self.store.bridge_pid_path, f"{proc.pid}\n", mode=0o600)
                self.logger.log(f"桥接进程已创建：PID {proc.pid}，等待 /health 就绪……", "INFO")
            except Exception as exc:
                msg = f"启动桥接失败：{exc!r}"
                self.logger.log(msg + "\n" + traceback.format_exc().rstrip(), "ERR")
                return {"ok": False, "message": msg}
            base_url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', '') else host}:{port}"
            deadline = time.monotonic() + 15.0
            health: Optional[Dict[str, Any]] = None
            while time.monotonic() < deadline:
                rc = proc.poll()
                if rc is not None:
                    break
                health = self._probe_health(base_url)
                if health is not None:
                    break
                time.sleep(0.25)
            if health is not None and proc.poll() is None:
                self.logger.log(f"桥接已就绪：{base_url}/health 返回 200，PID {proc.pid}。", "OK")
                return {"ok": True, "pid": proc.pid, "message": f"桥接已启动，PID {proc.pid}。"}
            rc = proc.poll()
            if rc is not None:
                self._last_returncode = rc
                self._proc = None
                self._clear_pid_if(proc.pid)
                msg = f"桥接进程提前退出（退出码 {rc}）。请查看 bridge.log / 最新日志。"
                self.logger.log(msg, "ERR")
                tail = self.tail_log(40)
                if tail:
                    self.logger.log("bridge.log 末尾：\n" + tail, "ERR")
                return {"ok": False, "message": msg}
            self._terminate_pid(proc.pid, proc, timeout=4.0)
            self._proc = None
            self._clear_pid_if(proc.pid)
            msg = "桥接启动超时：/health 在 15 秒内未返回 200。已停止本次启动的进程，请查看 bridge.log。"
            self.logger.log(msg, "ERR")
            return {"ok": False, "message": msg}

    def _start_caffeinate(self) -> None:
        """启动 caffeinate 防休眠断言，让系统锁屏后仍保持唤醒。

        -d 阻止空闲睡眠（合盖/手动睡眠仍会挂起）；
        -i 忽略常用于外接显示器的空闲睡眠；
        不使用 -w（需要 root，本程序不 sudo）。
        没有 caffeinate 或启动失败时不阻断桥接，只记录警告。
        """
        if sys.platform != "darwin":
            return
        if self._caffeinate_proc is not None and self._caffeinate_proc.poll() is None:
            return
        for flag in ("-d", "-i"):
            try:
                proc = subprocess.Popen(
                    ["/usr/bin/caffeinate", flag],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL, start_new_session=True,
                )
            except Exception as exc:
                self.logger.log(f"启动 caffeinate 防休眠失败（{flag}）：{exc!r}", "WARN")
                continue
            time.sleep(0.2)
            if proc.poll() is None:
                self._caffeinate_proc = proc
                self._caffeinate_pid = proc.pid
                self.logger.log(
                    f"已启用 caffeinate {flag} 防休眠（PID {proc.pid}）：锁屏后系统保持唤醒，远程任务不会卡在排队。", "INFO")
                return
            self.logger.log(f"caffeinate {flag} 启动后立即退出（退出码 {proc.returncode}），未启用防休眠。", "WARN")

    def _stop_caffeinate(self) -> None:
        proc = self._caffeinate_proc
        pid = self._caffeinate_pid
        self._caffeinate_proc = None
        self._caffeinate_pid = None
        if proc is None:
            return
        try:
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except Exception:
                    proc.kill()
        except Exception:
            pass
        if pid:
            self.logger.log(f"已停止 caffeinate 防休眠进程（PID {pid}）。", "INFO")

    def stop(self) -> Dict[str, Any]:
        with self._lock:
            self._stop_caffeinate()
            if sys.platform != "darwin":
                self.logger.log("拒绝停止桥接：只在 macOS 上可用。", "ERR")
                return {"ok": False, "message": "仅支持 macOS。"}
            st = self.status()
            if not st.get("running"):
                pid = st.get("pid")
                if pid:
                    self._clear_pid_if(pid)
                self.logger.log("桥接当前未运行。", "INFO")
                return {"ok": True, "message": "桥接已经是停止状态。"}
            pid = int(st["pid"])
            own_proc = self._proc if (self._proc is not None and self._proc.pid == pid) else None
            if own_proc is None and not self._pid_is_ours(pid):
                self.logger.log(f"PID {pid} 无法确认属于本程序启动的桥接，拒绝发送信号。", "ERR")
                return {"ok": False, "message": "无法确认桥接进程归属，未发送信号。"}
            try:
                stopped = self._terminate_pid(pid, own_proc, timeout=5.0)
            except Exception as exc:
                self.logger.log(f"停止桥接异常：{exc!r}", "ERR")
                return {"ok": False, "message": f"停止桥接异常：{exc!r}"}
            if stopped:
                self._proc = None
                self._last_returncode = 0
                self._clear_pid_if(pid)
                self.logger.log(f"桥接已停止（PID {pid}，进程组已退出）。", "OK")
                return {"ok": True, "message": f"桥接已停止（PID {pid}）。"}
            msg = f"桥接 PID {pid} 未能停止，请检查权限或手动排查。"
            self.logger.log(msg, "ERR")
            return {"ok": False, "message": msg}

    def restart(self) -> Dict[str, Any]:
        with self._lock:
            st = self.status()
            if st.get("running"):
                result = self.stop()
                if not result.get("ok"):
                    return result
            return self.start()


class BridgeApiError(Exception):
    def __init__(self, message: str, status: int = 0):
        super().__init__(message)
        self.message = message
        self.status = status


def parse_content_disposition_filename(header: Optional[str]) -> str:
    if not header:
        return ""
    match = re.search(r"filename\*\s*=\s*([^;]+)", header, flags=re.IGNORECASE)
    if match:
        raw = match.group(1).strip().strip('"')
        try:
            if "''" in raw:
                raw = urllib.parse.unquote(raw.split("''", 1)[1], encoding="utf-8", errors="replace")
            else:
                raw = urllib.parse.unquote(raw)
            return raw
        except Exception:
            pass
    match = re.search(r'filename\s*=\s*"([^"]+)"', header, flags=re.IGNORECASE)
    if match:
        return match.group(1)
    match = re.search(r"filename\s*=\s*([^;]+)", header, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip().strip('"')
    return ""


def sanitize_audio_filename(name: Optional[str], job_id: str = "") -> str:
    raw = str(name or "").replace("\\", "/").split("/")[-1]
    raw = re.sub(r"[\x00-\x1f\x7f<>:\"|?*]", "_", raw).strip().strip(".")
    if raw in ("", ".", ".."):
        safe_job = re.sub(r"[^A-Za-z0-9_-]", "", str(job_id or "")) or "audio"
        raw = safe_job + ".flac"
    ext = Path(raw).suffix.lower()
    if ext not in AUDIO_EXTS:
        raw = raw + ".flac"
    if len(raw) > 180:
        suffix = Path(raw).suffix
        raw = raw[:180 - len(suffix)] + suffix
    return raw


class BridgeClient:
    """本机回环调用 HTTP 桥接的 JSON API；不在任何日志中输出 Token。"""

    def __init__(self, logger: AppLogger, config_provider: Callable[[], Dict[str, Any]]):
        self.logger = logger
        self.config_provider = config_provider

    def _base(self) -> str:
        cfg = self.config_provider()
        host = str(cfg.get("bridge_host", "127.0.0.1")).strip()
        if host in ("", "0.0.0.0", "::", "[::]"):
            host = "127.0.0.1"
        return f"http://{host}:{int(cfg.get('bridge_port', 8765))}"

    def _headers(self, extra: Optional[Dict[str, str]] = None) -> Dict[str, str]:
        headers = {"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/json"}
        token = str(self.config_provider().get("bridge_token", "") or "")
        if token:
            headers["X-API-Key"] = token
        if extra:
            headers.update(extra)
        return headers

    def _request_json(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None,
                      timeout: float = 15.0) -> Dict[str, Any]:
        url = self._base() + path
        data = None
        headers = self._headers()
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise BridgeApiError("桥接返回了非对象 JSON。")
                return parsed
        except BridgeApiError:
            raise
        except urllib.error.HTTPError as exc:
            code = int(exc.code)
            body = ""
            try:
                body = exc.read().decode("utf-8", errors="replace")
                err = json.loads(body)
                msg = str(err.get("error", "")) if isinstance(err, dict) else ""
            except Exception:
                msg = ""
            if code == 401:
                friendly = "HTTP 401：Token 不匹配或缺失。请核对桥接页 Token 是否与运行中的服务一致。"
            elif code == 404:
                friendly = "HTTP 404：任务或端点不存在（桥接重启后内存任务列表会清空）。"
            elif code == 409:
                friendly = "HTTP 409：音频尚未就绪或暂时不可下载。"
            else:
                friendly = f"HTTP {code} 请求失败" + (f"：{msg}" if msg else f"：{body[:200]}")
            raise BridgeApiError(friendly, code)
        except urllib.error.URLError as exc:
            raise BridgeApiError(f"无法连接本机桥接 {self._base()}：{exc.reason}。请在“HTTP 桥接”页确认服务正在运行。")
        except (socket.timeout, TimeoutError):
            raise BridgeApiError("访问本机桥接超时，请稍后重试。")
        except Exception as exc:
            raise BridgeApiError(f"访问桥接失败：{exc!r}")

    def health(self) -> Dict[str, Any]:
        return self._request_json("GET", "/health", timeout=3.0)

    def submit(self, style: str, lyrics: str, seed: int, extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"style": style, "lyrics": lyrics, "seed": int(seed)}
        if extra:
            payload.update(extra)
        result = self._request_json("POST", "/generate", payload, timeout=20.0)
        if not result.get("ok") or not result.get("job_id"):
            raise BridgeApiError("桥接未返回 job_id：" + json.dumps(result, ensure_ascii=False)[:300])
        return result

    def status(self, job_id: str) -> Dict[str, Any]:
        return self._request_json("GET", "/status/" + urllib.parse.quote(str(job_id), safe=""), timeout=10.0)

    def jobs(self) -> Dict[str, Any]:
        return self._request_json("GET", "/jobs", timeout=10.0)

    def download(self, job_id: str, dest_dir: Path, suggested_name: Optional[str] = None) -> Path:
        dest_dir = Path(dest_dir).expanduser()
        dest_dir.mkdir(parents=True, exist_ok=True)
        url = self._base() + "/download/" + urllib.parse.quote(str(job_id), safe="")
        headers = self._headers({"Accept": "application/octet-stream"})
        request = urllib.request.Request(url, headers=headers, method="GET")
        try:
            with urllib.request.urlopen(request, timeout=300.0) as response:
                header_name = parse_content_disposition_filename(response.headers.get("Content-Disposition"))
                filename = sanitize_audio_filename(header_name or suggested_name, job_id)
                final = dest_dir / filename
                if final.exists():
                    stem, suffix = final.stem, final.suffix
                    index = 1
                    while True:
                        candidate = dest_dir / f"{stem}-{index}{suffix}"
                        if not candidate.exists():
                            final = candidate
                            break
                        index += 1
                part = dest_dir / (final.name + ".part")
                total = 0
                try:
                    with open(part, "wb") as handle:
                        while True:
                            chunk = response.read(1024 * 64)
                            if not chunk:
                                break
                            handle.write(chunk)
                            total += len(chunk)
                    if total <= 0:
                        raise BridgeApiError("下载结果为空文件，未保存。")
                    os.replace(part, final)
                except Exception:
                    try:
                        if part.exists():
                            part.unlink()
                    except OSError:
                        pass
                    raise
            return final
        except BridgeApiError:
            raise
        except urllib.error.HTTPError as exc:
            code = int(exc.code)
            if code == 409:
                raise BridgeApiError("HTTP 409：音频还没生成完成，暂时不能下载。", 409)
            if code == 401:
                raise BridgeApiError("HTTP 401：Token 不匹配，无法下载。", 401)
            if code == 404:
                raise BridgeApiError("HTTP 404：任务不存在。", 404)
            raise BridgeApiError(f"下载失败：HTTP {code}", code)
        except urllib.error.URLError as exc:
            raise BridgeApiError(f"下载失败，无法连接桥接：{exc.reason}")
        except (socket.timeout, TimeoutError):
            raise BridgeApiError("下载音频超时，请稍后重试。")
        except BridgeApiError:
            raise
        except Exception as exc:
            raise BridgeApiError(f"下载失败：{exc!r}")


# ---------------------------------------------------------------------------
# 输出目录
# ---------------------------------------------------------------------------

def is_within(path: Path, root: Path) -> bool:
    try:
        Path(path).resolve(strict=False).relative_to(Path(root).resolve(strict=False))
        return True
    except Exception:
        return False


class OutputManager:
    def __init__(self, runner: AsyncRunner, logger: AppLogger, config_provider: Callable[[], Dict[str, Any]]):
        self.runner = runner
        self.logger = logger
        self.config_provider = config_provider

    @property
    def config(self) -> Dict[str, Any]:
        return self.config_provider()

    def cli_root(self) -> Path:
        return config_path(self.config, "cli_output_dir")

    def jobs_root(self) -> Path:
        return config_path(self.config, "bridge_jobs_dir")

    def downloads_dir(self) -> Path:
        return self.cli_root() / "gui-downloads"

    def _entry(self, path: Path, source: str) -> Optional[Dict[str, Any]]:
        try:
            if not path.is_file() or path.suffix.lower() not in AUDIO_EXTS:
                return None
            stat = path.stat()
            return {
                "path": str(path), "name": path.name, "size": stat.st_size,
                "mtime": stat.st_mtime, "source": source,
            }
        except OSError:
            return None

    def scan(self) -> List[Dict[str, Any]]:
        entries: List[Dict[str, Any]] = []
        cli_root = self.cli_root()
        if cli_root.is_dir():
            try:
                for path in cli_root.rglob("*"):
                    try:
                        if not path.is_file() or not is_within(path, cli_root):
                            continue
                        rel = path.relative_to(cli_root)
                        source = "GUI 下载" if rel.parts and rel.parts[0] == "gui-downloads" else "CLI 输出"
                        entry = self._entry(path, source)
                        if entry:
                            entries.append(entry)
                    except OSError:
                        continue
            except OSError:
                pass
        jobs_root = self.jobs_root()
        if jobs_root.is_dir():
            try:
                for job_dir in sorted(jobs_root.iterdir()):
                    if not job_dir.is_dir() or job_dir.is_symlink():
                        continue
                    output_dir = job_dir / "output"
                    if not output_dir.is_dir():
                        continue
                    for path in output_dir.rglob("*"):
                        try:
                            if not path.is_file() or not is_within(path, output_dir):
                                continue
                            source = "桥接任务 " + (job_dir.name[:8] or job_dir.name)
                            entry = self._entry(path, source)
                            if entry:
                                entries.append(entry)
                        except OSError:
                            continue
            except OSError:
                pass
        entries.sort(key=lambda e: float(e["mtime"]), reverse=True)
        return entries

    def _validate_audio_path(self, path: Path) -> Optional[Path]:
        candidate = Path(path)
        if candidate.is_symlink():
            self.logger.log(f"拒绝删除符号链接：{candidate}", "ERR")
            return None
        try:
            resolved = candidate.resolve(strict=True)
        except OSError:
            self.logger.log(f"文件不存在：{candidate}", "ERR")
            return None
        roots: List[Path] = []
        if self.cli_root().exists():
            roots.append(self.cli_root())
        jobs_root = self.jobs_root()
        if jobs_root.is_dir():
            for job_dir in jobs_root.iterdir():
                if job_dir.is_dir() and not job_dir.is_symlink():
                    out = job_dir / "output"
                    if out.is_dir():
                        roots.append(out)
        allowed = any(is_within(resolved, root) for root in roots)
        if not allowed:
            self.logger.log(f"拒绝操作：{resolved} 不在允许的输出目录内。", "ERR")
            return None
        if resolved.suffix.lower() not in AUDIO_EXTS:
            self.logger.log(f"拒绝操作：{resolved} 不是受支持的音频文件。", "ERR")
            return None
        return resolved

    def delete_file(self, path: Path) -> bool:
        resolved = self._validate_audio_path(Path(path))
        if resolved is None or not resolved.is_file():
            return False
        try:
            size = resolved.stat().st_size
            resolved.unlink()
            self.logger.log(f"已删除音频：{path}（释放 {format_size(size)}）", "OK")
            return True
        except OSError as exc:
            self.logger.log(f"删除音频失败：{path}：{exc!r}", "ERR")
            return False

    def remove_empty_job_dirs(self) -> int:
        jobs_root = self.jobs_root()
        if not jobs_root.is_dir():
            self.logger.log("尚无桥接任务目录，无需清理。", "INFO")
            return 0
        removed = 0
        for job_dir in sorted(jobs_root.iterdir()):
            if not job_dir.is_dir() or job_dir.is_symlink():
                continue
            output_dir = job_dir / "output"
            if output_dir.is_dir() and not output_dir.is_symlink():
                try:
                    if not any(output_dir.iterdir()):
                        output_dir.rmdir()
                        removed += 1
                except OSError:
                    pass
            try:
                if job_dir.is_dir() and not any(job_dir.iterdir()):
                    job_dir.rmdir()
                    removed += 1
            except OSError:
                pass
        self.logger.log(f"空任务目录清理完成：移除 {removed} 个空目录。" if removed else "没有发现可清理的空任务目录。", "INFO")
        return removed

    def open_system(self, path: Path) -> bool:
        if sys.platform != "darwin":
            self.logger.log("打开 Finder/播放音频只在 macOS 上可用。", "ERR")
            return False
        target = Path(path)
        if target.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        elif not target.exists():
            self.logger.log(f"路径不存在：{target}", "ERR")
            return False
        try:
            subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
            return True
        except Exception as exc:
            self.logger.log(f"无法用系统打开 {target}：{exc!r}", "ERR")
            return False

    def play(self, path: Path) -> bool:
        resolved = self._validate_audio_path(Path(path))
        if resolved is None or not resolved.is_file():
            return False
        if sys.platform != "darwin":
            self.logger.log("播放音频只在 macOS 上可用。", "ERR")
            return False
        afplay = shutil.which("afplay") or ("/usr/bin/afplay" if Path("/usr/bin/afplay").exists() else None)
        try:
            if afplay:
                subprocess.Popen([afplay, str(resolved)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                self.logger.log(f"正在播放：{resolved.name}", "INFO")
                return True
            return self.open_system(resolved)
        except Exception as exc:
            self.logger.log(f"播放失败：{exc!r}", "ERR")
            return False


# ---------------------------------------------------------------------------
# 卸载管理
# ---------------------------------------------------------------------------

def default_uninstall_options() -> Dict[str, bool]:
    return {
        "stop_bridge": True,
        "venv": True,
        "bridge_script": True,
        "project_dir": False,
        "models": False,
        "outputs": False,
        "uv": False,
        "python312": False,
    }


class UninstallManager:
    """危险操作统一入口：展示绝对路径、估算空间、按范围删除，不调用 sudo。"""

    def __init__(self, store: ConfigStore, runner: AsyncRunner, logger: AppLogger,
                 config_provider: Callable[[], Dict[str, Any]], bridge: BridgeManager, dep: DepManager):
        self.store = store
        self.runner = runner
        self.logger = logger
        self.config_provider = config_provider
        self.bridge = bridge
        self.dep = dep
        self.home = store.home
        self.progress_callback: Optional[Callable[[str, float, str], None]] = None

    @property
    def config(self) -> Dict[str, Any]:
        return self.config_provider()

    def _host_ok(self, action: str) -> bool:
        if sys.platform != "darwin":
            self.logger.log(f"拒绝{action}：只在 macOS 上可用（当前 {sys.platform}）。", "ERR")
            return False
        if platform.machine() != "arm64":
            self.logger.log(f"拒绝{action}：当前 Python 架构 {platform.machine()}，请用原生 arm64 Python。", "ERR")
            return False
        return True

    def _existing(self, path: Path) -> bool:
        return path.exists() or path.is_symlink()

    def _emit_progress(self, phase: str, percent: float, detail: str = "") -> None:
        if self.progress_callback is None:
            return
        try:
            self.progress_callback(phase, min(100.0, max(0.0, float(percent))), detail)
        except Exception:
            pass

    def _collect_audio(self) -> List[Path]:
        found: List[Path] = []
        cli_root = config_path(self.config, "cli_output_dir")
        if cli_root.is_dir():
            for p in cli_root.rglob("*"):
                try:
                    if p.is_file() and not p.is_symlink() and p.suffix.lower() in AUDIO_EXTS and is_within(p, cli_root):
                        found.append(p.resolve())
                except OSError:
                    pass
        jobs_root = config_path(self.config, "bridge_jobs_dir")
        if jobs_root.is_dir():
            try:
                for job_dir in jobs_root.iterdir():
                    if not job_dir.is_dir() or job_dir.is_symlink():
                        continue
                    out = job_dir / "output"
                    if not out.is_dir():
                        continue
                    for p in out.rglob("*"):
                        try:
                            if p.is_file() and not p.is_symlink() and p.suffix.lower() in AUDIO_EXTS and is_within(p, out):
                                found.append(p.resolve())
                        except OSError:
                            pass
            except OSError:
                pass
        return found

    def _is_protected_path(self, path: Path) -> bool:
        try:
            abs_path = Path(os.path.abspath(str(path)))
        except Exception:
            return True
        home_abs = Path(os.path.abspath(str(self.home)))
        if abs_path == Path(abs_path.anchor):
            return True
        if abs_path == home_abs:
            return True
        try:
            abs_path.relative_to(home_abs)
            return False
        except ValueError:
            return True

    def build_plan(self, options: Dict[str, Any]) -> Dict[str, Any]:
        opts = default_uninstall_options()
        for key in opts:
            opts[key] = bool(options.get(key, opts[key]))
        paths: List[Path] = []
        actions: List[str] = []
        notes: List[str] = []
        project = config_path(self.config, "project_dir")
        bridge_status = self.bridge.status()
        running = bool(bridge_status.get("running"))
        if opts["stop_bridge"]:
            if running:
                actions.append(f"[停止进程组] HTTP 桥接服务（PID {bridge_status.get('pid')}）")
            else:
                actions.append("[停止] HTTP 桥接服务（当前未运行）")
        if opts["python312"]:
            dep = self.dep.get("python312")
            actions.append(f"[执行卸载] uv python uninstall 3.12（{dep.path or 'uv 管理的 Python 3.12'}；可能影响其他项目）")
        if opts["project_dir"]:
            if self._existing(project):
                paths.append(project)
        else:
            if opts["venv"]:
                venv = project / ".venv"
                if self._existing(venv):
                    paths.append(venv)
            if opts["bridge_script"]:
                script = project / "mlx_yue_http_server.py"
                if self._existing(script):
                    paths.append(script)
            if opts["models"]:
                model_dir = config_path(self.config, "model_dir")
                for p in (model_dir / "ar-8bit.safetensors", model_dir / "nar-bf16.safetensors"):
                    if self._existing(p):
                        paths.append(p)
                vae = config_path(self.config, "vae_dir")
                if self._existing(vae):
                    paths.append(vae)
            if opts["outputs"]:
                paths.extend(self._collect_audio())
        if opts["uv"]:
            for p in (self.home / ".local" / "bin" / "uv", self.home / ".local" / "bin" / "uvx"):
                if self._existing(p):
                    paths.append(p)
        # 去重并按绝对路径归并：已选目录祖先时不再单列其子路径。
        unique: List[Path] = []
        seen_abs = set()
        for p in paths:
            abs_text = os.path.abspath(str(p))
            if abs_text not in seen_abs:
                seen_abs.add(abs_text)
                unique.append(Path(abs_text))
        final_paths: List[Path] = []
        for p in sorted(unique, key=lambda x: len(str(x))):
            covered = False
            for parent in final_paths:
                try:
                    p.relative_to(parent)
                    if parent.is_dir() and not parent.is_symlink():
                        covered = True
                        break
                except ValueError:
                    pass
            if not covered:
                final_paths.append(p)
        # 保持更直观的顺序：非输出文件按项目相关优先，音频文件随后。
        estimate = 0
        for p in final_paths:
            if self._existing(p):
                if p.is_dir() and not p.is_symlink():
                    estimate += self.dep._tree_size(p)
                else:
                    try:
                        estimate += p.lstat().st_size
                    except OSError:
                        pass
        if opts["python312"]:
            dep = self.dep.get("python312")
            if dep.status == "installed":
                estimate += max(0, int(dep.size_bytes or 0))
        has_delete = bool(final_paths)
        if running and not opts["stop_bridge"] and (has_delete or opts["python312"]):
            notes.append("HTTP 桥接仍在运行：必须先勾选“停止 HTTP 桥接服务”才能删除虚拟环境/脚本/项目/模型/输出或卸载 uv/Python。")
        if opts["project_dir"]:
            notes.append("删除项目目录是完整卸载：会同时删除本管理器的配置、状态与日志目录 .yue2_mac_manager，之后界面回到初始默认值。")
        if opts["uv"]:
            notes.append("移除 uv 可能影响其他使用 ~/.local/bin/uv 的项目。")
        if opts["python312"]:
            notes.append("卸载 uv 管理的 Python 3.12 可能影响其他虚拟环境，不建议在共享环境执行。")
        if not has_delete and not opts["stop_bridge"] and not opts["python312"]:
            notes.append("当前没有可删除的已存在路径；请选择范围或先完成安装。")
        lines = actions + [f"[删除] {p}" for p in final_paths]
        return {
            "options": opts, "delete_paths": [str(p) for p in final_paths], "actions": actions,
            "display_lines": lines, "estimate": estimate, "notes": notes,
            "bridge_running": running, "stop_pid": bridge_status.get("pid") if running else None,
            "project_path": str(project),
        }

    def _delete_path(self, path: Path) -> bool:
        if not self._existing(path):
            return True
        if self._is_protected_path(path):
            self.logger.log(f"拒绝删除受保护路径：{path}", "ERR")
            return False
        try:
            if path.is_symlink():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
            self.logger.log(f"已删除：{path}", "OK")
            return True
        except OSError as exc:
            self.logger.log(f"删除失败：{path}：{exc!r}", "ERR")
            return False

    def _run_python_uninstall(self) -> bool:
        env = add_tool_paths(os.environ.copy(), self.home, config_path(self.config, "project_dir"))
        uv = self.home / ".local" / "bin" / "uv"
        if not uv.is_file():
            found = shutil.which("uv", path=env.get("PATH", ""))
            if not found:
                self.logger.log("卸载 Python 3.12 失败：未找到 uv。", "ERR")
                return False
            uv = Path(found)
        result = self.runner.run_command([str(uv), "python", "uninstall", "3.12"], env=env, cwd=self.home,
                                         title="卸载 uv 管理的 Python 3.12", log_env={"UV_UNINSTALL_TARGET": "3.12"})
        return result.ok

    def perform(self, options: Dict[str, Any]) -> Dict[str, Any]:
        res: Dict[str, Any] = {"ok": False, "messages": [], "removed": [], "failed": [],
                               "project_removed": False, "python_removed": False}

        def say(text: str, level: str = "INFO") -> None:
            self.logger.log(text, level)
            res["messages"].append(text)

        if not self._host_ok("卸载"):
            res["messages"].append("仅支持原生 arm64 macOS。")
            return res
        plan = self.build_plan(options)
        opts = plan["options"]
        if not any(opts.values()):
            say("未选择任何卸载操作。", "WARN")
            res["messages"][-1] = "未选择任何操作。"
            res["failed"].append("empty")
            return res
        say("===== 开始执行卸载 =====", "INFO")
        total_steps = len(plan["delete_paths"]) + (1 if opts["stop_bridge"] else 0) + (1 if opts["python312"] else 0)
        total_steps = max(1, total_steps)
        done_steps = 0
        self._emit_progress("开始卸载", 0.0, f"共 {total_steps} 个步骤")
        if opts["stop_bridge"]:
            self._emit_progress("停止桥接", done_steps / float(total_steps) * 100.0, "正在停止 HTTP 桥接")
            stop_result = self.bridge.stop()
            done_steps += 1
            if not stop_result.get("ok"):
                say("停止桥接失败，已中止卸载：" + str(stop_result.get("message", "")), "ERR")
                self._emit_progress("已中止", 100.0, "停止桥接失败")
                return res
            self._emit_progress("停止桥接", done_steps / float(total_steps) * 100.0, "桥接已停止")
        elif self.bridge.is_running() and (plan["delete_paths"] or opts["python312"]):
            say("拒绝卸载：HTTP 桥接仍在运行，而“停止 HTTP 桥接服务”未勾选。请先停止桥接。", "ERR")
            res["failed"].append("bridge_running")
            self._emit_progress("已中止", 100.0, "桥接仍在运行")
            return res
        if opts["python312"]:
            self._emit_progress("卸载 Python 3.12", done_steps / float(total_steps) * 100.0, "uv python uninstall 3.12")
            if self._run_python_uninstall():
                res["python_removed"] = True
                say("Python 3.12 卸载命令执行成功。", "OK")
            else:
                res["failed"].append("python312")
                say("Python 3.12 卸载失败；为保留重试能力，本次不会删除 uv 可执行文件。", "ERR")
            done_steps += 1
            self._emit_progress("卸载 Python 3.12", done_steps / float(total_steps) * 100.0, "完成")
        for path_str in plan["delete_paths"]:
            path = Path(path_str)
            done_steps += 1
            self._emit_progress("删除文件", (done_steps - 1) / float(total_steps) * 100.0, f"{path.name or path}")
            if opts["python312"] and not res["python_removed"] and opts["uv"]:
                if path.name in ("uv", "uvx") and path.parent == self.home / ".local" / "bin":
                    say(f"跳过删除 {path}：Python 卸载失败，需要保留 uv。", "WARN")
                    continue
            existed = self._existing(path)
            if not existed:
                say(f"已不存在，跳过：{path}", "INFO")
                continue
            if self._delete_path(path):
                res["removed"].append(str(path))
                if os.path.abspath(str(path)) == os.path.abspath(plan["project_path"]):
                    res["project_removed"] = True
            else:
                res["failed"].append(str(path))
        res["ok"] = not res["failed"]
        failed_count = len(res["failed"])
        if opts["python312"] and not res["python_removed"]:
            failed_count = max(failed_count, 1)
        say(f"===== 卸载结束：成功删除 {len(res['removed'])} 项，失败 {failed_count} 项 =====",
            "INFO" if res["ok"] else "WARN")
        self._emit_progress("卸载结束", 100.0, f"删除 {len(res['removed'])} 项")
        return res

    def _finish_dependency_record(self, dep_id: str, action: str, ok: bool, used: str = "",
                                  project_removed: bool = False) -> None:
        dep = self.dep.get(dep_id)
        self.dep._record_action(dep, action, ok, used)
        if not project_removed:
            self.dep._refresh_one(dep)
            self.dep._save_state()

    def remove_dep(self, dep_id: str) -> Dict[str, Any]:
        """单项移除。GUI 在调用前已完成二次确认 / DELETE 输入。"""
        res: Dict[str, Any] = {"ok": False, "project_removed": False, "message": ""}
        if not self._host_ok(f"移除 {dep_id}"):
            res["message"] = "仅支持原生 arm64 macOS。"
            return res
        dep = self.dep.get(dep_id)
        if dep_id == "git":
            res["message"] = "本程序不会自动卸载 git / Xcode Command Line Tools。"
            self.logger.log(res["message"], "WARN")
            return res
        if self.bridge.is_running():
            res["message"] = "HTTP 桥接正在运行。请先在“HTTP 桥接”页停止桥接，再删除依赖项。"
            self.logger.log(res["message"], "ERR")
            return res
        self.logger.log(f"开始单项移除：{dep.name}", "INFO")
        project = config_path(self.config, "project_dir")
        cfg = self.config
        ok = True
        used = "本地文件删除"
        try:
            if dep_id == "uv":
                for p in (self.home / ".local" / "bin" / "uv", self.home / ".local" / "bin" / "uvx"):
                    if self._existing(p) and not self._delete_path(p):
                        ok = False
            elif dep_id == "python312":
                ok = self._run_python_uninstall()
                used = "uv python uninstall"
            elif dep_id == "ffmpeg":
                env = add_tool_paths(MirrorConfig.from_config(cfg).env(official=True), self.home, project)
                brew = shutil.which("brew", path=env.get("PATH", ""))
                if not brew:
                    ok = False
                    res["message"] = self.dep.guide_for("ffmpeg") or "未找到 Homebrew。"
                    self.logger.log(res["message"], "WARN")
                else:
                    result = self.runner.run_command([str(brew), "uninstall", "ffmpeg"], env=env, cwd=self.home,
                                                     title="卸载可选组件 ffmpeg（Homebrew）", log_env={"HOMEBREW_FORMULA": "ffmpeg"})
                    ok = result.ok
                    used = "Homebrew"
            elif dep_id == "repo":
                target = project
                if self._existing(target):
                    ok = self._delete_path(target)
                    if ok:
                        res["project_removed"] = True
            else:
                targets = {
                    "venv": project / ".venv",
                    "ar8bit": config_path(cfg, "model_dir") / "ar-8bit.safetensors",
                    "nar_bf16": config_path(cfg, "model_dir") / "nar-bf16.safetensors",
                    "vae": config_path(cfg, "vae_dir"),
                    "bridge_script": project / "mlx_yue_http_server.py",
                }
                target = targets.get(dep_id)
                if target is None:
                    res["message"] = f"未知依赖 id：{dep_id}"
                    ok = False
                else:
                    ok = self._delete_path(target)
        except Exception:
            self.logger.log(f"移除 {dep.name} 异常：\n{traceback.format_exc().rstrip()}", "ERR")
            ok = False
        if dep_id == "repo" and res["project_removed"]:
            self.logger.log(f"项目目录已删除：{project}", "OK")
            res["ok"] = True
            res["message"] = "项目目录已删除。"
            return res
        self._finish_dependency_record(dep_id, "remove", ok, used if ok else "")
        res["ok"] = ok
        if not res["message"]:
            res["message"] = f"{dep.name} {'已移除' if ok else '移除未完成，请查看日志。'}"
        self.logger.log(res["message"], "OK" if ok else "ERR")
        return res

# ---------------------------------------------------------------------------
# Tkinter 界面（全部控件只在主线程创建/更新；后台结果经 queue 回到主线程）
# ---------------------------------------------------------------------------

import queue


class GuiApp:
    STYLE_DEFAULT = "Mandarin, warm female vocal, city pop, 96 BPM, electric piano, groovy bass"
    LYRICS_DEFAULT = "[Verse]\n夜色落在窗台\n城市慢慢醒来\n\n[Chorus]\n跟着风跑起来\n把烦恼都留在门外"

    def __init__(self, root: Any):
        self.root = root
        self.store = ConfigStore()
        self.store.ensure_config_dir()
        self.config: Dict[str, Any] = self.store.load_config()
        self._queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self.logger = AppLogger(self.store.gui_log_path, sink=self._enqueue_log,
                                secrets_=[str(self.config.get("bridge_token", "") or "")])
        self.runner = AsyncRunner(self.logger, self._post, max_workers=6)
        self.dep = DepManager(self.store, self.runner, self.logger, lambda: self.config)
        self.bridge = BridgeManager(self.store, self.runner, self.logger, lambda: self.config)
        self.dep.bridge_running = self.bridge.is_running
        self.bridge.sync_bridge_script = self.dep.refresh_bridge_script_if_outdated
        self.bridge.sync_runner = self.dep._sync_runner_to_project
        self.dep.progress_callback = self._post_manager_progress
        self.uninstall = UninstallManager(self.store, self.runner, self.logger, lambda: self.config, self.bridge, self.dep)
        self.uninstall.progress_callback = self._post_manager_progress
        self.output = OutputManager(self.runner, self.logger, lambda: self.config)
        self.client = BridgeClient(self.logger, lambda: self.config)

        self._closed = False
        self.palette = STUDIO_PALETTE
        self.ui_font_family = ""
        self.ui_font_mono = ""
        self._pages: Dict[str, Any] = {}
        self._nav_items: Dict[str, Any] = {}
        self._current_page = "overview"
        self._ops_busy = False
        self._ops_name = ""
        self._refresh_pending = False
        self._poll_inflight = False
        self._submit_inflight = False
        self._pending_generate_submit: Optional[Tuple[str, str, int, Dict[str, Any]]] = None
        self._download_inflight = False
        self._generation_active = False
        self._recent_jobs: Dict[str, Dict[str, Any]] = {}
        self._selected_job_id: Optional[str] = None
        self._job_progress_running = False
        self._output_entries: List[Dict[str, Any]] = []
        self._output_refresh_pending = False
        self._probe_busy: set = set()
        self._log_buffer: deque = deque(maxlen=8000)
        self._bridge_was_running = False
        self._bridge_log_sig: Optional[Tuple[int, int]] = None
        self._tick_count = 0
        self._last_poll_error: Optional[str] = None
        self._uninstall_timer_id: Optional[str] = None
        self._uninstall_seq = 0
        self._current_uninstall_plan: Optional[Dict[str, Any]] = None
        self._progress_active = False
        self._progress_kind = ""
        self._install_running = False
        self._install_stopping = False

        self._build_ui()
        self._apply_config_to_widgets()
        self._update_header()
        self._update_overview()
        self._update_bridge_view(self.bridge.status())
        self._refresh_dep_tree()
        self._refresh_jobs_tree()
        self._refresh_output_tree()
        self._refresh_busy_controls()
        self.logger.log(f"{APP_NAME} {APP_VERSION} 启动。配置目录：{self.store.config_dir}", "INFO")
        self.root.after(80, self._drain_queue)
        self.root.after(250, self._start_initial_tasks)
        self.root.after(1000, self._tick)

    # ---- 界面构建 ---------------------------------------------------------

    def _resolve_ui_fonts(self) -> None:
        import tkinter.font as tkfont

        families = set(tkfont.families(self.root))
        system = sys.platform if sys.platform in STUDIO_FONT_UI_CANDIDATES else "Linux"
        ui_candidates = STUDIO_FONT_UI_CANDIDATES.get(system, STUDIO_FONT_UI_CANDIDATES["Linux"])
        mono_candidates = STUDIO_FONT_MONO_CANDIDATES.get(system, STUDIO_FONT_MONO_CANDIDATES["Linux"])
        self.ui_font_family = next((name for name in ui_candidates if name in families), ui_candidates[0])
        self.ui_font_mono = next((name for name in mono_candidates if name in families), mono_candidates[0])

    def _ui_font(self, size: int = 13, bold: bool = False, mono: bool = False) -> Any:
        import tkinter.font as tkfont

        family = self.ui_font_mono if mono else self.ui_font_family
        weight = "bold" if bold else "normal"
        return tkfont.Font(family=family, size=size, weight=weight)

    def _init_ui_theme(self) -> None:
        self._resolve_ui_fonts()
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except Exception:
            pass
        palette = self.palette
        font_body = self._ui_font(13)
        font_small = self._ui_font(11)
        font_section = self._ui_font(15, bold=True)
        font_title = self._ui_font(22, bold=True)
        style.configure("TFrame", background=palette["bg"], relief="flat")
        style.configure("Card.TFrame", background=palette["surface"], relief="flat")
        style.configure("Sidebar.TFrame", background=palette["sidebar"], relief="flat")
        style.configure("TLabel", background=palette["bg"], foreground=palette["text"], font=font_body)
        style.configure("Card.TLabel", background=palette["surface"], foreground=palette["text"], font=font_body)
        style.configure("Section.TLabel", background=palette["bg"], foreground=palette["text"], font=font_section)
        style.configure("Card.Section.TLabel", background=palette["surface"], foreground=palette["text"], font=font_section)
        style.configure("Muted.TLabel", background=palette["bg"], foreground=palette["muted"], font=font_small)
        style.configure("Card.Muted.TLabel", background=palette["surface"], foreground=palette["muted"], font=font_small)
        style.configure("Title.TLabel", background=palette["bg"], foreground=palette["text"], font=font_title)
        style.configure("Accent.TLabel", background=palette["accent_soft"], foreground=palette["warning"], font=font_section)
        style.configure("TButton", font=font_body, padding=(12, 8))
        style.configure("Primary.TButton", background=palette["accent"], foreground=palette["on_accent"], bordercolor=palette["accent"], relief="flat", padding=(18, 10))
        style.map(
            "Primary.TButton",
            background=[("active", palette["accent_hover"]), ("pressed", palette["accent_active"])],
            foreground=[("active", palette["on_accent"]), ("pressed", palette["on_accent"])],
        )
        style.configure("Secondary.TButton", background=palette["surface"], foreground=palette["text"], bordercolor=palette["border"], relief="flat", padding=(14, 8))
        style.map("Secondary.TButton", background=[("active", palette["surface_alt"]), ("pressed", palette["surface_alt"])], bordercolor=[("active", palette["accent"]), ("pressed", palette["accent"])])
        style.configure("Ghost.TButton", background=palette["bg"], foreground=palette["text_secondary"], bordercolor=palette["border"], relief="flat", padding=(14, 8))
        style.map("Ghost.TButton", background=[("active", palette["accent_soft"]), ("pressed", palette["accent_soft"])], foreground=[("active", palette["warning"]), ("pressed", palette["warning"])], bordercolor=[("active", palette["accent"]), ("pressed", palette["accent"])])
        style.configure("Danger.TButton", background=palette["danger"], foreground=palette["on_danger"], bordercolor=palette["danger"], relief="flat", padding=(16, 9))
        style.map("Danger.TButton", background=[("active", palette["danger_hover"]), ("pressed", palette["danger_hover"])], bordercolor=[("active", palette["danger_hover"]), ("pressed", palette["danger_hover"])])
        style.configure("DangerText.TButton", background=palette["surface"], foreground=palette["danger"], bordercolor=palette["border"], relief="flat", padding=(12, 7))
        style.map("DangerText.TButton", background=[("active", palette["danger_soft"]), ("pressed", palette["danger_soft"])], bordercolor=[("active", palette["danger"]), ("pressed", palette["danger"])])
        style.configure("TEntry", background=palette["surface"], foreground=palette["text"], fieldbackground=palette["surface"], bordercolor=palette["border"], relief="flat", padding=(8, 7), font=font_body)
        style.map("TEntry", fieldbackground=[("focus", palette["surface"])], bordercolor=[("focus", palette["accent"]), ("!focus", palette["border"])])
        style.configure("Card.TCheckbutton", background=palette["surface"], foreground=palette["text"], indicatorcolor=palette["accent"], padding=(8, 6), font=font_body)
        style.configure("TCheckbutton", background=palette["bg"], foreground=palette["text"], indicatorcolor=palette["accent"], padding=(8, 6), font=font_body)
        style.configure("ResultOk.TLabel", background=palette["surface"], foreground=palette["success"], font=font_small)
        style.configure("ResultErr.TLabel", background=palette["surface"], foreground=palette["danger"], font=font_small)
        style.configure("ResultPending.TLabel", background=palette["surface"], foreground=palette["muted"], font=font_small)
        style.configure("Treeview", background=palette["surface"], fieldbackground=palette["surface"], foreground=palette["text"], rowheight=34, font=font_body, bordercolor=palette["border"], relief="flat")
        style.configure("Treeview.Heading", background=palette["surface_alt"], foreground=palette["text_secondary"], relief="flat", font=font_small, padding=(8, 6))
        style.configure("Treeview.Heading", bordercolor=palette["border"])
        style.map(
            "Treeview",
            background=[("selected", palette["accent_soft"]), ("!selected", palette["surface"])],
            foreground=[("selected", palette["text"]), ("!selected", palette["text"])],
        )
        style.map("TScrollbar", background=palette["surface"], troughcolor=palette["surface_alt"], bordercolor=palette["border"], relief="flat")
        style.configure("Terminal.Vertical.TScrollbar", background=palette["terminal_bg"], troughcolor=palette["terminal_bg"], bordercolor=palette["terminal_border"], arrowcolor=palette["terminal_text"], relief="flat")
        style.configure("Terminal.Horizontal.TScrollbar", background=palette["terminal_bg"], troughcolor=palette["terminal_bg"], bordercolor=palette["terminal_border"], arrowcolor=palette["terminal_text"], relief="flat")
        style.map("Terminal.Vertical.TScrollbar", background=[("active", palette["terminal_border"]), ("pressed", palette["terminal_border"])])
        style.map("Terminal.Horizontal.TScrollbar", background=[("active", palette["terminal_border"]), ("pressed", palette["terminal_border"])])
        style.configure("Accent.Horizontal.TProgressbar", background=palette["accent"], troughcolor=palette["surface_alt"], bordercolor=palette["border"], length=120)
        style.configure("Success.Horizontal.TProgressbar", background=palette["success"], troughcolor=palette["surface_alt"], bordercolor=palette["border"], length=120)

    def _make_card(self, parent: Any, padx: int = 14, pady: int = 14, side: str = "top",
                   expand: bool = True, fill: str = "both", manage: bool = True) -> Any:
        palette = self.palette
        card = tk.Frame(parent, background=palette["surface"], highlightbackground=palette["border"],
                        highlightthickness=1, padx=padx, pady=pady, bd=0)
        if manage:
            card.pack(side=side, fill=fill, expand=expand, padx=6, pady=6)
        return card

    def _card_section(self, card: Any, text: str) -> Any:
        label = ttk.Label(card, text=text, style="Card.Section.TLabel")
        label.pack(anchor="w", pady=(0, 8))
        return label

    def _make_button(self, parent: Any, text: str, style: str, command: Callable[[], None],
                     **kwargs: Any) -> Any:
        button = ttk.Button(parent, text=text, style=style, command=command, **kwargs)
        return button

    def _make_pill(self, parent: Any, var: Any, tone: str = "neutral", width: int = 18,
                   padx: int = 12, pady: int = 6) -> Any:
        palette = self.palette
        palette_tones = {
            "success": (palette["success"], palette["success_soft"]),
            "warning": (palette["warning"], palette["warning_soft"]),
            "danger": (palette["danger"], palette["danger_soft"]),
            "info": (palette["info"], palette["info_soft"]),
            "accent": (palette["warning"], palette["accent_soft"]),
            "neutral": (palette["text_secondary"], palette["surface_alt"]),
        }
        fg, bg = palette_tones.get(tone, palette_tones["neutral"])
        pill = tk.Label(parent, textvariable=var, background=bg, foreground=fg, relief="solid",
                        borderwidth=1, highlightbackground=palette["border"], highlightthickness=1,
                        padx=padx, pady=pady, font=self._ui_font(11, bold=True))
        pill._tone = tone
        return pill

    def _set_pill_tone(self, pill: Any, tone: str) -> None:
        palette = self.palette
        palette_tones = {
            "success": (palette["success"], palette["success_soft"]),
            "warning": (palette["warning"], palette["warning_soft"]),
            "danger": (palette["danger"], palette["danger_soft"]),
            "info": (palette["info"], palette["info_soft"]),
            "accent": (palette["warning"], palette["accent_soft"]),
            "neutral": (palette["text_secondary"], palette["surface_alt"]),
        }
        fg, bg = palette_tones.get(tone, palette_tones["neutral"])
        pill.configure(background=bg, foreground=fg)
        pill._tone = tone

    def _style_text(self, widget: Any, terminal: bool = False, mono: bool = True) -> None:
        palette = self.palette
        if terminal:
            widget.configure(
                background=palette["terminal_bg"], foreground=palette["terminal_text"],
                relief="flat", borderwidth=0, highlightbackground=palette["terminal_border"],
                highlightthickness=1, insertbackground=palette["accent"],
                selectbackground=palette["accent"], selectforeground=palette["on_accent"],
                font=self._ui_font(11, mono=True),
            )
            widget.configure(insertwidth=2)
        else:
            widget.configure(
                background=palette["surface_alt"], foreground=palette["text"],
                relief="flat", borderwidth=0, highlightbackground=palette["accent"],
                highlightthickness=1, insertbackground=palette["text"],
                selectbackground=palette["accent"], selectforeground=palette["on_accent"],
                font=self._ui_font(12, mono=mono),
            )
            widget.configure(insertwidth=2)

    def _make_scrollable_tree(self, parent: Any, cols: Sequence[str], headings: Sequence[str],
                              widths: Sequence[int], stretch: Sequence[bool]) -> Tuple[Any, Any, Any, Any]:
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.pack(fill="both", expand=True)
        tree = ttk.Treeview(frame, columns=cols, show="headings", selectmode="browse", height=8)
        for index, col in enumerate(cols):
            tree.heading(col, text=headings[index])
            tree.column(col, width=widths[index], anchor="w", stretch=stretch[index])
        vscroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview)
        hscroll = ttk.Scrollbar(frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vscroll.set, xscrollcommand=hscroll.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vscroll.grid(row=0, column=1, sticky="ns")
        hscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        return frame, tree, vscroll, hscroll

    def _draw_logo(self, canvas: Any, width: int = 38, height: int = 38) -> None:
        palette = self.palette
        canvas.configure(highlightthickness=0, background=palette["sidebar"])
        x0, y0, x1, y1 = 4, 5, width - 5, height - 6
        radius = 8
        points = [x0 + radius, y0, x1 - radius, y0, x1, y0 + radius, x1, y1 - radius, x1 - radius, y1, x0 + radius, y1, x0, y1 - radius, x0, y0 + radius]
        canvas.create_polygon(points, smooth=True, fill=palette["sidebar_active"], outline=palette["sidebar_hover"], width=1)
        bars = [(10, 13), (16, 22), (22, 28), (28, 34)]
        for index, (x, half) in enumerate(bars):
            color = palette["accent"] if index in (1, 3) else palette["terminal_muted"]
            canvas.create_line(x, half, x, height - half, fill=color, width=3, capstyle="round", joinstyle="round")

    def _make_nav_item(self, parent: Any, key: str, title: str, command: Callable[[], None]) -> Any:
        palette = self.palette
        item = tk.Frame(parent, background=palette["sidebar"], highlightthickness=0, padx=8, pady=8, takefocus=1)
        item.pack(fill="x", padx=8, pady=3)
        canvas = tk.Canvas(item, width=20, height=20, highlightthickness=0, background=palette["sidebar"])
        canvas.pack(side="left")
        label = tk.Label(item, text=title, background=palette["sidebar"], foreground=palette["sidebar_text"],
                         font=self._ui_font(12), anchor="w")
        label.pack(side="left", fill="x", expand=True, padx=(10, 4))
        indicator = tk.Frame(item, width=3, bg=palette["accent"], highlightthickness=0)
        indicator.pack(side="left", anchor="n", padx=(0, 2))
        self._draw_nav_icon(canvas, key)
        for widget in (item, canvas, label):
            for event in ("<Button-1>", "<Return>", "<space>"):
                widget.bind(event, lambda _event, cb=command: cb())
            widget.bind("<Enter>", lambda _e, k=key: self._set_nav_hover(k, True))
            widget.bind("<Leave>", lambda _e, k=key: self._set_nav_hover(k, False))
        self._nav_items[key] = (item, label, indicator, canvas)
        return item

    def _draw_nav_icon(self, canvas: Any, key: str) -> None:
        palette = self.palette
        canvas.delete("all")
        ink = palette["accent"]
        outline = palette["sidebar_text"]
        icons = {
            "overview": ("line", [(4, 16, 4, 5), (10, 18, 10, 6), (16, 16, 16, 5)]),
            "mirrors": ("circle", [(10, 10, 12), (5, 4, 10, 16)]),
            "deps": ("grid", [(4, 4, 16, 16), (4, 4, 16, 16), (4, 4, 16, 16)]),
            "bridge": ("plug", [(10, 3, 10, 9), (5, 9, 15, 9), (10, 9, 10, 16)]),
            "generate": ("wave", [(3, 12, 7, 4, 11, 12, 15, 5, 17, 12)]),
            "outputs": ("folder", [(3, 4, 17, 4, 17, 16, 3, 16)]),
            "logs": ("list", [(5, 5, 15, 5), (5, 10, 15, 10), (5, 15, 12, 15)]),
            "uninstall": ("trash", [(7, 4, 13, 4), (5, 4, 15, 16), (8, 8, 12, 8), (8, 11, 12, 11)]),
        }
        spec = icons.get(key, ("circle", [(10, 10, 12)]))
        kind, ops = spec
        if kind == "circle":
            canvas.create_oval(ops[0][0] - ops[0][2], ops[0][1] - ops[0][2], ops[0][0] + ops[0][2], ops[0][1] + ops[0][2],
                               outline=ink, width=2)
        elif kind == "line":
            for op in ops:
                canvas.create_line(op[0], op[1], op[2], op[3], fill=ink, width=2)
        elif kind == "grid":
            canvas.create_rectangle(3, 4, 17, 16, outline=ink, width=2)
            canvas.create_line(3, 10, 17, 10, fill=outline, width=1)
            canvas.create_line(10, 4, 10, 16, fill=outline, width=1)
        elif kind == "plug":
            for op in ops:
                if len(op) == 4:
                    canvas.create_line(op[0], op[1], op[2], op[3], fill=ink, width=2)
                else:
                    canvas.create_line(op[0], op[1], op[2], op[3], fill=ink, width=2)
        elif kind == "wave":
            canvas.create_line(*ops, fill=ink, width=2, smooth=1)
        elif kind == "folder":
            canvas.create_polygon(3, 5, 10, 5, 12, 8, 17, 8, 17, 16, 3, 16, fill=palette["sidebar_hover"],
                                  outline=ink, width=2, smooth=1)
        elif kind == "list":
            for op in ops:
                canvas.create_line(op[0], op[1], op[2], op[3], fill=ink, width=2)
        elif kind == "trash":
            for op in ops:
                if len(op) == 2:
                    canvas.create_line(op[0], op[1], op[0], op[1] + 2, fill=ink, width=2)
                else:
                    canvas.create_line(op[0], op[1], op[2], op[3], fill=ink, width=2)

    def _set_nav_hover(self, key: str, entering: bool) -> None:
        if key == self._current_page or key not in self._nav_items:
            return
        palette = self.palette
        item, label, _indicator, canvas = self._nav_items[key]
        background = palette["sidebar_hover"] if entering else palette["sidebar"]
        item.configure(background=background)
        label.configure(background=background)
        canvas.configure(background=background)

    def _set_nav_active(self, key: str) -> None:
        palette = self.palette
        for nav_key, (item, label, indicator, canvas) in self._nav_items.items():
            active = nav_key == key
            item.configure(background=palette["sidebar_active"] if active else palette["sidebar_hover"])
            indicator.configure(background=palette["accent"] if active else palette["sidebar"])
            canvas.configure(background=palette["sidebar_active"] if active else palette["sidebar"])
            label.configure(background=palette["sidebar_active"] if active else palette["sidebar"],
                            foreground=palette["sidebar_text_active"] if active else palette["sidebar_text"],
                            font=self._ui_font(12, bold=active))

    def _show_page(self, key: str) -> None:
        if key not in self._pages or self._closed:
            return
        for page_key, page in self._pages.items():
            if page_key == key:
                page.grid(row=1, column=0, columnspan=1, sticky="nsew", padx=(14, 10))
            else:
                page.grid_remove()
        self._current_page = key
        self._set_nav_active(key)
        title, subtitle = NAV_PAGE_TITLES.get(key, (key, ""))
        self.page_title_var.set(title)
        self.page_subtitle_var.set(subtitle)

    def _build_ui(self) -> None:
        self.root.title(f"{APP_NAME} {APP_VERSION}")
        try:
            icon_path = bundled_icon_path()
            if icon_path.is_file():
                self._app_icon = tk.PhotoImage(file=str(icon_path))
                self.root.iconphoto(True, self._app_icon)
        except Exception:
            pass
        self.root.geometry("1320x880")
        self.root.minsize(1120, 760)
        palette = self.palette
        self.tab_overview = self.tab_mirrors = self.tab_deps = self.tab_bridge = None
        self.tab_generate = self.tab_outputs = self.tab_logs = self.tab_uninstall = None
        self.root.configure(background=palette["bg"])
        self._init_ui_theme()
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(1, weight=1)

        self.sidebar = tk.Frame(self.root, background=palette["sidebar"], width=224, highlightthickness=0)
        self.sidebar.grid(row=0, column=0, sticky="ns")
        self.sidebar.grid_propagate(False)

        brand = tk.Frame(self.sidebar, background=palette["sidebar"])
        brand.pack(fill="x", padx=20, pady=(24, 24))
        logo_canvas = tk.Canvas(brand, width=38, height=38, background=palette["sidebar"], highlightthickness=0)
        logo_canvas.pack(side="left")
        self._draw_logo(logo_canvas)
        brand_text = tk.Frame(brand, background=palette["sidebar"])
        brand_text.pack(side="left", padx=(10, 0))
        tk.Label(brand_text, text="YuE2", background=palette["sidebar"], foreground=palette["sidebar_text_active"],
                 font=self._ui_font(18, bold=True)).pack(anchor="w")
        tk.Label(brand_text, text="MAC MANAGER", background=palette["sidebar"], foreground=palette["sidebar_text"],
                 font=self._ui_font(9, bold=True)).pack(anchor="w")

        self.nav_container = tk.Frame(self.sidebar, background=palette["sidebar"])
        self.nav_container.pack(fill="x")
        nav_order = [
            ("overview", "总览"), ("mirrors", "网络与镜像"), ("deps", "依赖管理"), ("bridge", "HTTP 桥接"),
            ("generate", "生成测试"), ("outputs", "输出目录"), ("logs", "日志"), ("uninstall", "卸载"),
        ]
        for key, title in nav_order:
            self._make_nav_item(self.nav_container, key, title, lambda k=key: self._show_page(k))

        spacer = tk.Frame(self.sidebar, background=palette["sidebar"])
        spacer.pack(fill="both", expand=True)
        footer = tk.Frame(self.sidebar, background=palette["sidebar"])
        footer.pack(fill="x", padx=20, pady=(0, 18))
        tk.Frame(footer, background=palette["sidebar_hover"], height=1).pack(fill="x", pady=(0, 10))
        bridge_row = tk.Frame(footer, background=palette["sidebar"])
        bridge_row.pack(fill="x")
        self.sidebar_bridge_dot = tk.Label(bridge_row, text="●", background=palette["sidebar"], foreground=palette["terminal_muted"],
                                           font=self._ui_font(11))
        self.sidebar_bridge_dot.pack(side="left")
        self.sidebar_bridge_var = tk.StringVar(value="桥接已停止")
        tk.Label(bridge_row, textvariable=self.sidebar_bridge_var, background=palette["sidebar"],
                 foreground=palette["sidebar_text"], font=self._ui_font(10)).pack(side="left", padx=(6, 0))
        tk.Label(footer, text=f"{APP_NAME} v{APP_VERSION}", background=palette["sidebar"], foreground=palette["muted"],
                 font=self._ui_font(9)).pack(anchor="w", pady=(6, 0))

        main = tk.Frame(self.root, background=palette["bg"])
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(1, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.main_area = main

        header = tk.Frame(main, background=palette["bg"])
        header.grid(row=0, column=0, sticky="ew", padx=24, pady=(18, 10))
        header_left = tk.Frame(header, background=palette["bg"])
        header_left.pack(side="left", fill="x", expand=True)
        self.page_title_var = tk.StringVar(value=NAV_PAGE_TITLES["overview"][0])
        self.page_subtitle_var = tk.StringVar(value=NAV_PAGE_TITLES["overview"][1])
        tk.Label(header_left, textvariable=self.page_title_var, background=palette["bg"], foreground=palette["text"],
                 font=self._ui_font(24, bold=True)).pack(anchor="w")
        tk.Label(header_left, textvariable=self.page_subtitle_var, background=palette["bg"], foreground=palette["muted"],
                 font=self._ui_font(11)).pack(anchor="w", pady=(3, 0))
        header_right = tk.Frame(header, background=palette["bg"])
        header_right.pack(side="right", anchor="ne")
        self.env_summary_var = tk.StringVar(value="环境：检查中")
        self.bridge_summary_var = tk.StringVar(value="桥接：已停止")
        self.env_pill = self._make_pill(header_right, self.env_summary_var, "neutral")
        self.env_pill.pack(side="left", padx=(0, 8))
        self.bridge_pill = self._make_pill(header_right, self.bridge_summary_var, "neutral")
        self.bridge_pill.pack(side="left")
        self.header_progress_var = tk.StringVar(value="")
        self.header_progress_label = tk.Label(header_right, textvariable=self.header_progress_var, background=palette["bg"],
                                              foreground=palette["text_secondary"], font=self._ui_font(10), anchor="e")
        self.header_progress_bar = ttk.Progressbar(header_right, mode="determinate", maximum=100,
                                                   style="Accent.Horizontal.TProgressbar", length=220)
        self.header_progress_label.pack_forget()
        self.header_progress_bar.pack_forget()

        self.content_host = ttk.Frame(main, style="TFrame")
        self.content_host.grid(row=1, column=0, sticky="nsew", padx=(10, 12))
        self.content_host.grid_rowconfigure(1, weight=1)
        self.content_host.grid_columnconfigure(0, weight=1)

        self._page_canvases: Dict[str, Tuple[Any, Any, Any]] = {}
        for key, tab_name, builder in (
            ("overview", "tab_overview", self._build_overview_tab),
            ("mirrors", "tab_mirrors", self._build_mirror_tab),
            ("deps", "tab_deps", self._build_deps_tab),
            ("bridge", "tab_bridge", self._build_bridge_tab),
            ("generate", "tab_generate", self._build_generate_tab),
            ("outputs", "tab_outputs", self._build_outputs_tab),
            ("logs", "tab_logs", self._build_logs_tab),
            ("uninstall", "tab_uninstall", self._build_uninstall_tab),
        ):
            outer = ttk.Frame(self.content_host, style="TFrame")
            if key == "logs":
                # 日志页需要占满可用高度，避免嵌套滚动导致残影与最后半行被裁切。
                outer.grid(row=1, column=0, sticky="nsew", padx=(14, 10))
                outer.rowconfigure(0, weight=1)
                outer.columnconfigure(0, weight=1)
                inner = ttk.Frame(outer, style="TFrame")
                inner.grid(row=0, column=0, sticky="nsew")
                inner.rowconfigure(0, weight=1)
                inner.columnconfigure(0, weight=1)
                setattr(self, tab_name, inner)
                self._pages[key] = outer
                self._page_canvases[key] = (outer, None, inner)
                builder()
                continue
            canvas = tk.Canvas(outer, background=palette["bg"], highlightthickness=0, bd=0)
            scrollbar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scrollbar.set)
            scrollbar.pack(side="right", fill="y")
            canvas.pack(side="left", fill="both", expand=True)
            inner = ttk.Frame(canvas, style="TFrame")
            window_id = canvas.create_window((0, 0), window=inner, anchor="nw")

            def sync_scroll(_event: Any, c: Any = canvas) -> None:
                try:
                    c.configure(scrollregion=c.bbox("all"))
                except Exception:
                    pass

            def sync_width(event: Any, c: Any = canvas, wid: Any = window_id) -> None:
                try:
                    c.itemconfigure(wid, width=event.width)
                except Exception:
                    pass

            inner.bind("<Configure>", sync_scroll)
            canvas.bind("<Configure>", sync_width)
            setattr(self, tab_name, inner)
            self._pages[key] = outer
            self._page_canvases[key] = (outer, canvas, inner)
            builder()
        self.root.bind_all("<MouseWheel>", self._on_page_mousewheel, add="+")
        self.root.bind_all("<Button-4>", self._on_page_mousewheel, add="+")
        self.root.bind_all("<Button-5>", self._on_page_mousewheel, add="+")
        self._build_recent_dock(main)
        self._show_page("overview")
        modifier = "Command" if sys.platform == "darwin" else "Control"
        for index, page_key in enumerate(self._pages.keys(), start=1):
            try:
                self.root.bind_all(f"<{modifier}-Key-{index}>", lambda _event=None, k=page_key: self._show_page(k))
            except Exception:
                pass

    def _on_page_mousewheel(self, event: Any) -> None:
        try:
            widget = event.widget
            if widget.winfo_toplevel() != self.root:
                return
            if widget.winfo_class() in ("Text", "Treeview", "TCombobox", "Listbox", "TEntry"):
                return
            if self._current_page == "logs" and widget is getattr(self, "log_text", None):
                return
            canvas = self._page_canvases[self._current_page][1]
            if canvas is None:
                return
            num = getattr(event, "num", 0)
            delta = int(getattr(event, "delta", 0) or 0)
            if num == 4 or delta > 0:
                direction = -1
            elif num == 5 or delta < 0:
                direction = 1
            else:
                return
            canvas.yview_scroll(direction * 3, "units")
        except Exception:
            pass

    def _build_recent_dock(self, parent: Any) -> None:
        palette = self.palette
        dock = tk.Frame(parent, background=palette["surface"], highlightbackground=palette["border"], highlightthickness=1)
        dock.grid(row=2, column=0, sticky="ew", padx=24, pady=(6, 14))
        self.recent_dock = dock
        head = tk.Frame(dock, background=palette["surface"])
        head.pack(fill="x", padx=14, pady=(9, 5))
        ttk.Label(head, text="最近任务", style="Card.Section.TLabel").pack(side="left")
        ttk.Label(head, text="最近提交与桥接任务 · 双击定位到生成测试", style="Card.Muted.TLabel").pack(side="left", padx=(12, 0))
        self.recent_toggle_var = tk.StringVar(value="展开 ▴")
        ttk.Button(head, textvariable=self.recent_toggle_var, style="Ghost.TButton", command=self._toggle_recent_dock).pack(side="right")
        self.recent_body = tk.Frame(dock, background=palette["surface"])
        cols = ("job_id", "status", "created", "updated", "audio")
        headings = ("job_id", "状态", "创建时间", "更新时间", "输出")
        widths = (270, 90, 165, 165, 220)
        _, self.recent_tree, _, _ = self._make_scrollable_tree(self.recent_body, cols, headings, widths, (True, False, False, False, True))
        self.recent_tree.configure(height=3)
        self.recent_tree.bind("<<TreeviewSelect>>", self._on_recent_selected)
        self.recent_tree.bind("<Double-1>", self._on_recent_activated)
        self._recent_dock_open = False

    def _expand_recent_dock(self) -> None:
        if self._recent_dock_open:
            return
        self.recent_body.pack(fill="x", padx=10, pady=(0, 8))
        self._recent_dock_open = True
        self.recent_toggle_var.set("收起 ▾")

    def _toggle_recent_dock(self) -> None:
        if self._recent_dock_open:
            self.recent_body.pack_forget()
            self._recent_dock_open = False
            self.recent_toggle_var.set("展开 ▴")
        else:
            self._expand_recent_dock()

    def _build_overview_tab(self) -> None:
        page = self.tab_overview
        palette = self.palette
        self.overview_var = tk.StringVar(value="")  # 兼容旧变量，界面使用下方 KPI 卡片
        cards = tk.Frame(page, background=palette["bg"])
        cards.pack(fill="x", padx=2, pady=(4, 0))
        self.overview_cards = cards
        for index in range(3):
            cards.grid_columnconfigure(index, weight=1, uniform="overview")

        env_card = self._make_card(cards, padx=16, pady=14, side="left", expand=True, fill="both", manage=False)
        env_card.grid(row=0, column=0, sticky="nsew", padx=(0, 5), pady=4)
        self._card_section(env_card, "运行环境")
        self.kpi_env_var = tk.StringVar(value="检测中…")
        self.kpi_python_var = tk.StringVar(value="")
        ttk.Label(env_card, textvariable=self.kpi_env_var, style="Card.TLabel", font=self._ui_font(15, bold=True), wraplength=270).pack(anchor="w")
        ttk.Label(env_card, textvariable=self.kpi_python_var, style="Card.Muted.TLabel", wraplength=270, justify="left").pack(anchor="w", pady=(6, 0))

        ready_card = self._make_card(cards, padx=16, pady=14, side="left", expand=True, fill="both", manage=False)
        ready_card.grid(row=0, column=1, sticky="nsew", padx=5, pady=4)
        self._card_section(ready_card, "依赖就绪度")
        self.ready_count_var = tk.StringVar(value="— / 9")
        ttk.Label(ready_card, textvariable=self.ready_count_var, style="Card.TLabel", font=self._ui_font(20, bold=True)).pack(anchor="w")
        self.ready_progress = ttk.Progressbar(ready_card, mode="determinate", maximum=100, style="Success.Horizontal.TProgressbar")
        self.ready_progress.pack(fill="x", pady=(8, 7))
        self.ready_breakdown_var = tk.StringVar(value="正在检查必需项与可选 ffmpeg…")
        ttk.Label(ready_card, textvariable=self.ready_breakdown_var, style="Card.Muted.TLabel", wraplength=270, justify="left").pack(anchor="w")

        paths_card = self._make_card(cards, padx=16, pady=14, side="left", expand=True, fill="both", manage=False)
        paths_card.grid(row=0, column=2, sticky="nsew", padx=(5, 0), pady=4)
        self._card_section(paths_card, "项目与输出")
        self.kpi_project_var = tk.StringVar(value="")
        self.kpi_model_var = tk.StringVar(value="")
        self.kpi_cli_var = tk.StringVar(value="")
        for var in (self.kpi_project_var, self.kpi_model_var, self.kpi_cli_var):
            ttk.Label(paths_card, textvariable=var, style="Card.TLabel", font=self._ui_font(11, mono=True), wraplength=280, justify="left").pack(anchor="w", pady=(0, 4))

        self.overview_warning_var = tk.StringVar(value="")
        self.overview_warning_label = tk.Label(page, textvariable=self.overview_warning_var, background=palette["warning_soft"],
                                               foreground=palette["warning"], font=self._ui_font(11, bold=True),
                                               padx=12, pady=8, anchor="w", justify="left", wraplength=820)
        self._overview_warning_visible = False

        hint = tk.Frame(page, background=palette["accent_soft"], highlightbackground=palette["border"], highlightthickness=1)
        hint.pack(fill="x", padx=6, pady=(14, 0))
        tk.Label(hint, text="为什么没有“启动/关闭 mlx-Yue2 模型”按钮？", background=palette["accent_soft"],
                 foreground=palette["warning"], font=self._ui_font(12, bold=True)).pack(anchor="w", padx=12, pady=(9, 2))
        tk.Label(hint, text="每次生成时 CLI 才启动并加载模型，任务结束自动退出、内存自动释放；无任务时模型不占内存。",
                 background=palette["accent_soft"], foreground=palette["text_secondary"], font=self._ui_font(11),
                 wraplength=820, justify="left").pack(anchor="w", padx=12, pady=(0, 9))
        actions = tk.Frame(page, background=palette["bg"])
        actions.pack(fill="x", anchor="w", padx=6, pady=(16, 0))
        self.btn_overview_install_all = self._make_button(actions, "安装全部", "Primary.TButton", self.on_install_all)
        self.btn_overview_install_all.pack(side="left", padx=(0, 8))
        self.btn_overview_check = self._make_button(actions, "检查环境", "Secondary.TButton", self.on_check_env)
        self.btn_overview_check.pack(side="left", padx=(0, 8))
        self._make_button(actions, "打开 CLI 输出目录", "Ghost.TButton", self.on_open_cli_output).pack(side="left")

    def _build_mirror_tab(self) -> None:
        page = self.tab_mirrors
        palette = self.palette
        self.var_use_mirrors = tk.BooleanVar(value=True)
        self.var_fallback = tk.BooleanVar(value=True)
        self.var_pypi = tk.StringVar()
        self.var_hf = tk.StringVar()
        self.var_gh = tk.StringVar()
        self.var_gh_mode = tk.StringVar(value="自动")
        self.var_gh_custom = tk.StringVar()
        self.var_brew = tk.StringVar()
        self.var_core = tk.StringVar()
        self.var_uvpy = tk.StringVar()
        self.probe_vars: Dict[str, tk.StringVar] = {}
        self.probe_labels: Dict[str, Any] = {}

        strategy = self._make_card(page, padx=16, pady=11, expand=False, fill="x")
        row = ttk.Frame(strategy, style="Card.TFrame")
        row.pack(fill="x")
        ttk.Checkbutton(row, text="优先使用国内镜像源", variable=self.var_use_mirrors, style="Card.TCheckbutton").pack(side="left", padx=(0, 22))
        ttk.Checkbutton(row, text="失败自动回退官方源", variable=self.var_fallback, style="Card.TCheckbutton").pack(side="left")
        ttk.Label(strategy, text="测试针对当前输入框地址；修改后请点“保存设置”。关闭国内源时全部使用官方源。",
                  style="Card.Muted.TLabel").pack(anchor="w", pady=(4, 0))

        endpoints = self._make_card(page, padx=16, pady=12, expand=False, fill="x")
        self._card_section(endpoints, "国内镜像端点")
        grid = ttk.Frame(endpoints, style="Card.TFrame")
        grid.pack(fill="x")
        grid.columnconfigure(1, weight=1)

        def add_row(row_index: int, label: str, var: tk.StringVar, kind: str, reset_cb: Callable[[], None], hint: str = "") -> None:
            ttk.Label(grid, text=label, style="Card.TLabel").grid(row=row_index, column=0, sticky="w", padx=(0, 12), pady=(4, 1))
            ttk.Entry(grid, textvariable=var).grid(row=row_index, column=1, sticky="ew", padx=(0, 8), pady=(4, 1))
            ttk.Button(grid, text="测试", style="Secondary.TButton", command=lambda k=kind: self._start_probe(k)).grid(row=row_index, column=2, sticky="w", padx=(0, 6), pady=(4, 1))
            ttk.Button(grid, text="重置", style="Ghost.TButton", command=reset_cb).grid(row=row_index, column=3, sticky="w", pady=(4, 1))
            result_var = tk.StringVar(value=hint)
            self.probe_vars[kind] = result_var
            result_label = ttk.Label(grid, textvariable=result_var, style="Card.Muted.TLabel", wraplength=760, justify="left")
            self.probe_labels[kind] = result_label
            result_label.grid(row=row_index + 1, column=1, columnspan=3, sticky="w", pady=(0, 3))

        add_row(0, "PyPI / uv 包索引", self.var_pypi, "pypi", self.on_reset_pypi)
        add_row(2, "Hugging Face Endpoint", self.var_hf, "hf", self.on_reset_hf)
        gh_row = ttk.Frame(grid, style="Card.TFrame")
        gh_row.grid(row=4, column=0, columnspan=4, sticky="ew", pady=(4, 1))
        ttk.Label(gh_row, text="GitHub 加速前缀", style="Card.TLabel").pack(side="left", padx=(0, 12))
        self.gh_combo = ttk.Combobox(
            gh_row, textvariable=self.var_gh_mode, state="readonly", width=18,
            values=["自动"] + list(GITHUB_PRESET_MIRRORS) + ["自定义"],
        )
        self.gh_combo.pack(side="left", padx=(0, 8))
        self.gh_custom_entry = ttk.Entry(gh_row, textvariable=self.var_gh_custom, width=58)
        self.gh_custom_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        ttk.Button(gh_row, text="测试", style="Secondary.TButton", command=lambda: self._start_probe("github")).pack(side="left", padx=(0, 6))
        ttk.Button(gh_row, text="重置", style="Ghost.TButton", command=self.on_reset_github).pack(side="left")
        self.var_gh_mode.trace_add("write", lambda *_: self._on_github_mode_change())
        self.var_gh_custom.trace_add("write", lambda *_: self._sync_github_prefix_from_form())
        self._on_github_mode_change(initial=True)
        gh_result_var = tk.StringVar(value="自动 = 依次使用内置加速前缀并在失败时回退官方 GitHub；自定义 = 使用下方输入的完整前缀。")
        self.probe_vars["github"] = gh_result_var
        gh_result_label = ttk.Label(grid, textvariable=gh_result_var, style="Card.Muted.TLabel", wraplength=760, justify="left")
        self.probe_labels["github"] = gh_result_label
        gh_result_label.grid(row=5, column=1, columnspan=3, sticky="w", pady=(0, 3))
        add_row(6, "uv Python 下载镜像", self.var_uvpy, "uv_python", self.on_reset_uvpy,
                hint="留空则使用 uv 默认策略（不注入 UV_PYTHON_INSTALL_MIRROR）。")

        optional = self._make_card(page, padx=16, pady=11, expand=False, fill="x")
        ttk.Label(optional, text="Homebrew 镜像（可选）", style="Card.Section.TLabel").pack(anchor="w", pady=(0, 4))
        optional_grid = ttk.Frame(optional, style="Card.TFrame")
        optional_grid.pack(fill="x")
        optional_grid.columnconfigure(1, weight=1)
        ttk.Label(optional_grid, text="BREW", style="Card.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 12), pady=2)
        ttk.Entry(optional_grid, textvariable=self.var_brew).grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=2)
        ttk.Button(optional_grid, text="测试 Homebrew", style="Secondary.TButton", command=self.on_test_brew).grid(row=0, column=2, sticky="w", pady=2)
        ttk.Label(optional_grid, text="CORE", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=2)
        ttk.Entry(optional_grid, textvariable=self.var_core).grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=2)
        ttk.Button(optional_grid, text="重置", style="Ghost.TButton", command=self.on_reset_brew).grid(row=1, column=2, sticky="w", pady=2)
        brew_var = tk.StringVar(value="仅当已安装 Homebrew 且用于可选 ffmpeg 时注入；留空使用官方远端。")
        self.probe_vars["brew"] = brew_var
        brew_label = ttk.Label(optional_grid, textvariable=brew_var, style="Card.Muted.TLabel", wraplength=760, justify="left")
        self.probe_labels["brew"] = brew_label
        brew_label.grid(row=2, column=1, columnspan=2, sticky="w", pady=(0, 2))

        actions = tk.Frame(page, background=palette["bg"])
        actions.pack(fill="x", padx=6, pady=(10, 0))
        self._make_button(actions, "保存设置", "Primary.TButton", self.on_save_mirrors).pack(side="left", padx=(0, 8))
        self._make_button(actions, "检查全部镜像", "Secondary.TButton", self.on_test_all_mirrors).pack(side="left", padx=(0, 8))
        self._make_button(actions, "查看当前生效环境变量", "Ghost.TButton", self.on_show_effective_env).pack(side="left")
        all_var = tk.StringVar(value="")
        self.probe_vars["all"] = all_var
        all_label = tk.Label(page, textvariable=all_var, background=palette["bg"], foreground=palette["text_secondary"],
                             font=self._ui_font(11), anchor="w", justify="left", wraplength=820)
        self.probe_labels["all"] = all_label
        all_label.pack(fill="x", anchor="w", padx=6, pady=(8, 0))

    def _build_deps_tab(self) -> None:
        page = self.tab_deps
        palette = self.palette
        top = tk.Frame(page, background=palette["bg"])
        top.pack(fill="x", padx=4, pady=(4, 4))
        self.btn_install_all = self._make_button(top, "一键安装全部", "Primary.TButton", self.on_install_all)
        self.btn_install_all.pack(side="left", padx=(0, 8))
        self._make_button(top, "一键卸载全部…", "DangerText.TButton", self.on_uninstall_all_shortcut).pack(side="left", padx=(0, 8))
        self._make_button(top, "重新检查", "Secondary.TButton", self.on_check_env).pack(side="left", padx=(0, 8))
        self._make_button(top, "显示命令", "Ghost.TButton", self.on_show_dep_commands).pack(side="left", padx=(0, 10))
        self.var_install_ffmpeg = tk.BooleanVar(value=False)
        ttk.Checkbutton(top, text="同时安装 ffmpeg（可选，默认不装）", variable=self.var_install_ffmpeg, style="TCheckbutton").pack(side="left")

        summary = tk.Frame(page, background=palette["bg"])
        summary.pack(fill="x", padx=4, pady=(2, 2))
        self.deps_summary_var = tk.StringVar(value="必需项检查中…")
        self.deps_summary_pill = self._make_pill(summary, self.deps_summary_var, "neutral")
        self.deps_summary_pill.pack(side="left", padx=(0, 10))
        ttk.Label(summary, text="ffmpeg 为可选组件；选中一行后可单独安装、移除或查看说明。", style="Muted.TLabel").pack(side="left")
        self.deps_progress_var = tk.StringVar(value="")
        self.deps_progress_label = tk.Label(summary, textvariable=self.deps_progress_var, background=palette["bg"],
                                            foreground=palette["text_secondary"], font=self._ui_font(11), anchor="w")
        self.deps_progress_bar = ttk.Progressbar(summary, mode="determinate", maximum=100, style="Accent.Horizontal.TProgressbar", length=240)
        self.deps_progress_label.pack_forget()
        self.deps_progress_bar.pack_forget()

        card = self._make_card(page, padx=10, pady=10)
        cols = ("status", "name", "path", "version", "size", "note")
        headings = ("状态", "依赖项", "路径", "版本 / 标识", "占用空间", "说明")
        widths = (120, 185, 330, 190, 100, 230)
        _, self.deps_tree, _, _ = self._make_scrollable_tree(card, cols, headings, widths, (False, False, True, False, False, True))
        self.deps_tree.configure(height=10)
        self.deps_tree.tag_configure("installed", foreground=palette["success"])
        self.deps_tree.tag_configure("missing", foreground=palette["text_secondary"])
        self.deps_tree.tag_configure("optional", foreground=palette["warning"])
        self.deps_tree.tag_configure("working", foreground=palette["accent_hover"])
        self.deps_tree.tag_configure("failed", foreground=palette["danger"])
        self.deps_tree.bind("<<TreeviewSelect>>", self._on_dep_selected)

        actions = tk.Frame(page, background=palette["surface"], highlightbackground=palette["border"], highlightthickness=1, padx=12, pady=10)
        actions.pack(fill="x", padx=6, pady=(6, 4))
        self.dep_selection_var = tk.StringVar(value="请选择一个依赖项查看可用操作。")
        tk.Label(actions, textvariable=self.dep_selection_var, background=palette["surface"], foreground=palette["text"],
                 font=self._ui_font(12)).pack(side="left", padx=(0, 12))
        self.btn_dep_guide = self._make_button(actions, "说明", "Ghost.TButton", self.on_dep_guide)
        self.btn_dep_guide.pack(side="right", padx=(6, 0))
        self.btn_dep_open = self._make_button(actions, "打开位置", "Secondary.TButton", self.on_dep_open)
        self.btn_dep_open.pack(side="right", padx=(6, 0))
        self.btn_dep_remove = self._make_button(actions, "移除", "DangerText.TButton", self.on_dep_remove)
        self.btn_dep_remove.pack(side="right", padx=(6, 0))
        self.btn_dep_install = self._make_button(actions, "安装", "Primary.TButton", self.on_dep_install)
        self.btn_dep_install.pack(side="right", padx=(6, 0))

    def _build_bridge_tab(self) -> None:
        page = self.tab_bridge
        palette = self.palette
        self.bridge_status_var = tk.StringVar(value="○ 已停止")
        self.var_bridge_host = tk.StringVar()
        self.var_bridge_port = tk.StringVar()
        self.var_bridge_token = tk.StringVar()
        self.var_token_visible = tk.BooleanVar(value=False)
        self.var_require_ac = tk.BooleanVar(value=True)
        self.var_memory_budget = tk.StringVar(value="")
        self.var_pressure_level = tk.StringVar(value="1")
        self.bridge_local_url_var = tk.StringVar()
        self.bridge_lan_url_var = tk.StringVar()

        status_card = self._make_card(page, padx=16, pady=12, expand=False, fill="x")
        status_row = ttk.Frame(status_card, style="Card.TFrame")
        status_row.pack(fill="x")
        self.bridge_status_pill = self._make_pill(status_row, self.bridge_status_var, "neutral", padx=14, pady=6)
        self.bridge_status_pill.configure(font=self._ui_font(15, bold=True))
        self.bridge_status_pill.pack(side="left")
        ttk.Label(status_row, text="HTTP 桥接进程 · 收请求并拉起一次性 CLI 子进程，不常驻加载模型", style="Card.Muted.TLabel").pack(side="left", padx=(12, 0))
        buttons = ttk.Frame(status_card, style="Card.TFrame")
        buttons.pack(fill="x", pady=(9, 0))
        self.btn_bridge_start = self._make_button(buttons, "启动桥接", "Primary.TButton", self.on_bridge_start)
        self.btn_bridge_start.pack(side="left", padx=(0, 8))
        self.btn_bridge_stop = self._make_button(buttons, "停止桥接", "Secondary.TButton", self.on_bridge_stop)
        self.btn_bridge_stop.pack(side="left", padx=(0, 8))
        self.btn_bridge_restart = self._make_button(buttons, "重启桥接", "Secondary.TButton", self.on_bridge_restart)
        self.btn_bridge_restart.pack(side="left", padx=(0, 8))
        self._make_button(buttons, "复制局域网地址", "Ghost.TButton", self.on_copy_lan_url).pack(side="left", padx=(0, 8))
        self._make_button(buttons, "查看日志", "Ghost.TButton", self.on_view_bridge_log).pack(side="left")

        form_card = self._make_card(page, padx=16, pady=12, expand=False, fill="x")
        self._card_section(form_card, "连接设置")
        form = ttk.Frame(form_card, style="Card.TFrame")
        form.pack(fill="x")
        host_row = ttk.Frame(form, style="Card.TFrame")
        host_row.pack(fill="x", pady=(0, 5))
        ttk.Label(host_row, text="监听地址", style="Card.TLabel", width=12).pack(side="left")
        ttk.Entry(host_row, textvariable=self.var_bridge_host, width=20).pack(side="left")
        ttk.Label(host_row, text="端口", style="Card.TLabel", width=6).pack(side="left", padx=(14, 0))
        ttk.Entry(host_row, textvariable=self.var_bridge_port, width=9).pack(side="left")
        token_row = ttk.Frame(form, style="Card.TFrame")
        token_row.pack(fill="x", pady=(0, 2))
        ttk.Label(token_row, text="Token", style="Card.TLabel", width=12).pack(side="left")
        self.token_entry = ttk.Entry(token_row, textvariable=self.var_bridge_token, show="•")
        self.token_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._make_button(token_row, "随机生成", "Secondary.TButton", self.on_random_token).pack(side="left", padx=(0, 8))
        ttk.Checkbutton(token_row, text="显示 Token", variable=self.var_token_visible, command=self.on_toggle_token, style="Card.TCheckbutton").pack(side="left")
        power_row = ttk.Frame(form, style="Card.TFrame")
        power_row.pack(fill="x", pady=(2, 2))
        ttk.Label(power_row, text="生成电源要求", style="Card.TLabel", width=12).pack(side="left")
        ttk.Checkbutton(power_row, text="要求接入电源（--require-ac，默认开启）",
                        variable=self.var_require_ac, style="Card.TCheckbutton").pack(side="left")
        ttk.Label(power_row, text="内存压力上限", style="Card.TLabel", width=12).pack(side="left", padx=(16, 0))
        self.pressure_level_combo = ttk.Combobox(power_row, textvariable=self.var_pressure_level, state="readonly", width=6,
                                                values=["1", "2", "4"])
        self.pressure_level_combo.pack(side="left", padx=(0, 6))
        ttk.Label(power_row, text="1=严格（默认） 2=允许警告 4=允许严重", style="Card.Muted.TLabel").pack(side="left")
        memory_row = ttk.Frame(form, style="Card.TFrame")
        memory_row.pack(fill="x", pady=(2, 2))
        ttk.Label(memory_row, text="内存预算", style="Card.TLabel", width=12).pack(side="left")
        self.memory_budget_entry = ttk.Entry(memory_row, textvariable=self.var_memory_budget, width=10)
        self.memory_budget_entry.pack(side="left", padx=(0, 6))
        ttk.Label(memory_row, text="GiB", style="Card.Muted.TLabel").pack(side="left", padx=(0, 4))
        self._make_button(memory_row, "自动", "Ghost.TButton", self.on_reset_memory_budget).pack(side="left", padx=(0, 10))
        self.memory_budget_hint = tk.Label(memory_row, text="", background=palette["surface"],
                                          foreground=palette["text_secondary"], font=self._ui_font(11), anchor="w")
        self.memory_budget_hint.pack(side="left", fill="x", expand=True)
        self.var_memory_budget.trace_add("write", lambda *_: self._refresh_memory_budget_hint())
        self._refresh_memory_budget_hint()
        ttk.Label(form_card, text="修改监听地址、端口、Token、电源要求或内存预算后，点击“启动桥接”或“重启桥接”保存并生效。", style="Card.Muted.TLabel").pack(anchor="w", pady=(5, 0))
        power_note = tk.Frame(form_card, background=palette["warning_soft"], padx=10, pady=6)
        power_note.pack(fill="x", pady=(6, 0))
        tk.Label(power_note, text="关闭“要求接入电源”后可用电池供电生成，但可能因降频、交换压力或中途休眠而变慢或不稳定，耗时也会明显变长；仅在不方便插电时临时开启。",
                 background=palette["warning_soft"], foreground=palette["warning"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w")
        budget_note = tk.Frame(form_card, background=palette["info_soft"], padx=10, pady=6)
        budget_note.pack(fill="x", pady=(6, 0))
        tk.Label(budget_note, text="内存预算参考（上游要求 > 5 GiB 且 ≤ 总内存 − 4 GiB；8bit 推理峰值约 7.3 GiB）：",
                 background=palette["info_soft"], foreground=palette["info"], font=self._ui_font(11, bold=True),
                 anchor="w").pack(fill="x", anchor="w")
        tk.Label(budget_note, text=self._budget_reference_table(),
                 background=palette["info_soft"], foreground=palette["text_secondary"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w", pady=(2, 0))
        tk.Label(budget_note, text="数值越小越不容易触发 macOS 内存压力，但可用余量越少、越容易变慢；留空表示按本机内存自动计算。若生成时报 System memory pressure is not normal，请先释放内存并调低预算。",
                 background=palette["info_soft"], foreground=palette["text_secondary"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w", pady=(3, 0))
        pressure_note = tk.Frame(form_card, background=palette["info_soft"], padx=10, pady=6)
        pressure_note.pack(fill="x", pady=(6, 0))
        tk.Label(pressure_note, text="内存压力等级来自 macOS 的 kern.memorystatus_vm_pressure_level：1=正常、2=警告、4=严重。",
                 background=palette["info_soft"], foreground=palette["info"], font=self._ui_font(11, bold=True),
                 anchor="w").pack(fill="x", anchor="w")
        tk.Label(pressure_note, text="上游 mlx-yue 硬性要求等级必须为 1，否则直接中止生成。选择 2 或 4 时，本程序会通过 mlx_yue_runner.py 只放宽这一项判定（进程占用预算、可用内存下限、新增 swap 检查仍保持上游原样）。",
                 background=palette["info_soft"], foreground=palette["text_secondary"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w", pady=(2, 0))
        tk.Label(pressure_note, text="放宽后可能出现换页、明显变慢，甚至被 macOS 强制终止进程；建议配合更小的内存预算使用。改完需重启桥接。",
                 background=palette["info_soft"], foreground=palette["warning"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w", pady=(2, 0))
        lock_note = tk.Frame(form_card, background=palette["success_soft"], padx=10, pady=6)
        lock_note.pack(fill="x", pady=(6, 0))
        tk.Label(lock_note, text="锁屏也能继续生成：启动桥接时本程序会同时拉起 caffeinate 防止系统空闲睡眠，远程任务不会卡在排队。",
                 background=palette["success_soft"], foreground=palette["success"], font=self._ui_font(11, bold=True),
                 anchor="w").pack(fill="x", anchor="w")
        tk.Label(lock_note, text="注意：合盖休眠、手动睡眠与“完全关机”仍会中断任务——caffeinate 只能阻止空闲自动睡眠。停止桥接时防休眠进程会一并关闭。",
                 background=palette["success_soft"], foreground=palette["text_secondary"], font=self._ui_font(11),
                 wraplength=820, justify="left", anchor="w").pack(fill="x", anchor="w", pady=(2, 0))

        address_card = self._make_card(page, padx=16, pady=11, expand=False, fill="x")
        ttk.Label(address_card, textvariable=self.bridge_local_url_var, style="Card.TLabel", font=self._ui_font(12, mono=True)).pack(anchor="w")
        ttk.Label(address_card, textvariable=self.bridge_lan_url_var, style="Card.TLabel", font=self._ui_font(12, mono=True)).pack(anchor="w", pady=(4, 0))
        warning = tk.Frame(address_card, background=palette["warning_soft"], padx=10, pady=6)
        warning.pack(fill="x", pady=(8, 0))
        tk.Label(warning, text="提示：只允许可信局域网访问，不要把 8765 暴露到公网；Token 不会写入命令日志。",
                 background=palette["warning_soft"], foreground=palette["warning"], font=self._ui_font(11),
                 wraplength=820, justify="left").pack(anchor="w")

        log_card = self._make_card(page, padx=10, pady=10)
        ttk.Label(log_card, text="最新桥接日志（bridge.log 末尾）", style="Card.Section.TLabel").pack(anchor="w", padx=4, pady=(0, 6))
        log_frame = ttk.Frame(log_card, style="Card.TFrame")
        log_frame.pack(fill="both", expand=True)
        self.bridge_log_text = tk.Text(log_frame, height=7, state="disabled", wrap="none", padx=8, pady=6)
        self._style_text(self.bridge_log_text, terminal=True, mono=True)
        log_v = ttk.Scrollbar(log_frame, orient="vertical", style="Terminal.Vertical.TScrollbar", command=self.bridge_log_text.yview)
        log_h = ttk.Scrollbar(log_frame, orient="horizontal", command=self.bridge_log_text.xview)
        self.bridge_log_text.configure(yscrollcommand=log_v.set, xscrollcommand=log_h.set)
        self.bridge_log_text.grid(row=0, column=0, sticky="nsew")
        log_v.grid(row=0, column=1, sticky="ns")
        log_h.grid(row=1, column=0, sticky="ew")
        log_frame.rowconfigure(0, weight=1)
        log_frame.columnconfigure(0, weight=1)

    def _build_generate_tab(self) -> None:
        page = self.tab_generate
        palette = self.palette
        self.var_gen_style = tk.StringVar(value=self.STYLE_DEFAULT)
        self.var_gen_seed = tk.StringVar(value="42")

        form_card = self._make_card(page, padx=16, pady=12, expand=False, fill="x")
        self._card_section(form_card, "创作参数")
        form = ttk.Frame(form_card, style="Card.TFrame")
        form.pack(fill="x")
        form.columnconfigure(1, weight=1)
        ttk.Label(form, text="Style", style="Card.TLabel").grid(row=0, column=0, sticky="nw", padx=(0, 10), pady=(3, 3))
        ttk.Entry(form, textvariable=self.var_gen_style).grid(row=0, column=1, sticky="ew", pady=(3, 3))
        ttk.Label(form, text="Lyrics", style="Card.TLabel").grid(row=1, column=0, sticky="nw", padx=(0, 10), pady=(5, 3))
        lyrics_wrap = ttk.Frame(form, style="Card.TFrame")
        lyrics_wrap.grid(row=1, column=1, sticky="ew", pady=(4, 3))
        self.gen_lyrics_text = tk.Text(lyrics_wrap, height=5, wrap="word", undo=True, padx=8, pady=6)
        self._style_text(self.gen_lyrics_text, terminal=False, mono=False)
        lyrics_scroll = ttk.Scrollbar(lyrics_wrap, orient="vertical", command=self.gen_lyrics_text.yview)
        self.gen_lyrics_text.configure(yscrollcommand=lyrics_scroll.set)
        self.gen_lyrics_text.pack(side="left", fill="both", expand=True)
        lyrics_scroll.pack(side="right", fill="y")
        self.gen_lyrics_text.insert("1.0", self.LYRICS_DEFAULT)
        ttk.Label(form, text="Seed", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 10), pady=(4, 0))
        seed_row = ttk.Frame(form, style="Card.TFrame")
        seed_row.grid(row=2, column=1, sticky="w", pady=(4, 0))
        ttk.Entry(seed_row, textvariable=self.var_gen_seed, width=14).pack(side="left")
        ttk.Label(seed_row, text="整数；相同 style / lyrics / seed 便于复现实验", style="Card.Muted.TLabel").pack(side="left", padx=(10, 0))
        ttk.Label(form, text="生成模式", style="Card.TLabel").grid(row=3, column=0, sticky="w", padx=(0, 10), pady=(4, 0))
        mode_row = ttk.Frame(form, style="Card.TFrame")
        mode_row.grid(row=3, column=1, sticky="w", pady=(4, 0))
        self.var_gen_cot = tk.StringVar(value="full")
        self.gen_cot_combo = ttk.Combobox(mode_row, textvariable=self.var_gen_cot, state="readonly", width=8,
                                          values=["full", "melody", "off"])
        self.gen_cot_combo.pack(side="left")
        ttk.Label(mode_row, text="full=生成 ABC 谱+音乐；melody=旋律；off=直接生成", style="Card.Muted.TLabel").pack(side="left", padx=(8, 0))
        ttk.Label(form, text="高级参数", style="Card.TLabel").grid(row=4, column=0, sticky="nw", padx=(0, 10), pady=(6, 0))
        adv = ttk.Frame(form, style="Card.TFrame")
        adv.grid(row=4, column=1, sticky="ew", pady=(5, 0))
        self.var_gen_max_tokens = tk.StringVar(value="")
        self.var_gen_max_duration = tk.StringVar(value="")
        self.var_gen_cfg_scale = tk.StringVar(value="")
        self.var_gen_instrumental = tk.BooleanVar(value=False)
        ttk.Label(adv, text="最大时长(秒)", style="Card.Muted.TLabel").pack(side="left")
        ttk.Entry(adv, textvariable=self.var_gen_max_duration, width=8).pack(side="left", padx=(4, 8))
        ttk.Label(adv, text="max_tokens", style="Card.Muted.TLabel").pack(side="left")
        ttk.Entry(adv, textvariable=self.var_gen_max_tokens, width=9).pack(side="left", padx=(4, 12))
        ttk.Label(adv, text="cfg_scale", style="Card.Muted.TLabel").pack(side="left")
        ttk.Entry(adv, textvariable=self.var_gen_cfg_scale, width=8).pack(side="left", padx=(4, 12))
        ttk.Checkbutton(adv, text="纯音乐 instrumental", variable=self.var_gen_instrumental, style="Card.TCheckbutton").pack(side="left")
        ttk.Label(form, text="ABC 谱", style="Card.TLabel").grid(row=5, column=0, sticky="nw", padx=(0, 10), pady=(5, 0))
        self.gen_abc_text = tk.Text(form, height=3, wrap="none", undo=True, padx=8, pady=6)
        self._style_text(self.gen_abc_text, terminal=False, mono=True)
        self.gen_abc_scroll = ttk.Scrollbar(form, orient="vertical", command=self.gen_abc_text.yview)
        self.gen_abc_text.configure(yscrollcommand=self.gen_abc_scroll.set)
        self.gen_abc_text.grid(row=5, column=1, sticky="ew", pady=(4, 0))
        self.gen_abc_scroll.grid(row=5, column=2, sticky="ns", pady=(4, 0))
        ttk.Label(form_card, text="留空 = 使用上游默认（cot=full、semantic max_tokens=9000、cfg_scale 默认 1.0）。ABC 谱仅在 cot 为 full/melody 时生效；约 25 帧/秒，想要 60 秒可试 max_tokens≈1500（估算，非保证）。",
                  style="Card.Muted.TLabel", wraplength=820, justify="left").pack(anchor="w", pady=(5, 0))
        buttons = ttk.Frame(form_card, style="Card.TFrame")
        buttons.pack(fill="x", pady=(10, 0))
        self.btn_gen_submit = self._make_button(buttons, "提交生成", "Primary.TButton", self.on_generate_submit)
        self.btn_gen_submit.pack(side="left", padx=(0, 8))
        self.btn_gen_refresh = self._make_button(buttons, "刷新状态", "Secondary.TButton", self.on_generate_refresh)
        self.btn_gen_refresh.pack(side="left", padx=(0, 8))
        self.btn_gen_download = self._make_button(buttons, "下载音频到 gui-downloads", "Secondary.TButton", self.on_generate_download)
        self.btn_gen_download.pack(side="left", padx=(0, 8))
        self._make_button(buttons, "打开下载目录", "Ghost.TButton", self.on_open_downloads_dir).pack(side="left")

        status_card = self._make_card(page, padx=12, pady=9, expand=False, fill="x")
        self.gen_status_var = tk.StringVar(value="尚未提交任务。同一时间只允许一个正在生成的任务，避免 16GB Mac 内存打满。")
        self.gen_status_label = tk.Label(status_card, textvariable=self.gen_status_var, background=palette["surface_alt"],
                                         foreground=palette["text"], font=self._ui_font(11), anchor="w", justify="left",
                                         padx=10, pady=7, wraplength=820)
        self.gen_status_label.pack(fill="x")
        status_bottom = ttk.Frame(status_card, style="Card.TFrame")
        status_bottom.pack(fill="x", pady=(6, 0))
        self.poll_status_var = tk.StringVar(value="桥接轮询：等待桥接运行")
        ttk.Label(status_bottom, textvariable=self.poll_status_var, style="Card.Muted.TLabel").pack(side="left")
        self.job_progress = ttk.Progressbar(status_bottom, mode="indeterminate", style="Accent.Horizontal.TProgressbar", length=150)

        jobs_card = self._make_card(page, padx=10, pady=9, expand=False, fill="x")
        ttk.Label(jobs_card, text="任务列表", style="Card.Section.TLabel").pack(anchor="w", padx=4, pady=(0, 3))
        cols = ("job_id", "status", "created_at", "updated_at", "audio_name")
        headings = ("job_id", "status", "created_at", "updated_at", "audio")
        widths = (285, 100, 185, 185, 220)
        _, self.jobs_tree, _, _ = self._make_scrollable_tree(jobs_card, cols, headings, widths, (True, False, False, False, True))
        self.jobs_tree.configure(height=3)
        self.jobs_tree.tag_configure("active", foreground=palette["info"])
        self.jobs_tree.tag_configure("running", foreground=palette["warning"])
        self.jobs_tree.tag_configure("completed", foreground=palette["success"])
        self.jobs_tree.tag_configure("failed", foreground=palette["danger"])
        self.jobs_tree.tag_configure("lost", foreground=palette["danger"])
        self.jobs_tree.bind("<<TreeviewSelect>>", self._on_job_selected)

        log_card = self._make_card(page, padx=10, pady=9)
        ttk.Label(log_card, text="所选任务的 log_tail / 错误信息", style="Card.Section.TLabel").pack(anchor="w", padx=4, pady=(0, 4))
        joblog_frame = ttk.Frame(log_card, style="Card.TFrame")
        joblog_frame.pack(fill="both", expand=True)
        self.job_log_text = tk.Text(joblog_frame, height=4, state="disabled", wrap="none", padx=8, pady=6)
        self._style_text(self.job_log_text, terminal=True, mono=True)
        joblog_v = ttk.Scrollbar(joblog_frame, orient="vertical", style="Terminal.Vertical.TScrollbar", command=self.job_log_text.yview)
        joblog_h = ttk.Scrollbar(joblog_frame, orient="horizontal", command=self.job_log_text.xview)
        self.job_log_text.configure(yscrollcommand=joblog_v.set, xscrollcommand=joblog_h.set)
        self.job_log_text.grid(row=0, column=0, sticky="nsew")
        joblog_v.grid(row=0, column=1, sticky="ns")
        joblog_h.grid(row=1, column=0, sticky="ew")
        joblog_frame.rowconfigure(0, weight=1)
        joblog_frame.columnconfigure(0, weight=1)

    def _build_outputs_tab(self) -> None:
        page = self.tab_outputs
        palette = self.palette
        self.cli_path_var = tk.StringVar()
        self.bridge_jobs_path_var = tk.StringVar()
        self.outputs_count_var = tk.StringVar(value="0 个音频")
        path_card = self._make_card(page, padx=14, pady=10, expand=False, fill="x")
        path_left = ttk.Frame(path_card, style="Card.TFrame")
        path_left.pack(side="left", fill="x", expand=True)
        ttk.Label(path_left, textvariable=self.cli_path_var, style="Card.TLabel", font=self._ui_font(11, mono=True)).pack(anchor="w")
        ttk.Label(path_left, textvariable=self.bridge_jobs_path_var, style="Card.TLabel", font=self._ui_font(11, mono=True)).pack(anchor="w", pady=(4, 0))
        self.outputs_count_pill = self._make_pill(path_card, self.outputs_count_var, "info", padx=10, pady=4)
        self.outputs_count_pill.pack(side="right", anchor="ne")

        toolbar = tk.Frame(page, background=palette["bg"])
        toolbar.pack(fill="x", padx=4, pady=(8, 3))
        self._make_button(toolbar, "打开 CLI 输出", "Secondary.TButton", self.on_open_cli_output).pack(side="left", padx=(0, 6))
        self._make_button(toolbar, "打开桥接输出", "Secondary.TButton", self.on_open_bridge_output).pack(side="left", padx=(0, 6))
        self._make_button(toolbar, "刷新", "Ghost.TButton", self.on_refresh_outputs).pack(side="left", padx=(0, 6))
        self._make_button(toolbar, "删除空任务目录", "Ghost.TButton", self.on_remove_empty_job_dirs).pack(side="left", padx=(0, 10))
        self.btn_output_delete = self._make_button(toolbar, "删除所选文件", "DangerText.TButton", self.on_delete_output)
        self.btn_output_delete.pack(side="right")
        self.btn_output_play = self._make_button(toolbar, "播放", "Secondary.TButton", self.on_play_output)
        self.btn_output_play.pack(side="right", padx=(0, 6))
        self.btn_output_copy = self._make_button(toolbar, "复制路径", "Ghost.TButton", self.on_copy_selected_output_path)
        self.btn_output_copy.pack(side="right", padx=(0, 6))

        card = self._make_card(page, padx=10, pady=10)
        cols = ("name", "size", "mtime", "source", "path")
        headings = ("文件名", "大小", "修改时间", "来源", "路径")
        widths = (230, 95, 165, 165, 360)
        _, self.output_tree, _, _ = self._make_scrollable_tree(card, cols, headings, widths, (False, False, False, False, True))
        self.output_tree.configure(height=11)
        self.output_tree.bind("<<TreeviewSelect>>", self._on_output_selected)
        self.outputs_empty_label = tk.Label(card, text="尚未发现输出音频。提交生成并下载后，音频会出现在这里。",
                                            background=palette["surface"], foreground=palette["muted"], font=self._ui_font(11), pady=10)
        ttk.Label(page, text="“播放”在 macOS 上使用 afplay（缺失时回退系统默认应用）；删除仅限输出目录内的音频文件，需确认。",
                  style="Muted.TLabel").pack(anchor="w", padx=6, pady=(6, 0))

    def _configure_log_tags(self) -> None:
        palette = self.palette
        colors = {
            "CMD": palette["accent"], "ENV": palette["terminal_env"], "OK": palette["terminal_ok"],
            "WARN": palette["terminal_warn"], "ERR": palette["terminal_err"], "STDERR": palette["terminal_stderr"],
            "STDOUT": palette["terminal_text"], "DEFAULT": palette["terminal_text"],
        }
        for tag, color in colors.items():
            self.log_text.tag_configure(tag, foreground=color)

    def _build_logs_tab(self) -> None:
        page = self.tab_logs
        palette = self.palette
        toolbar_card = self._make_card(page, padx=12, pady=9, expand=False, fill="x")
        toolbar = ttk.Frame(toolbar_card, style="Card.TFrame")
        toolbar.pack(fill="x")
        ttk.Label(toolbar, text="过滤文本", style="Card.TLabel").pack(side="left", padx=(0, 8))
        self.var_log_filter = tk.StringVar(value="")
        filter_entry = ttk.Entry(toolbar, textvariable=self.var_log_filter, width=28)
        filter_entry.pack(side="left", padx=(0, 8))
        filter_entry.bind("<Return>", lambda _event: self.on_apply_log_filter())
        self._make_button(toolbar, "应用过滤", "Secondary.TButton", self.on_apply_log_filter).pack(side="left", padx=(0, 6))
        self._make_button(toolbar, "清空显示区", "Ghost.TButton", self.on_clear_log_view).pack(side="left", padx=(0, 6))
        self._make_button(toolbar, "打开日志目录", "Ghost.TButton", self.on_open_log_dir).pack(side="left", padx=(0, 12))
        self.var_log_autoscroll = tk.BooleanVar(value=True)
        ttk.Checkbutton(toolbar, text="自动滚动", variable=self.var_log_autoscroll, style="Card.TCheckbutton").pack(side="left")

        legend = tk.Frame(page, background=palette["bg"])
        legend.pack(fill="x", padx=8, pady=(2, 6))
        legend_items = [("CMD", palette["accent"]), ("ENV", palette["info"]), ("OK", palette["success"]),
                        ("WARN", palette["warning"]), ("ERR", palette["danger"]), ("STDOUT", palette["text_secondary"])]
        tk.Label(legend, text="日志级别", background=palette["bg"], foreground=palette["muted"], font=self._ui_font(10)).pack(side="left", padx=(0, 8))
        for label_text, color in legend_items:
            tk.Label(legend, text="●", background=palette["bg"], foreground=color, font=self._ui_font(10)).pack(side="left")
            tk.Label(legend, text=label_text, background=palette["bg"], foreground=palette["text_secondary"], font=self._ui_font(10)).pack(side="left", padx=(2, 10))

        card = self._make_card(page, padx=10, pady=10)
        frame = ttk.Frame(card, style="Card.TFrame")
        frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(frame, state="disabled", wrap="none", padx=12, pady=10, spacing1=1, spacing3=2, endline=0)
        self._style_text(self.log_text, terminal=True, mono=True)
        self._configure_log_tags()
        self.log_scroll = ttk.Scrollbar(frame, orient="vertical", style="Terminal.Vertical.TScrollbar", command=self.log_text.yview)
        self.log_hscroll = ttk.Scrollbar(frame, orient="horizontal", style="Terminal.Horizontal.TScrollbar", command=self.log_text.xview)
        self.log_text.configure(yscrollcommand=self._on_log_scroll, xscrollcommand=self.log_hscroll.set)
        self.log_text.grid(row=0, column=0, sticky="nsew")
        self.log_scroll.grid(row=0, column=1, sticky="ns")
        self.log_hscroll.grid(row=1, column=0, sticky="ew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self._log_follow = True

    def _build_uninstall_tab(self) -> None:
        page = self.tab_uninstall
        palette = self.palette
        warning = tk.Frame(page, background=palette["danger_soft"], highlightbackground=palette["danger"], highlightthickness=1, padx=14, pady=10)
        warning.pack(fill="x", padx=6, pady=(4, 5))
        tk.Label(warning, text="⚠ 危险区域 · 卸载会删除本机文件，不可撤销", background=palette["danger_soft"],
                 foreground=palette["danger"], font=self._ui_font(13, bold=True)).pack(anchor="w")
        tk.Label(warning, text="请逐项核对范围。本程序不会调用 sudo，不会杀未知进程，也不会卸载 git / Xcode CLT。",
                 background=palette["danger_soft"], foreground=palette["text_secondary"], font=self._ui_font(11)).pack(anchor="w", pady=(3, 0))

        scope_card = self._make_card(page, padx=14, pady=11, expand=False, fill="x")
        self._card_section(scope_card, "卸载范围")
        self.uninstall_vars: Dict[str, tk.BooleanVar] = {}
        defaults = default_uninstall_options()
        for key in defaults:
            self.uninstall_vars[key] = tk.BooleanVar(value=defaults[key])
        opts_frame = ttk.Frame(scope_card, style="Card.TFrame")
        opts_frame.pack(fill="x")
        labels = [
            ("stop_bridge", "停止 HTTP 桥接服务（删除其文件前必须停止）"),
            ("venv", "删除虚拟环境 .venv"),
            ("bridge_script", "删除桥接脚本"),
            ("project_dir", "删除整个 mlx-Yue 项目目录（完整卸载，需 DELETE）"),
            ("models", "删除模型权重（AR 8-bit / NAR BF16 / VAE）"),
            ("outputs", "删除输出音频（CLI、GUI 下载、桥接任务）"),
            ("uv", "移除 uv（可能影响其他项目）"),
            ("python312", "卸载 uv 管理的 Python 3.12（不建议，可能影响其他项目）"),
        ]
        for index, (key, text) in enumerate(labels):
            ttk.Checkbutton(opts_frame, text=text, variable=self.uninstall_vars[key], command=self._on_uninstall_scope_change,
                            style="Card.TCheckbutton").grid(row=index // 2, column=index % 2, sticky="w", padx=(0, 18), pady=2)

        detail_card = self._make_card(page, padx=14, pady=11)
        estimate_row = ttk.Frame(detail_card, style="Card.TFrame")
        estimate_row.pack(fill="x", pady=(0, 5))
        ttk.Label(estimate_row, text="预计释放空间", style="Card.Muted.TLabel").pack(side="left", padx=(0, 8))
        self.uninstall_estimate_var = tk.StringVar(value="计算中…")
        ttk.Label(estimate_row, textvariable=self.uninstall_estimate_var, style="Card.TLabel", font=self._ui_font(20, bold=True)).pack(side="left")
        self.uninstall_summary_var = tk.StringVar(value="预计释放空间：计算中…")
        self.uninstall_summary_note_var = tk.StringVar(value="按当前磁盘实际文件计算")
        ttk.Label(estimate_row, textvariable=self.uninstall_summary_note_var, style="Card.Muted.TLabel").pack(side="left", padx=(10, 0), pady=(5, 0))
        self.uninstall_progress_var = tk.StringVar(value="")
        self.uninstall_progress_label = tk.Label(estimate_row, textvariable=self.uninstall_progress_var, background=palette["bg"],
                                                foreground=palette["text_secondary"], font=self._ui_font(11))
        self.uninstall_progress_bar = ttk.Progressbar(estimate_row, mode="determinate", maximum=100,
                                                     style="Accent.Horizontal.TProgressbar", length=220)
        self.uninstall_progress_label.pack_forget()
        self.uninstall_progress_bar.pack_forget()
        ttk.Label(detail_card, text="将删除路径与操作（绝对路径）：", style="Card.TLabel").pack(anchor="w", pady=(2, 4))
        paths_frame = ttk.Frame(detail_card, style="Card.TFrame")
        paths_frame.pack(fill="both", expand=True)
        self.uninstall_paths_text = tk.Text(paths_frame, height=6, state="disabled", wrap="word", padx=8, pady=6)
        self._style_text(self.uninstall_paths_text, terminal=False, mono=True)
        paths_scroll = ttk.Scrollbar(paths_frame, orient="vertical", style="Terminal.Vertical.TScrollbar", command=self.uninstall_paths_text.yview)
        self.uninstall_paths_text.configure(yscrollcommand=paths_scroll.set)
        self.uninstall_paths_text.pack(side="left", fill="both", expand=True)
        paths_scroll.pack(side="right", fill="y")

        confirm_card = self._make_card(page, padx=12, pady=10, expand=False, fill="x")
        confirm_banner = tk.Frame(confirm_card, background=palette["danger_soft"], padx=12, pady=9)
        confirm_banner.pack(fill="x")
        self.delete_hint_var = tk.StringVar(value="当前为安全范围：点击“确认卸载”后会再弹窗确认。完整卸载需输入 DELETE。")
        tk.Label(confirm_banner, textvariable=self.delete_hint_var, background=palette["danger_soft"], foreground=palette["danger"],
                 font=self._ui_font(11), wraplength=800, justify="left", anchor="w").pack(fill="x", anchor="w")
        confirm_row = tk.Frame(confirm_banner, background=palette["danger_soft"])
        confirm_row.pack(fill="x", pady=(8, 0))
        tk.Label(confirm_row, text="请输入 DELETE 确认：", background=palette["danger_soft"], foreground=palette["text"],
                 font=self._ui_font(11)).pack(side="left")
        self.var_delete_confirm = tk.StringVar(value="")
        self.delete_confirm_entry = ttk.Entry(confirm_row, textvariable=self.var_delete_confirm, width=20)
        self.delete_confirm_entry.pack(side="left", padx=(8, 12))
        self._make_button(confirm_row, "取消 / 恢复默认安全范围", "Secondary.TButton", self.on_uninstall_cancel).pack(side="left", padx=(0, 8))
        self.btn_uninstall_confirm = self._make_button(confirm_row, "确认卸载", "Danger.TButton", self.on_uninstall_confirm)
        self.btn_uninstall_confirm.pack(side="left")

    # ---- 配置与公共 UI 辅助 -----------------------------------------------

    def _machine_memory_gib(self) -> Optional[float]:
        """读取本机物理内存（GiB）；非 macOS 或读取失败时返回 None。"""
        if sys.platform != "darwin":
            return None
        try:
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 stdin=subprocess.DEVNULL, text=True, timeout=5)
            value = (out.stdout or "").strip()
            if value.isdigit():
                return int(value) / float(1024 ** 3)
        except Exception:
            pass
        try:
            import psutil

            return psutil.virtual_memory().total / float(1024 ** 3)
        except Exception:
            return None

    @staticmethod
    def _recommended_budget(total_gib: float) -> Optional[float]:
        """与桥接脚本一致的推荐预算：min(16, 总内存 - 6)，并保证 > 5 且 <= 总内存 - 4。"""
        upper = total_gib - 4.0
        budget = min(16.0, total_gib - 6.0)
        if budget > 5.0 and budget <= upper:
            return budget
        if upper > 5.0:
            return upper
        return None

    @staticmethod
    def _budget_reference_table() -> str:
        """不同内存机器的推荐区间表。"""
        rows = []
        for total in (8, 16, 32, 64):
            recommended = GuiApp._recommended_budget(float(total))
            upper = total - 4
            if recommended is None:
                rows.append(f"{total}GB：内存不足，不建议在本机运行")
            else:
                rows.append(f"{total}GB：推荐 {recommended:g}（上限 {upper}）")
        return "；".join(rows)

    def _refresh_memory_budget_hint(self) -> None:
        label = getattr(self, "memory_budget_hint", None)
        if label is None:
            return
        total = self._machine_memory_gib()
        current = self.var_memory_budget.get().strip() if hasattr(self, "var_memory_budget") else ""
        if total is None:
            text = "非 macOS 或无法读取内存信息；留空表示自动计算。"
        else:
            recommended = self._recommended_budget(total)
            if current:
                try:
                    value = float(current)
                except ValueError:
                    value = 0.0
                upper = total - 4.0
                if value > 0 and value <= upper and value > 5.0:
                    text = f"本机 {total:.0f}GB，推荐 {recommended:g}（上限 {upper:g}）；当前 {value:g}"
                else:
                    text = f"本机 {total:.0f}GB，推荐 {recommended:g}（上限 {upper:g}）；当前值无效或超限"
            else:
                text = f"本机 {total:.0f}GB，推荐 {recommended:g}（上限 {total - 4:g}）；留空 = 自动"
        label.configure(text=text)

    def on_memory_budget_changed(self) -> None:
        self._refresh_memory_budget_hint()

    def on_reset_memory_budget(self) -> None:
        self.var_memory_budget.set("")
        self._refresh_memory_budget_hint()
        self.logger.log("内存预算已恢复为自动计算（尚未保存；重启桥接后生效）。", "INFO")

    def _apply_config_to_widgets(self) -> None:
        cfg = self.config
        self.var_use_mirrors.set(bool(cfg.get("use_domestic_mirrors", True)))
        self.var_fallback.set(bool(cfg.get("fallback_to_official", True)))
        self.var_pypi.set(str(cfg.get("pypi_index_url", "")))
        self.var_hf.set(str(cfg.get("hf_endpoint", "")))
        saved_gh = str(cfg.get("github_mirror_prefix", "") or "").strip().rstrip("/") + "/"
        if not saved_gh or saved_gh == "/" or saved_gh == GITHUB_MIRROR_DEFAULT.rstrip("/") + "/":
            # 默认 ghfast 只作为“自动”的一个候选，不再作为表单里硬绑定的默认值。
            saved_gh = ""
        preset_values = [p.rstrip("/") + "/" for p in GITHUB_PRESET_MIRRORS]
        if hasattr(self, "var_gh_mode"):
            if not saved_gh:
                self.var_gh_mode.set("自动")
                self.var_gh_custom.set("")
            elif saved_gh in preset_values:
                self.var_gh_mode.set(next(p for p in GITHUB_PRESET_MIRRORS if p.rstrip("/") + "/" == saved_gh))
            else:
                self.var_gh_mode.set("自定义")
                self.var_gh_custom.set(saved_gh)
            self._sync_github_prefix_from_form()
        else:
            self.var_gh.set(saved_gh)
        self.var_brew.set(str(cfg.get("brew_git_remote", "")))
        self.var_core.set(str(cfg.get("brew_core_remote", "")))
        self.var_uvpy.set(str(cfg.get("uv_python_mirror", "")))
        self.var_bridge_host.set(str(cfg.get("bridge_host", "0.0.0.0")))
        self.var_bridge_port.set(str(cfg.get("bridge_port", 8765)))
        self.var_bridge_token.set(str(cfg.get("bridge_token", "")))
        if hasattr(self, "var_require_ac"):
            self.var_require_ac.set(bool(cfg.get("require_ac", True)))
        if hasattr(self, "var_memory_budget"):
            value = cfg.get("memory_budget_gib", None)
            self.var_memory_budget.set("" if value in (None, "") else str(value))
            self._refresh_memory_budget_hint()
        if hasattr(self, "var_pressure_level"):
            try:
                level = int(cfg.get("max_pressure_level", 1))
            except Exception:
                level = 1
            self.var_pressure_level.set(str(level if level in (1, 2, 4) else 1))
        self.cli_path_var.set("CLI 输出：" + str(config_path(cfg, "cli_output_dir")))
        self.bridge_jobs_path_var.set("桥接任务输出：" + str(config_path(cfg, "bridge_jobs_dir") / "*" / "output"))
        self.bridge_local_url_var.set("本机健康检查：" + self.bridge.local_health_url(cfg))
        lan = self.bridge.lan_health_url(cfg)
        self.bridge_lan_url_var.set("局域网健康检查：" + (lan if lan else "（当前仅监听回环地址，局域网不可达）"))

    def _enqueue_log(self, block: str) -> None:
        self._queue.put(("log", block))

    def _post(self, event: Tuple[str, Any]) -> None:
        self._queue.put(event)

    def _post_manager_progress(self, phase: str, percent: float, detail: str = "") -> None:
        self._post(("progress", (str(phase), float(percent), str(detail))))

    def _apply_manager_progress(self, phase: str, percent: float, detail: str) -> None:
        self._progress_active = True
        self._progress_kind = "uninstall" if (self._ops_name == "卸载" or "卸载" in phase) else "install"
        label = f"{phase} · {percent:.0f}%"
        if detail:
            label += f" · {detail[:90]}"
        if hasattr(self, "header_progress_var"):
            self.header_progress_var.set(f"{phase} · {percent:.0f}%" + (f" · {detail[:44]}" if detail else ""))
            self.header_progress_bar.configure(value=percent)
            if not self.header_progress_label.winfo_manager():
                self.header_progress_label.pack(fill="x", pady=(4, 0))
                self.header_progress_bar.pack(fill="x", pady=(2, 0))
        if self._progress_kind == "uninstall":
            self.uninstall_progress_var.set(label)
            self.uninstall_progress_bar.configure(value=percent)
            if not self.uninstall_progress_label.winfo_manager():
                self.uninstall_progress_label.pack(side="right", padx=(12, 0))
                self.uninstall_progress_bar.pack(side="right", padx=(4, 0))
            self.uninstall_summary_note_var.set(label)
        else:
            self.deps_progress_var.set(label)
            self.deps_progress_bar.configure(value=percent)
            if not self.deps_progress_label.winfo_manager():
                self.deps_progress_label.pack(side="right", padx=(12, 0))
                self.deps_progress_bar.pack(side="right", padx=(4, 0))
            self._set_pill_tone(self.deps_summary_pill, "accent")

    def _clear_manager_progress(self) -> None:
        self._progress_active = False
        self._progress_kind = ""
        for label, bar in ((getattr(self, "header_progress_label", None), getattr(self, "header_progress_bar", None)),
                            (getattr(self, "deps_progress_label", None), getattr(self, "deps_progress_bar", None)),
                            (getattr(self, "uninstall_progress_label", None), getattr(self, "uninstall_progress_bar", None))):
            try:
                if label is not None and label.winfo_manager():
                    label.pack_forget()
                if bar is not None and bar.winfo_manager():
                    bar.pack_forget()
            except Exception:
                pass
        try:
            if hasattr(self, "deps_progress_var"):
                self.deps_progress_var.set("")
            if hasattr(self, "uninstall_progress_var"):
                self.uninstall_progress_var.set("")
            if hasattr(self, "header_progress_var"):
                self.header_progress_var.set("")
        except Exception:
            pass

    def _drain_queue(self) -> None:
        if self._closed:
            return
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "log":
                    self._handle_log(payload)
                elif kind == "progress":
                    self._apply_manager_progress(*payload)
                elif kind == "call":
                    fn, args, kwargs = payload
                    try:
                        fn(*args, **kwargs)
                    except Exception:
                        self.logger.log("界面回调异常：" + traceback.format_exc().rstrip(), "ERR")
        except queue.Empty:
            pass
        if not self._closed:
            self.root.after(80, self._drain_queue)

    def _log_tag_for_line(self, line: str) -> str:
        match = re.search(r"\]\s*\[([A-Z]+)\]", line)
        if match:
            level = match.group(1)
            if level in ("CMD", "ENV", "OK", "WARN", "ERR", "STDERR", "STDOUT"):
                return level
        return "DEFAULT"

    def _on_log_scroll(self, first: str, last: str) -> None:
        """记录用户是否在日志底部；只有跟到底部时才自动追加滚动，避免上方阅读被打断。"""
        try:
            self._log_follow = float(last) >= 0.995
        except Exception:
            self._log_follow = True
        if hasattr(self, "log_scroll"):
            try:
                self.log_scroll.set(first, last)
            except Exception:
                pass

    def _scroll_log_to_bottom(self) -> None:
        if not hasattr(self, "log_text"):
            return
        try:
            self.log_text.yview_moveto(1.0)
            self.log_text.update_idletasks()
            self.log_text.yview_moveto(1.0)
            self._log_follow = True
        except Exception:
            pass

    def _append_log_widget(self, text: str) -> None:
        if not hasattr(self, "log_text"):
            return
        try:
            self.log_text.configure(state="normal")
            for raw_line in str(text).splitlines(keepends=True):
                line = raw_line.rstrip("\r\n")
                self.log_text.insert("end", line + "\n", self._log_tag_for_line(line))
            self.log_text.configure(state="disabled")
            if self.var_log_autoscroll.get() and self._log_follow:
                self._scroll_log_to_bottom()
        except Exception:
            pass

    def _handle_log(self, block: str) -> None:
        pattern = self.var_log_filter.get().strip() if hasattr(self, "var_log_filter") else ""
        for line in str(block).splitlines():
            self._log_buffer.append(line)
            if not pattern or pattern.lower() in line.lower():
                self._append_log_widget(line + "\n")

    def _rebuild_log_view(self) -> None:
        pattern = self.var_log_filter.get().strip().lower()
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            for line in self._log_buffer:
                if not pattern or pattern in line.lower():
                    self.log_text.insert("end", line + "\n", self._log_tag_for_line(line))
            self.log_text.configure(state="disabled")
            if self.var_log_autoscroll.get() and self._log_follow:
                self._scroll_log_to_bottom()
        except Exception:
            pass

    def _set_enabled(self, widget: Any, enabled: bool) -> None:
        try:
            widget.state(["!disabled"] if enabled else ["disabled"])
        except Exception:
            pass

    def _copy_to_clipboard(self, text: str) -> bool:
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(text)
            self.root.update_idletasks()
            self.logger.log(f"已复制到剪贴板：{text}", "INFO")
            return True
        except Exception as exc:
            self.logger.log(f"复制失败：{exc!r}", "ERR")
            return False

    def _open_path(self, path: Path, reveal: bool = False) -> None:
        if sys.platform != "darwin":
            self.logger.log("打开 Finder 只在 macOS 上可用。", "ERR")
            return
        try:
            if path.is_dir():
                self.output.open_system(path)
            elif path.exists():
                if reveal:
                    subprocess.Popen(["open", "-R", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                else:
                    self.output.open_system(path)
            else:
                self.logger.log(f"路径不存在：{path}", "ERR")
        except Exception as exc:
            self.logger.log(f"打开路径失败：{path}：{exc!r}", "ERR")

    def _show_text_dialog(self, title: str, text: str, width: int = 900, height: int = 560) -> None:
        palette = self.palette
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry(f"{width}x{height}")
        win.configure(background=palette["bg"])
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        widget = tk.Text(frame, wrap="word", padx=12, pady=10)
        self._style_text(widget, terminal=True, mono=True)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=widget.yview)
        widget.configure(yscrollcommand=scroll.set)
        widget.insert("1.0", text)
        widget.configure(state="disabled")
        widget.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        bottom = ttk.Frame(win, padding=(14, 0, 14, 14))
        bottom.pack(fill="x")
        ttk.Button(bottom, text="关闭", style="Secondary.TButton", command=win.destroy).pack(side="right")

    def _begin_op(self, name: str) -> bool:
        if self._ops_busy:
            messagebox.showinfo("操作进行中", f"当前正在执行“{self._ops_name}”，请等待其完成。", parent=self.root)
            return False
        self._ops_busy = True
        self._ops_name = name
        self._refresh_busy_controls()
        return True

    def _end_op(self) -> None:
        self._ops_busy = False
        self._ops_name = ""
        self._refresh_busy_controls()

    def _refresh_busy_controls(self) -> None:
        self._refresh_dep_action_states()
        self._refresh_gen_controls()
        self._refresh_output_actions()
        busy = self._ops_busy
        for widget in (getattr(self, "btn_overview_check", None), getattr(self, "btn_uninstall_confirm", None)):
            if widget is not None:
                self._set_enabled(widget, not busy)
        self._refresh_install_buttons()
        self._refresh_bridge_buttons()

    def _refresh_install_buttons(self) -> None:
        """安装按钮是明确的单一状态机：空闲 → 安装中(停止) → 停止中(锁定) → 空闲。"""
        buttons = [getattr(self, "btn_install_all", None), getattr(self, "btn_overview_install_all", None)]
        if self._install_stopping:
            text, style, enabled = "停止中…", "Danger.TButton", False
        elif self._install_running:
            text, style, enabled = "停止", "Danger.TButton", True
        else:
            text, style, enabled = "一键安装全部", "Primary.TButton", not self._ops_busy
        for widget in buttons:
            if widget is None:
                continue
            try:
                widget.configure(text=text, style=style)
            except Exception:
                pass
            self._set_enabled(widget, enabled)

    # ---- 主循环节拍 -------------------------------------------------------

    def _start_initial_tasks(self) -> None:
        if self._closed:
            return
        self.on_check_env()
        self.on_refresh_outputs()
        self._schedule_uninstall_plan(10)
        self._refresh_bridge_log_text()

    def _tick(self) -> None:
        if self._closed:
            return
        self._tick_count += 1
        try:
            self._refresh_bridge_view()
            running = self._bridge_was_running
            if running:
                self._refresh_bridge_log_text()
                active = self._generation_active or any(j.get("status") in ACTIVE_JOB_STATUSES for j in self._recent_jobs.values())
                if not self._poll_inflight and (active or self._tick_count % 4 == 0):
                    self._start_poll(auto=True)
            elif not self._ops_busy:
                self.poll_status_var.set("桥接轮询：等待桥接运行")
        except Exception:
            self.logger.log("周期刷新异常：" + traceback.format_exc().rstrip(), "ERR")
        try:
            self.root.after(1000, self._tick)
        except Exception:
            pass

    def on_close(self) -> None:
        busy = self._ops_busy
        if busy:
            ok = messagebox.askyesno(
                "退出确认",
                f"后台操作“{self._ops_name}”仍在进行。退出界面会中断跟踪，HTTP 桥接不会被自动停止。\n确定退出？",
                parent=self.root,
            )
            if not ok:
                return
        try:
            running = self.bridge.is_running()
            self.logger.log("GUI 退出；HTTP 桥接保持运行，可由下次启动的管理器或手动停止。" if running else "GUI 退出。", "INFO")
        except Exception:
            pass
        self._closed = True
        try:
            self.runner.shutdown()
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass
        if busy:
            os._exit(0)

    # ---- 状态展示 ---------------------------------------------------------

    def _update_header(self) -> None:
        palette = self.palette
        required_ok = sum(1 for dep_id in REQUIRED_DEP_IDS if self.dep.get(dep_id).status == "installed")
        if required_ok == len(REQUIRED_DEP_IDS):
            env_state = "已安装"
            env_tone = "success"
        elif required_ok == 0:
            env_state = "未安装"
            env_tone = "neutral"
        else:
            env_state = f"部分安装（{required_ok}/{len(REQUIRED_DEP_IDS)}）"
            env_tone = "warning"
        self.env_summary_var.set(f"环境：{env_state}")
        if hasattr(self, "env_pill"):
            self._set_pill_tone(self.env_pill, env_tone)
        st = self.bridge.status()
        if st.get("running"):
            self.bridge_summary_var.set(f"桥接：运行中（PID {st.get('pid')}）")
            bridge_tone = "success"
            self.sidebar_bridge_var.set(f"桥接在线 · PID {st.get('pid')}")
            self.sidebar_bridge_dot.configure(foreground=palette["success_bright"])
        elif st.get("state") == "exited":
            self.bridge_summary_var.set(f"桥接：已停止（进程退出码 {st.get('returncode')}）")
            bridge_tone = "danger"
            self.sidebar_bridge_var.set("桥接已停止（异常退出）")
            self.sidebar_bridge_dot.configure(foreground=palette["danger_bright"])
        else:
            self.bridge_summary_var.set("桥接：已停止")
            bridge_tone = "neutral"
            self.sidebar_bridge_var.set("桥接已停止")
            self.sidebar_bridge_dot.configure(foreground=palette["terminal_muted"])
        if hasattr(self, "bridge_pill"):
            self._set_pill_tone(self.bridge_pill, bridge_tone)

    def _update_overview(self) -> None:
        dep = self.dep
        mac_display = "未在 macOS 运行"
        warnings: List[str] = []
        if sys.platform == "darwin":
            mac_ver = platform.mac_ver()[0] or "未知版本"
            mac_display = f"macOS {mac_ver}"
            try:
                parts = tuple(int(x) for x in mac_ver.split(".")[:2])
                if parts < (14, 2):
                    warnings.append("macOS 版本低于 14.2：mlx-Yue 官方要求 macOS 14.2+（M5 还需更高版本），可继续但可能无法运行。")
            except Exception:
                pass
        arch = platform.machine()
        if sys.platform == "darwin" and arch != "arm64":
            warnings.append("当前运行界面的 Python 为 x86_64（Rosetta）。安装类操作已禁用，请用原生 arm64 Python 重新启动。")
        self.kpi_env_var.set(f"{mac_display} · {arch}")
        self.kpi_python_var.set(f"界面 Python {platform.python_version()} · {sys.executable}")
        required_ok = sum(1 for dep_id in REQUIRED_DEP_IDS if dep.get(dep_id).status == "installed")
        total_required = len(REQUIRED_DEP_IDS)
        self.ready_count_var.set(f"{required_ok} / {total_required} 必需项就绪")
        self.ready_progress.configure(value=(required_ok / total_required) * 100.0)
        ffmpeg = dep.get("ffmpeg")
        mirror_on = bool(self.config.get("use_domestic_mirrors", True))
        fallback = bool(self.config.get("fallback_to_official", True))
        mirror_brief = ("国内镜像开启 · 自动回退官方" if fallback else "国内镜像开启 · 不自动回退") if mirror_on else "国内镜像关闭 · 使用官方源"
        self.ready_breakdown_var.set(f"可选 ffmpeg：{'已安装' if ffmpeg.status == 'installed' else '未安装'} · {mirror_brief}")
        project = config_path(self.config, "project_dir")
        model_dir = config_path(self.config, "model_dir")
        cli_out = config_path(self.config, "cli_output_dir")
        jobs_dir = config_path(self.config, "bridge_jobs_dir")
        self.kpi_project_var.set(f"项目  {project}")
        self.kpi_model_var.set(f"模型  {model_dir}")
        self.kpi_cli_var.set(f"输出  {cli_out}\n桥接任务  {jobs_dir / '*' / 'output'}")
        self.overview_var.set(f"{mac_display} · {arch} · {required_ok}/{total_required} 必需项就绪 · {mirror_brief}")
        if warnings:
            self.overview_warning_var.set("⚠ " + "　⚠ ".join(warnings))
            if not self._overview_warning_visible:
                self.overview_warning_label.pack(fill="x", padx=6, pady=(10, 0), after=self.overview_cards)
                self._overview_warning_visible = True
        else:
            self.overview_warning_var.set("")
            if self._overview_warning_visible:
                self.overview_warning_label.pack_forget()
                self._overview_warning_visible = False

    # ---- 依赖页事件 -------------------------------------------------------

    def on_check_env(self) -> None:
        if self._refresh_pending:
            return
        if self._ops_busy:
            self.logger.log(f"当前正在执行“{self._ops_name}”，稍后再检查环境。", "WARN")
            return
        self._refresh_pending = True
        self.logger.log("开始检查 10 项依赖状态、路径、版本与占用空间……", "INFO")
        self.runner.submit(self.dep.refresh_all, on_done=self._on_deps_refreshed, on_error=self._on_deps_refresh_error)

    def _on_deps_refreshed(self, deps: List[Dependency]) -> None:
        self._refresh_pending = False
        del deps
        self._refresh_dep_tree()
        self._update_header()
        self._update_overview()
        self._refresh_busy_controls()
        self._schedule_uninstall_plan(150)

    def _on_deps_refresh_error(self, exc: BaseException) -> None:
        self._refresh_pending = False
        messagebox.showerror("检查环境失败", str(exc), parent=self.root)

    def _dep_status_text(self, dep: Dependency) -> str:
        suffix = "（可选）" if dep.optional else ""
        if dep.status == "installed":
            return "✅ 已安装" + suffix
        if dep.status == "working":
            return "⏳ 处理中"
        if dep.status == "failed":
            return "❌ 失败"
        return "⬜ 未安装" + suffix

    def _refresh_dep_tree(self) -> None:
        if not hasattr(self, "deps_tree"):
            return
        for dep in self.deps_or_none():
            size_text = format_size(dep.size_bytes) if dep.status == "installed" or dep.size_bytes else "—"
            values = (self._dep_status_text(dep), dep.name, dep.path or "—", dep.version or "—", size_text, dep.note or "")
            if dep.status == "installed":
                tag = "installed"
            elif dep.status == "failed":
                tag = "failed"
            elif dep.status == "working":
                tag = "working"
            elif dep.optional:
                tag = "optional"
            else:
                tag = "missing"
            if self.deps_tree.exists(dep.id):
                self.deps_tree.item(dep.id, values=values, tags=(tag,))
            else:
                self.deps_tree.insert("", "end", iid=dep.id, values=values, tags=(tag,))
        required_ok = sum(1 for dep_id in REQUIRED_DEP_IDS if self.dep.get(dep_id).status == "installed")
        ffmpeg_ok = self.dep.get("ffmpeg").status == "installed"
        if hasattr(self, "deps_summary_var"):
            self.deps_summary_var.set(f"必需项 {required_ok}/{len(REQUIRED_DEP_IDS)} 已就绪 · 可选 ffmpeg {'已安装' if ffmpeg_ok else '未安装'}")
            tone = "success" if required_ok == len(REQUIRED_DEP_IDS) else ("warning" if required_ok else "neutral")
            self._set_pill_tone(self.deps_summary_pill, tone)
        self._refresh_dep_action_states()

    def deps_or_none(self) -> List[Dependency]:
        return self.dep.deps

    def _selected_dep_id(self) -> Optional[str]:
        selection = self.deps_tree.selection() if hasattr(self, "deps_tree") else ()
        return selection[0] if selection else None

    def _on_dep_selected(self, _event: Any = None) -> None:
        self._refresh_dep_action_states()

    def _refresh_dep_action_states(self) -> None:
        if not hasattr(self, "btn_dep_install"):
            return
        dep_id = self._selected_dep_id()
        if dep_id is None:
            self.dep_selection_var.set("请选择一个依赖项查看可用操作。")
            for btn in (self.btn_dep_install, self.btn_dep_remove, self.btn_dep_open, self.btn_dep_guide):
                self._set_enabled(btn, False)
            return
        dep = self.dep.get(dep_id)
        self.dep_selection_var.set(f"当前选择：{dep.order}. {dep.name}")
        busy = self._ops_busy
        self.btn_dep_install.configure(text=dep.install_label)
        can_install = dep.can_install and dep.status != "installed" and not busy
        self._set_enabled(self.btn_dep_install, can_install)
        self.btn_dep_remove.configure(text=dep.remove_label or "不可卸载")
        can_remove = dep.can_remove and dep.status == "installed" and not busy
        self._set_enabled(self.btn_dep_remove, can_remove)
        self._set_enabled(self.btn_dep_open, dep.can_open and dep.status == "installed" and bool(dep.path) and not busy)
        self._set_enabled(self.btn_dep_guide, not busy)

    def on_install_all(self) -> None:
        if self._install_stopping:
            return
        if self._install_running:
            self.on_stop_install()
            return
        if not self._begin_op("一键安装全部"):
            return
        self._install_running = True
        self._install_stopping = False
        self._refresh_install_buttons()
        include_ffmpeg = bool(self.var_install_ffmpeg.get())
        self.logger.log(f"一键安装全部已提交（包含可选 ffmpeg：{'是' if include_ffmpeg else '否'}）。", "INFO")
        self._apply_manager_progress("准备开始", 0.0, "正在准备一键安装")
        self.runner.submit(self.dep.install_all, include_ffmpeg, on_done=self._on_install_all_done,
                           on_error=self._on_install_all_error, task_kind="install_all")

    def on_stop_install(self) -> None:
        if not self._install_running or self._install_stopping:
            return
        self._install_stopping = True
        self._refresh_install_buttons()
        self.logger.log("用户点击“停止”：正在终止当前命令并阻止后续步骤。", "WARN")
        self.runner.stop_install_all()

    def _on_install_all_done(self, results: List[Tuple[str, str, bool]]) -> None:
        self._end_op()
        self._install_running = False
        self._install_stopping = False
        self._refresh_install_buttons()
        self._clear_manager_progress()
        self._refresh_dep_tree()
        self._update_header()
        self._update_overview()
        if not results:
            messagebox.showerror("无法开始安装", "仅支持原生 arm64 macOS，且需要可用环境。详情见日志。", parent=self.root)
            return
        failed = [name for _id, name, ok in results if not ok]
        ok_count = sum(1 for _id, _name, ok in results if ok)
        stopped = bool(getattr(self.runner, "stop_requested", False))
        if stopped:
            messagebox.showwarning("安装已停止", f"已停止后续安装步骤。\n已完成 {ok_count}/{len(results)} 项；未完成：{'、'.join(failed) if failed else '无'}。\n\n已下载/已安装的文件保持原样，可直接重新点击“一键安装全部”继续。", parent=self.root)
        elif failed:
            messagebox.showwarning("安装完成但有失败项", f"成功 {ok_count}/{len(results)} 项。\n未完成：{'、'.join(failed)}\n\n请查看日志中的原因与指引。", parent=self.root)
        else:
            messagebox.showinfo("安装完成", f"全部 {len(results)} 项操作成功（已安装项可能被跳过）。", parent=self.root)
        self._schedule_uninstall_plan(100)

    def _on_install_all_error(self, exc: BaseException) -> None:
        self._end_op()
        self._install_running = False
        self._install_stopping = False
        self._refresh_install_buttons()
        self._clear_manager_progress()
        messagebox.showerror("一键安装异常", str(exc), parent=self.root)

    def on_uninstall_all_shortcut(self) -> None:
        self.logger.log("已跳到卸载页并恢复默认安全范围（停止桥接、删除 .venv、删除桥接脚本）；请核对后再确认。", "INFO")
        self._show_page("uninstall")
        self._set_uninstall_defaults()
        self._on_uninstall_scope_change()

    def _dep_commands_text(self, dep: Dependency) -> str:
        return "\n".join([
            f"{dep.order}. {dep.name}" + ("（可选）" if dep.optional else ""),
            "",
            dep.desc,
            "",
            f"状态：{self._dep_status_text(dep)}",
            f"当前路径：{dep.path or '—'}",
            f"版本/标识：{dep.version or '—'}",
            f"占用空间：{format_size(dep.size_bytes) if dep.size_bytes else '—'}",
            f"备注：{dep.note or '—'}",
            "",
            "检查命令/依据：",
            f"    {dep.check_cmd}",
            "",
            "安装/获取命令（实际执行时会显示最终镜像 URL 与环境变量）：",
            f"    {dep.install_cmd}",
            "",
            "卸载/删除范围：",
            f"    {dep.uninstall_cmd or '—'}",
        ])

    def on_show_dep_commands(self) -> None:
        dep_id = self._selected_dep_id()
        if dep_id is None:
            text = "\n\n".join(self._dep_commands_text(dep) for dep in self.dep.deps)
            self._show_text_dialog("全部依赖命令", text, width=1000, height=680)
        else:
            self._show_text_dialog(f"{self.dep.get(dep_id).name} · 命令", self._dep_commands_text(self.dep.get(dep_id)))

    def on_dep_guide(self) -> None:
        dep_id = self._selected_dep_id()
        if dep_id is None:
            return
        self._show_text_dialog(f"{self.dep.get(dep_id).name} · 说明", self._dep_commands_text(self.dep.get(dep_id)))

    def on_dep_open(self) -> None:
        dep_id = self._selected_dep_id()
        if dep_id is None:
            return
        dep = self.dep.get(dep_id)
        if not dep.path:
            return
        self._open_path(Path(dep.path), reveal=not Path(dep.path).is_dir())

    def on_dep_install(self) -> None:
        dep_id = self._selected_dep_id()
        if dep_id is None:
            return
        dep = self.dep.get(dep_id)
        if dep.status == "installed":
            return
        guide = self.dep.guide_for(dep_id)
        if guide is not None:
            self.logger.log(guide, "INFO")
            messagebox.showinfo(dep.install_label + "指引", guide, parent=self.root)
            return
        if dep.optional and dep_id == "ffmpeg":
            if not messagebox.askyesno("安装可选组件", "ffmpeg 是可选的 Homebrew 组件，安装可能耗时并占用额外磁盘。\n仍要执行 brew install ffmpeg 吗？", parent=self.root):
                return
        elif dep_id in ("repo", "venv"):
            if not messagebox.askyesno("确认操作", f"即将执行：{dep.install_label} {dep.name}\n目标：{dep.path or config_path(self.config, 'project_dir')}\n\n继续？", parent=self.root):
                return
        if not self._begin_op(f"{dep.install_label} {dep.name}"):
            return
        self.logger.log(f"开始单项操作：{dep.install_label} {dep.name}", "INFO")
        self.runner.submit(self.dep.install_dep, dep_id, on_done=lambda ok, d=dep_id: self._on_dep_action_done(d, bool(ok)),
                           on_error=lambda exc, d=dep_id: self._on_dep_action_error(d, exc))

    def _on_dep_action_done(self, dep_id: str, ok: bool) -> None:
        self._end_op()
        dep = self.dep.get(dep_id)
        self._refresh_dep_tree()
        self._update_header()
        self._update_overview()
        self._schedule_uninstall_plan(120)
        if dep_id == "repo" and ok:
            self.on_refresh_outputs()
        if ok:
            messagebox.showinfo("操作完成", f"{dep.name}：{dep.install_label}成功。", parent=self.root)
        else:
            guide = self.dep.guide_for(dep_id)
            if guide and dep.status != "installed":
                messagebox.showwarning("需要手动处理", f"{dep.name} 未自动安装。\n\n{guide}\n\n详细输出见日志。", parent=self.root)
            else:
                messagebox.showwarning("操作未完成", f"{dep.name} 的{dep.install_label}未成功。\n\n原因：{dep.note or '请查看日志中的命令输出与退出码。'}", parent=self.root)

    def _on_dep_action_error(self, dep_id: str, exc: BaseException) -> None:
        self._end_op()
        messagebox.showerror("操作异常", f"{self.dep.get(dep_id).name}：{exc}", parent=self.root)

    def on_dep_remove(self) -> None:
        dep_id = self._selected_dep_id()
        if dep_id is None:
            return
        dep = self.dep.get(dep_id)
        if not dep.can_remove:
            messagebox.showinfo("不支持自动卸载", "本程序不会自动卸载 git / Xcode Command Line Tools。", parent=self.root)
            return
        if dep.status != "installed":
            return
        if self.bridge.is_running():
            messagebox.showwarning("请先停止桥接", "HTTP 桥接正在运行，可能正在使用项目文件或模型。\n请先到“HTTP 桥接”页停止桥接，再移除依赖项。", parent=self.root)
            return
        if not self._confirm_dep_remove(dep):
            return
        if not self._begin_op(f"移除 {dep.name}"):
            return
        self.logger.log(f"用户已确认，开始单项移除：{dep.name}", "INFO")
        self.runner.submit(self.uninstall.remove_dep, dep_id, on_done=lambda result, d=dep_id: self._on_dep_removed(d, result),
                           on_error=lambda exc, d=dep_id: self._on_dep_action_error(d, exc))

    def _confirm_dep_remove(self, dep: Dependency) -> bool:
        dep_id = dep.id
        if dep_id == "repo":
            project = config_path(self.config, "project_dir")
            text = simpledialog.askstring(
                "完整卸载确认（输入 DELETE）",
                f"将永久删除整个项目目录：\n{project}\n\n"
                "范围包括仓库、.venv、models、输出、桥接任务以及本管理器的配置/状态/日志（.yue2_mac_manager）。\n"
                "此操作不可撤销，且会让管理器回到初始默认值。\n\n请输入大写 DELETE 确认：",
                parent=self.root,
            )
            if text is None:
                return False
            if text.strip() != "DELETE":
                messagebox.showwarning("已取消", "输入不是大写 DELETE，未执行删除。", parent=self.root)
                return False
            return True
        if dep_id == "uv":
            return messagebox.askyesno(
                "确认卸载 uv",
                f"将删除：\n{self.store.home / '.local' / 'bin' / 'uv'}\n{self.store.home / '.local' / 'bin' / 'uvx'}\n\n"
                "uv 可能被其他项目使用，删除后它们可能无法继续使用。此操作不可撤销，继续？",
                parent=self.root, icon="warning",
            )
        if dep_id == "python312":
            return messagebox.askyesno(
                "确认卸载 Python 3.12",
                f"将执行：uv python uninstall 3.12\n当前路径：{dep.path}\n\n"
                "uv 管理的 Python 3.12 可能被其他虚拟环境共享，卸载可能影响其他项目，不建议在共享环境执行。\n此操作不可撤销，继续？",
                parent=self.root, icon="warning",
            )
        target = dep.path
        if dep_id == "ar8bit":
            target = str(config_path(self.config, "model_dir") / "ar-8bit.safetensors")
        elif dep_id == "nar_bf16":
            target = str(config_path(self.config, "model_dir") / "nar-bf16.safetensors")
        elif dep_id == "vae":
            target = str(config_path(self.config, "vae_dir"))
        elif dep_id == "venv":
            target = str(config_path(self.config, "project_dir") / ".venv")
        elif dep_id == "bridge_script":
            target = str(config_path(self.config, "project_dir") / "mlx_yue_http_server.py")
        extra = ""
        if dep_id in ("venv", "bridge_script"):
            extra = "\n如桥接依赖此文件，删除后将无法启动，直到重新安装。"
        if dep_id == "ffmpeg":
            extra = "\n将调用 Homebrew 卸载 ffmpeg；其他软件若依赖 ffmpeg 可能受影响。"
        return messagebox.askyesno(
            "确认删除",
            f"将永久删除：\n{target}\n\n操作：{dep.remove_label} {dep.name}\n此操作不可撤销。{extra}\n\n继续？",
            parent=self.root, icon="warning",
        )

    def _on_dep_removed(self, dep_id: str, result: Dict[str, Any]) -> None:
        self._end_op()
        ok = bool(result.get("ok"))
        if result.get("project_removed"):
            self._after_project_deleted(result.get("message", "项目目录已删除。"))
            messagebox.showinfo("项目目录已删除", "整个 mlx-Yue 项目目录已删除。\n本管理器的配置、状态与日志目录也随项目移除，界面已恢复初始默认值。", parent=self.root)
            return
        self._refresh_dep_tree()
        self._update_header()
        self._update_overview()
        self._schedule_uninstall_plan(120)
        if dep_id in ("venv", "ar8bit", "nar_bf16", "vae", "bridge_script", "outputs"):
            self.on_refresh_outputs()
        if ok:
            messagebox.showinfo("移除完成", str(result.get("message", "已移除。")), parent=self.root)
        else:
            messagebox.showwarning("移除未完成", str(result.get("message", "请查看日志。")), parent=self.root)

    # ---- 镜像页事件 -------------------------------------------------------

    def _collect_mirror_form(self) -> Dict[str, Any]:
        cfg = dict(self.config)
        cfg["use_domestic_mirrors"] = bool(self.var_use_mirrors.get())
        cfg["fallback_to_official"] = bool(self.var_fallback.get())
        cfg["pypi_index_url"] = self.var_pypi.get().strip()
        cfg["hf_endpoint"] = self.var_hf.get().strip()
        self._sync_github_prefix_from_form()
        cfg["github_mirror_prefix"] = self.var_gh.get().strip()
        cfg["brew_git_remote"] = self.var_brew.get().strip()
        cfg["brew_core_remote"] = self.var_core.get().strip()
        cfg["uv_python_mirror"] = self.var_uvpy.get().strip()
        return normalize_mirror_fields(cfg)

    def _make_mirror_from_form(self) -> MirrorConfig:
        return MirrorConfig.from_config(self._collect_mirror_form())

    def on_reset_pypi(self) -> None:
        self.var_pypi.set(PYPI_MIRROR_DEFAULT)
        self.probe_vars["pypi"].set("已重置为默认值（尚未保存）")

    def on_reset_hf(self) -> None:
        self.var_hf.set(HF_MIRROR_DEFAULT)
        self.probe_vars["hf"].set("已重置为默认值（尚未保存）")

    def _on_github_mode_change(self, initial: bool = False) -> None:
        if not hasattr(self, "gh_custom_entry"):
            return
        mode = self.var_gh_mode.get()
        if mode == "自定义":
            self.gh_custom_entry.configure(state="normal")
            if not initial:
                self.probe_vars["github"].set("自定义模式：请输入完整加速前缀（例如 example.com 的镜像地址）。")
        else:
            self.gh_custom_entry.configure(state="disabled")
            if not initial:
                self.probe_vars["github"].set("已切换为“%s”；保存后生效。" % mode)
        self._sync_github_prefix_from_form()

    def _sync_github_prefix_from_form(self) -> None:
        if not hasattr(self, "var_gh_mode"):
            return
        mode = self.var_gh_mode.get()
        if mode == "自动":
            self.var_gh.set("")
        elif mode == "自定义":
            self.var_gh.set(self.var_gh_custom.get().strip())
        else:
            self.var_gh.set(mode.rstrip("/") + "/")

    def on_reset_github(self) -> None:
        self.var_gh_mode.set("自动")
        self.var_gh_custom.set("")
        self._sync_github_prefix_from_form()
        self.probe_vars["github"].set("已重置为自动（尚未保存）；自动会尝试所有内置加速前缀并回退官方。")

    def on_reset_brew(self) -> None:
        self.var_brew.set(BREW_MIRROR_DEFAULT)
        self.var_core.set(CORE_MIRROR_DEFAULT)
        self.probe_vars["brew"].set("已重置为默认值（尚未保存）")

    def on_reset_uvpy(self) -> None:
        self.var_uvpy.set("")
        self.probe_vars["uv_python"].set("已清空：使用 uv 默认策略（尚未保存）")

    def on_save_mirrors(self) -> None:
        cfg = self._collect_mirror_form()
        errors = validate_mirror_fields(cfg)
        if errors:
            msg = "\n".join("• " + e for e in errors)
            self.logger.log("镜像设置保存失败：\n" + msg, "ERR")
            messagebox.showerror("设置无效", msg, parent=self.root)
            return
        self.config = cfg
        try:
            self.store.save_config(cfg)
        except OSError as exc:
            self.logger.log(f"保存配置失败：{exc!r}", "ERR")
            messagebox.showerror("保存失败", f"无法写入配置：{exc}", parent=self.root)
            return
        self._apply_config_to_widgets()
        self._update_header()
        self._update_overview()
        self.logger.log("镜像与网络设置已保存到 config.json。", "OK")
        messagebox.showinfo("已保存", "网络与镜像设置已保存，后续安装/下载命令将使用这些配置。", parent=self.root)

    def _format_probe_result(self, result: ProbeResult) -> str:
        return ("✅ 通畅：" if result.ok else "❌ 失败：") + result.detail + ("" if result.ok else "（可重试、修改地址或改用官方源）")

    def _start_probe(self, kind: str) -> None:
        if kind in self._probe_busy:
            return
        self._probe_busy.add(kind)
        mirror = self._make_mirror_from_form()
        self.probe_vars[kind].set("测试中……")
        self._set_probe_tone(kind, "pending")
        self.runner.submit(probe_mirror, kind, mirror, self.store.home,
                           on_done=lambda result, k=kind: self._on_probe_done(k, result),
                           on_error=lambda exc, k=kind: self._on_probe_error(k, exc))

    def _set_probe_tone(self, kind: str, tone: str) -> None:
        label = getattr(self, "probe_labels", {}).get(kind)
        if label is None:
            return
        palette = self.palette
        if tone == "ok":
            fg, style_name = palette["success"], "ResultOk.TLabel"
        elif tone == "err":
            fg, style_name = palette["danger"], "ResultErr.TLabel"
        else:
            fg, style_name = palette["muted"], "ResultPending.TLabel"
        try:
            if isinstance(label, tk.Label):
                label.configure(foreground=fg)
            else:
                label.configure(style=style_name)
        except Exception:
            pass

    def _on_probe_done(self, kind: str, result: ProbeResult) -> None:
        self._probe_busy.discard(kind)
        self.probe_vars[kind].set(self._format_probe_result(result))
        self._set_probe_tone(kind, "ok" if result.ok else "err")
        self.logger.log(f"镜像探测 {kind}：{self._format_probe_result(result)}", "INFO")

    def _on_probe_error(self, kind: str, exc: BaseException) -> None:
        self._probe_busy.discard(kind)
        self.probe_vars[kind].set(f"❌ 探测异常：{exc}")
        self._set_probe_tone(kind, "err")
        self.logger.log(f"镜像探测 {kind} 异常：{exc}", "ERR")

    def on_test_pypi(self) -> None:
        self._start_probe("pypi")

    def on_test_hf(self) -> None:
        self._start_probe("hf")

    def on_test_github(self) -> None:
        self._start_probe("github")

    def on_test_brew(self) -> None:
        self._start_probe("brew")

    def on_test_uvpy(self) -> None:
        self._start_probe("uv_python")

    def _probe_all_worker(self, mirror: MirrorConfig) -> Dict[str, ProbeResult]:
        kinds = ("pypi", "hf", "github", "brew", "uv_python")
        return {kind: probe_mirror(kind, mirror, self.store.home) for kind in kinds}

    def on_test_all_mirrors(self) -> None:
        self.probe_vars["all"].set("正在逐一检查全部镜像，请稍候……")
        self._set_probe_tone("all", "pending")
        mirror = self._make_mirror_from_form()
        self.runner.submit(self._probe_all_worker, mirror, on_done=self._on_all_probes_done,
                           on_error=lambda exc: self._on_probe_error("all", exc))

    def _on_all_probes_done(self, results: Dict[str, ProbeResult]) -> None:
        ok_count = 0
        for kind, result in results.items():
            if kind in self.probe_vars:
                self.probe_vars[kind].set(self._format_probe_result(result))
                self._set_probe_tone(kind, "ok" if result.ok else "err")
            if result.ok:
                ok_count += 1
        text = f"检查完成：{ok_count}/{len(results)} 项通畅。失败项可重试、换源或使用官方源。"
        self.probe_vars["all"].set(text)
        self._set_probe_tone("all", "ok" if ok_count == len(results) else "err")
        self.logger.log("全部镜像检查：" + text, "INFO")

    def on_show_effective_env(self) -> None:
        mirror = MirrorConfig.from_config(self._collect_mirror_form())
        domestic = mirror.managed_env_vars(False)
        official = mirror.managed_env_vars(True)
        lines = ["当前设置（表单值，保存后生效）计算出的托管环境变量：", ""]
        lines.append("【优先/国内模式】" + ("" if mirror.use_domestic_mirrors else "（未勾选国内源时与官方模式相同）"))
        for key in MANAGED_ENV_KEYS:
            if key in domestic:
                lines.append(f"  {key}={domestic[key]}")
        if "UV_PYTHON_INSTALL_MIRROR" not in domestic:
            lines.append("  UV_PYTHON_INSTALL_MIRROR=（未设置，使用 uv 默认策略）")
        lines.append("")
        lines.append("【失败回退 / 官方模式】" + ("" if mirror.fallback_to_official or not mirror.use_domestic_mirrors else "（当前未开启自动回退；仍可手动关闭国内源）"))
        for key in MANAGED_ENV_KEYS:
            if key in official:
                lines.append(f"  {key}={official[key]}")
        if "UV_PYTHON_INSTALL_MIRROR" not in official:
            lines.append("  UV_PYTHON_INSTALL_MIRROR=（不注入）")
        lines.extend(["", "说明：只列出受管理的网络变量，不会导出整个进程环境；Token 不属于镜像环境变量。"])
        text = "\n".join(lines)
        for line in text.splitlines():
            if line.strip():
                self.logger.log(line, "ENV")
        self._show_text_dialog("当前生效环境变量", text, width=1000, height=480)

    # ---- 桥接页事件 -------------------------------------------------------

    def _refresh_bridge_buttons(self) -> None:
        if not hasattr(self, "btn_bridge_start"):
            return
        running = bool(self.bridge.status().get("running"))
        busy = self._ops_busy
        self._set_enabled(self.btn_bridge_start, not busy and not running)
        self._set_enabled(self.btn_bridge_stop, not busy and running)
        self._set_enabled(self.btn_bridge_restart, not busy and running)

    def _update_bridge_view(self, status: Optional[Dict[str, Any]] = None) -> None:
        self._apply_bridge_status(status or self.bridge.status())

    def _refresh_bridge_view(self) -> None:
        if self._ops_busy and self._ops_name in ("启动桥接", "停止桥接", "重启桥接"):
            return
        st = self.bridge.status()
        running = bool(st.get("running"))
        was = self._bridge_was_running
        if was and not running:
            self.logger.log("检测到 HTTP 桥接进程已退出。", "WARN")
            self._mark_active_jobs_lost("桥接服务已退出或停止，任务状态无法继续跟踪。")
        self._bridge_was_running = running
        try:
            self.root.after(0, lambda: self._apply_bridge_status(st))
        except Exception:
            self._apply_bridge_status(st)

    def _apply_bridge_status(self, st: Dict[str, Any]) -> None:
        if st.get("running"):
            self.bridge_status_var.set(f"● 运行中（PID {st.get('pid')}）")
            tone = "success"
        elif st.get("state") == "exited":
            self.bridge_status_var.set(f"○ 已停止（进程意外退出，退出码 {st.get('returncode')}）")
            tone = "danger"
        else:
            self.bridge_status_var.set("○ 已停止")
            tone = "neutral"
        if hasattr(self, "bridge_status_pill"):
            self._set_pill_tone(self.bridge_status_pill, tone)
        self._refresh_bridge_buttons()
        self._update_header()
        cfg = self.config
        self.bridge_local_url_var.set("本机健康检查：" + self.bridge.local_health_url(cfg))
        lan = self.bridge.lan_health_url(cfg)
        self.bridge_lan_url_var.set("局域网健康检查：" + (lan if lan else "（当前仅监听回环地址，局域网不可达）"))

    def _refresh_bridge_log_text(self) -> None:
        if not hasattr(self, "bridge_log_text"):
            return
        try:
            stat = self.store.bridge_log_path.stat()
            sig = (int(stat.st_mtime_ns), int(stat.st_size))
        except OSError:
            sig = None
        if sig is not None and sig == self._bridge_log_sig:
            return
        self._bridge_log_sig = sig
        tail = self.bridge.tail_log(160) or "（暂无桥接日志）"
        try:
            self.bridge_log_text.configure(state="normal")
            self.bridge_log_text.delete("1.0", "end")
            self.bridge_log_text.insert("1.0", tail + "\n")
            self.bridge_log_text.see("end")
            self.bridge_log_text.configure(state="disabled")
        except Exception:
            pass

    def on_random_token(self) -> None:
        self.var_bridge_token.set(secrets.token_urlsafe(24))
        self.logger.log("已生成新的随机 Token（尚未保存；点击启动/重启桥接后生效）。", "INFO")

    def on_toggle_token(self) -> None:
        try:
            self.token_entry.configure(show="" if self.var_token_visible.get() else "•")
        except Exception:
            pass

    def _save_bridge_fields(self) -> bool:
        cfg = dict(self.config)
        cfg["bridge_host"] = self.var_bridge_host.get().strip()
        raw_port = self.var_bridge_port.get().strip()
        try:
            cfg["bridge_port"] = int(raw_port)
        except Exception:
            cfg["bridge_port"] = raw_port
            messagebox.showerror("设置无效", "端口必须是 1–65535 的整数。", parent=self.root)
            return False
        cfg["bridge_token"] = self.var_bridge_token.get()
        if hasattr(self, "var_require_ac"):
            cfg["require_ac"] = bool(self.var_require_ac.get())
        if hasattr(self, "var_pressure_level"):
            try:
                level = int(self.var_pressure_level.get().strip() or "1")
            except ValueError:
                messagebox.showerror("内存压力等级无效", "内存压力等级只能是 1、2 或 4。", parent=self.root)
                return False
            if level not in (1, 2, 4):
                messagebox.showerror("内存压力等级无效", "内存压力等级只能是 1（严格）、2（允许警告）或 4（允许严重）。", parent=self.root)
                return False
            cfg["max_pressure_level"] = level
        if hasattr(self, "var_memory_budget"):
            raw = self.var_memory_budget.get().strip()
            if raw:
                try:
                    budget = float(raw)
                except ValueError:
                    messagebox.showerror("内存预算无效", "内存预算必须是数字，例如 10；留空表示自动计算。", parent=self.root)
                    return False
                if budget <= 5:
                    messagebox.showerror("内存预算过小", "上游要求内存预算必须大于 5 GiB。", parent=self.root)
                    return False
                cfg["memory_budget_gib"] = budget
            else:
                cfg["memory_budget_gib"] = None
        errors = validate_bridge_fields(cfg)
        if errors:
            messagebox.showerror("设置无效", "\n".join("• " + e for e in errors), parent=self.root)
            return False
        self.config = cfg
        try:
            self.store.save_config(cfg)
        except OSError as exc:
            self.logger.log(f"保存桥接设置失败：{exc!r}", "ERR")
            messagebox.showerror("保存失败", f"无法写入配置：{exc}", parent=self.root)
            return False
        self.logger.set_secrets([str(cfg.get("bridge_token", "") or "")])
        self.logger.log("桥接设置已保存（Token 不写入日志）。", "OK")
        self._update_header()
        self._update_overview()
        return True

    def on_bridge_start(self) -> None:
        if not self._begin_op("启动桥接"):
            return
        if not self._save_bridge_fields():
            self._end_op()
            return
        self.bridge_status_var.set("◌ 正在启动并等待 /health……")
        self.logger.log("请求启动 HTTP 桥接。", "INFO")
        self.runner.submit(self.bridge.start, on_done=self._on_bridge_started, on_error=self._on_bridge_error)

    def _on_bridge_started(self, result: Dict[str, Any]) -> None:
        self._end_op()
        self._bridge_was_running = bool(self.bridge.status().get("running"))
        self._refresh_bridge_view()
        self._refresh_bridge_log_text()
        self._bridge_log_sig = None
        self._refresh_bridge_log_text()
        if not result.get("ok"):
            messagebox.showerror("启动失败", str(result.get("message", "请查看日志。")), parent=self.root)
        else:
            self.poll_status_var.set("桥接轮询：正常")

    def on_bridge_stop(self) -> None:
        if not self._begin_op("停止桥接"):
            return
        self.bridge_status_var.set("◌ 正在停止桥接……")
        self.logger.log("请求停止 HTTP 桥接。", "INFO")
        self.runner.submit(self.bridge.stop, on_done=self._on_bridge_stopped, on_error=self._on_bridge_error)

    def _on_bridge_stopped(self, result: Dict[str, Any]) -> None:
        self._end_op()
        self._bridge_was_running = False
        self._mark_active_jobs_lost("桥接服务已停止，任务状态无法继续跟踪。")
        self._refresh_bridge_view()
        self._refresh_bridge_log_text()
        if not result.get("ok"):
            messagebox.showerror("停止失败", str(result.get("message", "请查看日志。")), parent=self.root)

    def on_bridge_restart(self) -> None:
        if not self._begin_op("重启桥接"):
            return
        if not self._save_bridge_fields():
            self._end_op()
            return
        self.bridge_status_var.set("◌ 正在重启桥接……")
        self.logger.log("请求重启 HTTP 桥接。", "INFO")
        self.runner.submit(self.bridge.restart, on_done=self._on_bridge_restarted, on_error=self._on_bridge_error)

    def _on_bridge_restarted(self, result: Dict[str, Any]) -> None:
        self._end_op()
        self._bridge_was_running = bool(self.bridge.status().get("running"))
        self._bridge_log_sig = None
        self._refresh_bridge_view()
        self._refresh_bridge_log_text()
        if not result.get("ok"):
            messagebox.showerror("重启失败", str(result.get("message", "请查看日志。")), parent=self.root)
        else:
            self.poll_status_var.set("桥接轮询：正常")

    def _on_bridge_error(self, exc: BaseException) -> None:
        self._end_op()
        self.logger.log(f"桥接操作异常：{exc!r}", "ERR")
        self._refresh_bridge_view()
        messagebox.showerror("桥接操作异常", str(exc), parent=self.root)

    def on_copy_lan_url(self) -> None:
        base = self.bridge.lan_base_url(self.config)
        if not base:
            messagebox.showwarning("无局域网地址", "当前监听地址是回环地址（127.0.0.1/localhost），局域网其他电脑无法访问。\n请将监听地址设为 0.0.0.0 后启动或重启桥接。", parent=self.root)
            return
        self._copy_to_clipboard(base)

    def on_view_bridge_log(self) -> None:
        self._show_text_dialog("桥接最新日志（bridge.log）", self.bridge.tail_log(500) or "（暂无桥接日志）", width=1000, height=640)

    # ---- 生成测试页事件 ---------------------------------------------------

    def _mark_active_jobs_lost(self, reason: str) -> None:
        changed = False
        for job in self._recent_jobs.values():
            if job.get("status") in ACTIVE_JOB_STATUSES:
                job["status"] = "lost"
                job["error"] = reason
                changed = True
        self._generation_active = any(j.get("status") in ACTIVE_JOB_STATUSES for j in self._recent_jobs.values())
        if changed:
            self._refresh_jobs_tree()
            self._refresh_job_log()
            self._refresh_gen_controls()

    def _refresh_gen_controls(self) -> None:
        if not hasattr(self, "btn_gen_submit"):
            return
        running = bool(self.bridge.status().get("running"))
        busy = self._ops_busy
        # 提交按钮允许在桥接未运行时点击：点击后自动启动桥接再提交。
        self._set_enabled(self.btn_gen_submit, not busy and not self._generation_active and not self._submit_inflight and not self._download_inflight and not self._pending_generate_submit)
        self._set_enabled(self.btn_gen_refresh, running and not self._poll_inflight and not self._download_inflight)
        job = self._recent_jobs.get(self._selected_job_id or "")
        can_download = running and not busy and not self._download_inflight and job is not None and job.get("status") == "completed"
        self._set_enabled(self.btn_gen_download, bool(can_download))
        should_run = running and (self._generation_active or self._submit_inflight)
        if hasattr(self, "job_progress"):
            if should_run and not self._job_progress_running:
                self.job_progress.pack(side="right")
                self.job_progress.start(12)
                self._job_progress_running = True
            elif not should_run and self._job_progress_running:
                try:
                    self.job_progress.stop()
                    self.job_progress.pack_forget()
                except Exception:
                    pass
                self._job_progress_running = False

    def _collect_generate_extras(self) -> Optional[Dict[str, Any]]:
        cot = self.var_gen_cot.get().strip()
        instrumental = bool(self.var_gen_instrumental.get())
        style = self.var_gen_style.get().strip()
        lyrics = self.gen_lyrics_text.get("1.0", "end-1c").strip()
        if not style and not instrumental:
            messagebox.showwarning("缺少 Style", "Style 不能为空。", parent=self.root)
            return None
        if not lyrics and not instrumental:
            messagebox.showwarning("缺少 Lyrics", "Lyrics 不能为空；纯音乐可勾选 instrumental。", parent=self.root)
            return None
        extras: Dict[str, Any] = {"cot": cot, "instrumental": instrumental}
        abc = self.gen_abc_text.get("1.0", "end-1c").strip() if hasattr(self, "gen_abc_text") else ""
        if abc:
            if cot == "off":
                messagebox.showwarning("ABC 与模式冲突", "外部 ABC 谱要求 cot 为 full 或 melody。", parent=self.root)
                return None
            extras["abc"] = abc
        raw_duration = self.var_gen_max_duration.get().strip()
        if raw_duration:
            try:
                seconds = float(raw_duration)
            except ValueError:
                messagebox.showwarning("最大时长无效", "最大时长必须是正数（秒）。", parent=self.root)
                return None
            if not (0 < seconds <= 3600):
                messagebox.showwarning("最大时长无效", "最大时长必须在 0–3600 秒之间。", parent=self.root)
                return None
            extras["max_duration"] = seconds
        raw_max = self.var_gen_max_tokens.get().strip()
        if raw_max:
            try:
                max_tokens = int(raw_max)
            except ValueError:
                messagebox.showwarning("max_tokens 无效", "max_tokens 必须是正整数。", parent=self.root)
                return None
            if max_tokens < 1:
                messagebox.showwarning("max_tokens 无效", "max_tokens 必须 ≥ 1。", parent=self.root)
                return None
            extras["semantic_sampling"] = {"max_tokens": max_tokens}
        raw_cfg = self.var_gen_cfg_scale.get().strip()
        if raw_cfg:
            try:
                cfg = float(raw_cfg)
            except ValueError:
                messagebox.showwarning("cfg_scale 无效", "cfg_scale 必须是 0–20 之间的数字。", parent=self.root)
                return None
            if not (0 <= cfg <= 20):
                messagebox.showwarning("cfg_scale 无效", "cfg_scale 必须在 0–20 之间。", parent=self.root)
                return None
            extras["cfg_scale"] = cfg
        return extras

    def on_generate_submit(self) -> None:
        if self._generation_active or self._submit_inflight or self._pending_generate_submit is not None:
            messagebox.showinfo("已有活动任务", "同一时间只允许一个排队/运行中的生成任务，避免 16GB Mac 内存打满。\n请等待当前任务完成或失败后再提交。", parent=self.root)
            return
        style = self.var_gen_style.get().strip()
        lyrics = self.gen_lyrics_text.get("1.0", "end-1c").strip()
        raw_seed = self.var_gen_seed.get().strip()
        extras = self._collect_generate_extras()
        if extras is None:
            return
        if not style:
            style = "Instrumental music"
        try:
            seed = int(raw_seed)
        except Exception:
            messagebox.showwarning("Seed 无效", "Seed 必须是整数，例如 42。", parent=self.root)
            return
        if self.bridge.is_running():
            self._do_generate_submit(style, lyrics, seed, extras)
            return
        if not self._save_bridge_fields():
            return
        self._pending_generate_submit = (style, lyrics, seed, extras)
        self.bridge_status_var.set("◌ 正在自动启动桥接……")
        self.gen_status_var.set("桥接未运行，正在自动启动；启动成功后会立即提交生成任务。")
        self.poll_status_var.set("等待桥接自动启动……")
        self._refresh_gen_controls()
        self.logger.log("提交生成前检测到桥接未运行，正在自动启动 HTTP 桥接。", "INFO")
        self.runner.submit(self.bridge.start, on_done=self._on_auto_bridge_started_for_generate,
                           on_error=self._on_auto_bridge_start_error)

    def _do_generate_submit(self, style: str, lyrics: str, seed: int, extras: Optional[Dict[str, Any]] = None) -> None:
        if not self._begin_op("提交生成"):
            return
        self._submit_inflight = True
        self.gen_status_var.set("正在提交生成任务……")
        self._refresh_gen_controls()
        sanitize_model_dir_for_mlx_yue(config_path(self.config, "model_dir"), config_path(self.config, "vae_dir"), self.logger)
        self.logger.log(f"提交生成：style={len(style)} 字符，lyrics={len(lyrics)} 字符，seed={seed}，扩展={extras or {}}", "INFO")
        self.runner.submit(self.client.submit, style, lyrics, seed, extras, on_done=self._on_generate_submitted,
                           on_error=self._on_generate_submit_error)

    def _on_auto_bridge_started_for_generate(self, result: Dict[str, Any]) -> None:
        self._bridge_was_running = bool(self.bridge.status().get("running"))
        self._refresh_bridge_view()
        self._refresh_bridge_log_text()
        self._bridge_log_sig = None
        self._refresh_bridge_log_text()
        if not result.get("ok"):
            message = str(result.get("message", "请查看日志。"))
            self._pending_generate_submit = None
            self.gen_status_var.set(f"自动启动桥接失败，未提交生成：{message}")
            self.poll_status_var.set("桥接启动失败")
            self._refresh_gen_controls()
            messagebox.showerror("自动启动桥接失败", f"提交生成前未能启动 HTTP 桥接：\n{message}\n\n请到“HTTP 桥接”页检查配置后再试。", parent=self.root)
            return
        pending = self._pending_generate_submit
        self._pending_generate_submit = None
        self.poll_status_var.set("桥接轮询：自动启动成功")
        self.logger.log("HTTP 桥接已自动启动，继续提交生成任务。", "OK")
        if pending is None:
            self._refresh_gen_controls()
            return
        style, lyrics, seed, extras = pending
        self._do_generate_submit(style, lyrics, seed, extras)

    def _on_auto_bridge_start_error(self, exc: BaseException) -> None:
        self._pending_generate_submit = None
        message = str(exc)
        self.logger.log(f"自动启动桥接异常：{message}", "ERR")
        self.gen_status_var.set(f"自动启动桥接异常，未提交生成：{message}")
        self._refresh_gen_controls()
        messagebox.showerror("自动启动桥接异常", message, parent=self.root)

    def _on_generate_submitted(self, response: Dict[str, Any]) -> None:
        self._submit_inflight = False
        job_id = str(response.get("job_id"))
        stamp = now_iso()
        job = {
            "job_id": job_id, "status": str(response.get("status") or "queued"),
            "created_at": stamp, "updated_at": stamp, "audio_name": "", "log_tail": [], "error": "",
            "seed": self.var_gen_seed.get().strip(),
        }
        self._recent_jobs[job_id] = job
        self._selected_job_id = job_id
        self._generation_active = True
        self._end_op()
        self.gen_status_var.set(f"已提交：job_id={job_id}，等待生成完成。")
        self.logger.log(f"任务已提交，job_id={job_id}，status_url={response.get('status_url', '/status/' + job_id)}", "OK")
        self._expand_recent_dock()
        self._refresh_jobs_tree()
        self._refresh_job_log()
        self._refresh_gen_controls()
        self._start_poll(auto=True)

    def _friendly_generation_error(self, message: str) -> str:
        """把上游常见的可处理错误翻译成中文操作建议。"""
        text = str(message or "")
        hints = {
            "System memory pressure is not normal": (
                "系统内存压力过高（上游在加载声学模型时熔断）。\n\n"
                "建议：\n"
                "1. 关闭占用内存的其他程序（浏览器大量标签、IDE、其他模型程序）；\n"
                "2. 把“HTTP 桥接 → 内存预算”调小（例如 16GB 机器设 9–10），重启桥接后再试；\n"
                "3. 若磁盘空闲不多，先清理输出音频与旧任务目录。"),
            "Memory budget must exceed": (
                "内存预算不被上游接受。预算必须 > 5 GiB 且 ≤ 总内存 − 4 GiB。\n\n"
                "请到“HTTP 桥接 → 内存预算”调整，或点“自动”按本机内存计算后重启桥接。"),
            "AC power is required": (
                "当前未接入电源，上游要求插电才能生成。\n\n"
                "请插上电源，或取消“HTTP 桥接 → 生成电源要求”的勾选后重启桥接。"),
            "Verify and reuse": ("上游校验失败，请查看任务日志中的具体文件缺失项。"),
        }
        for key, hint in hints.items():
            if key in text:
                return f"{text}\n\n{hint}"
        return text

    def _on_generate_submit_error(self, exc: BaseException) -> None:
        self._submit_inflight = False
        self._end_op()
        message = getattr(exc, "message", str(exc))
        friendly = self._friendly_generation_error(message)
        self.logger.log(f"提交生成失败：{message}", "ERR")
        self.gen_status_var.set("提交失败：" + str(message))
        self._refresh_gen_controls()
        messagebox.showerror("提交失败", friendly, parent=self.root)

    def _start_poll(self, auto: bool = False) -> None:
        if self._poll_inflight:
            if not auto:
                self.logger.log("已有轮询请求正在进行，请稍候。", "INFO")
            return
        if not self.bridge.is_running():
            if not auto:
                messagebox.showwarning("桥接未运行", "请先启动桥接，再刷新任务状态。", parent=self.root)
            return
        local_active = [jid for jid, job in self._recent_jobs.items() if job.get("status") in ACTIVE_JOB_STATUSES]
        if not auto and self._selected_job_id and self._selected_job_id not in local_active:
            local_active.append(self._selected_job_id)
        self._poll_inflight = True
        self._refresh_gen_controls()
        self.runner.submit(self._poll_bridge_once, local_active, on_done=self._on_polled, on_error=self._on_poll_error)

    def _poll_bridge_once(self, local_active: List[str]) -> Dict[str, Any]:
        result: Dict[str, Any] = {"server_jobs": [], "statuses": {}, "errors": {}}
        jobs_payload = self.client.jobs()
        server_jobs = jobs_payload.get("jobs", [])
        if not isinstance(server_jobs, list):
            server_jobs = []
        result["server_jobs"] = server_jobs
        wanted: List[str] = []
        for item in server_jobs:
            if isinstance(item, dict) and item.get("job_id") and item.get("status") in ACTIVE_JOB_STATUSES:
                if item["job_id"] not in wanted:
                    wanted.append(item["job_id"])
        for jid in local_active:
            if jid and jid not in wanted:
                wanted.append(jid)
        for jid in wanted:
            try:
                result["statuses"][jid] = self.client.status(jid)
            except BridgeApiError as exc:
                result["errors"][jid] = [int(exc.status or 0), str(exc)]
        return result

    def _on_polled(self, result: Dict[str, Any]) -> None:
        self._poll_inflight = False
        before = {jid: str(job.get("status", "")) for jid, job in self._recent_jobs.items()}
        newly_added = False
        for item in result.get("server_jobs", []):
            if not isinstance(item, dict):
                continue
            jid = str(item.get("job_id") or "")
            if not jid:
                continue
            if jid not in self._recent_jobs:
                self._recent_jobs[jid] = {
                    "job_id": jid, "status": item.get("status") or "queued", "created_at": item.get("created_at") or "",
                    "updated_at": item.get("updated_at") or "", "audio_name": item.get("audio_name") or "",
                    "log_tail": [], "error": "",
                }
                newly_added = True
            job = self._recent_jobs[jid]
            job["status"] = str(item.get("status") or job.get("status") or "queued")
            for key in ("created_at", "updated_at"):
                if item.get(key):
                    job[key] = item[key]
            if item.get("audio_name"):
                job["audio_name"] = item["audio_name"]
        for jid, detail in result.get("statuses", {}).items():
            if not isinstance(detail, dict):
                continue
            job = self._recent_jobs.get(jid)
            if job is None:
                job = {"job_id": jid, "status": "queued", "created_at": "", "updated_at": "", "audio_name": "",
                       "log_tail": [], "error": ""}
                self._recent_jobs[jid] = job
                newly_added = True
            for key in ("status", "created_at", "updated_at", "audio_name", "error", "returncode", "style", "lyrics", "seed"):
                if key in detail and detail[key] is not None:
                    job[key] = detail[key]
            if "log_tail" in detail and isinstance(detail.get("log_tail"), list):
                job["log_tail"] = list(detail["log_tail"])
        for jid, err in result.get("errors", {}).items():
            job = self._recent_jobs.get(jid)
            if job is None:
                continue
            code, message = err if isinstance(err, (list, tuple)) and len(err) == 2 else (0, str(err))
            if job.get("status") in ACTIVE_JOB_STATUSES and int(code or 0) == 404:
                job["status"] = "lost"
                job["error"] = "桥接服务中找不到该任务（桥接可能已重启）：" + str(message)
                self.logger.log(f"任务 {jid} 在桥接中不存在，已标记为 lost。", "WARN")
        self._generation_active = any(j.get("status") in ACTIVE_JOB_STATUSES for j in self._recent_jobs.values())
        completed_changed = False
        for jid, job in self._recent_jobs.items():
            if job.get("status") == "completed" and before.get(jid) != "completed":
                completed_changed = True
        self._last_poll_error = None
        if newly_added and not self._recent_dock_open:
            self._expand_recent_dock()
        self.poll_status_var.set("桥接轮询：正常（最近更新 " + datetime.now().strftime("%H:%M:%S") + "）")
        selected_job = self._recent_jobs.get(self._selected_job_id or "")
        if selected_job is not None:
            sel_state = str(selected_job.get("status") or "")
            sel_id = str(selected_job.get("job_id") or "")
            previous_state = before.get(sel_id)
            if sel_state in ACTIVE_JOB_STATUSES:
                self.gen_status_var.set(f"任务 {sel_id} 状态：{sel_state}，正在等待生成完成…")
            elif sel_state != previous_state and sel_state == "completed":
                self.gen_status_var.set(f"任务 {sel_id} 已完成，可点击“下载音频到 gui-downloads”。")
            elif sel_state != previous_state and sel_state == "failed":
                self.gen_status_var.set(f"任务 {sel_id} 失败：{selected_job.get('error') or '请查看 log_tail 与日志排错。'}")
            elif sel_state != previous_state and sel_state == "lost":
                self.gen_status_var.set(f"任务 {sel_id} 状态丢失：{selected_job.get('error') or '桥接已重启。'}")
        self._refresh_jobs_tree()
        self._refresh_job_log()
        self._refresh_gen_controls()
        if completed_changed or newly_added:
            self.on_refresh_outputs()

    def _on_poll_error(self, exc: BaseException) -> None:
        self._poll_inflight = False
        message = str(getattr(exc, "message", str(exc)))
        if message != self._last_poll_error:
            self.logger.log(f"轮询桥接失败：{message}", "WARN")
            self._last_poll_error = message
        self.poll_status_var.set("桥接轮询失败：" + message[:160])
        self._refresh_gen_controls()

    def on_generate_refresh(self) -> None:
        if not self.bridge.is_running():
            messagebox.showwarning("桥接未运行", "请先启动桥接，再刷新任务状态。", parent=self.root)
            return
        if self._poll_inflight:
            self.logger.log("轮询正在进行中。", "INFO")
            return
        self.poll_status_var.set("正在刷新任务状态……")
        self._start_poll(auto=False)

    def _job_row_tag(self, status: Any) -> str:
        return {"queued": "active", "running": "running", "completed": "completed", "failed": "failed", "lost": "lost"}.get(str(status or ""), "")

    def _refresh_jobs_tree(self) -> None:
        if hasattr(self, "jobs_tree"):
            try:
                selected = self._selected_job_id
                self.jobs_tree.delete(*self.jobs_tree.get_children())
                jobs = sorted(self._recent_jobs.values(), key=lambda j: (str(j.get("created_at") or ""), str(j.get("job_id") or "")), reverse=True)
                for job in jobs:
                    jid = str(job.get("job_id") or "")
                    if not jid:
                        continue
                    tag = self._job_row_tag(job.get("status"))
                    options = {"tags": (tag,)} if tag else {}
                    self.jobs_tree.insert("", "end", iid=jid, values=(
                        jid, job.get("status") or "", job.get("created_at") or "—",
                        job.get("updated_at") or "—", job.get("audio_name") or "—",
                    ), **options)
                if selected and self.jobs_tree.exists(selected):
                    self.jobs_tree.selection_set(selected)
                    self.jobs_tree.see(selected)
            except Exception:
                pass
        self._refresh_recent_tree()

    def _refresh_recent_tree(self) -> None:
        if not hasattr(self, "recent_tree"):
            return
        try:
            self.recent_tree.delete(*self.recent_tree.get_children())
            jobs = sorted(self._recent_jobs.values(), key=lambda j: (str(j.get("created_at") or ""), str(j.get("job_id") or "")), reverse=True)
            for job in jobs:
                jid = str(job.get("job_id") or "")
                if jid and not self.recent_tree.exists(jid):
                    tag = self._job_row_tag(job.get("status"))
                    options = {"tags": (tag,)} if tag else {}
                    self.recent_tree.insert("", "end", iid=jid, values=(
                        jid, job.get("status") or "", job.get("created_at") or "—",
                        job.get("updated_at") or "—", job.get("audio_name") or "—",
                    ), **options)
            if self._selected_job_id and self.recent_tree.exists(self._selected_job_id):
                self.recent_tree.selection_set(self._selected_job_id)
        except Exception:
            pass

    def _refresh_job_log(self) -> None:
        if not hasattr(self, "job_log_text"):
            return
        job = self._recent_jobs.get(self._selected_job_id or "")
        if not job:
            text = "（尚未选择任务。提交或刷新后会显示所选任务的 log_tail / 错误信息。）"
        else:
            parts = [f"job_id: {job.get('job_id')}", f"status: {job.get('status')}"]
            if job.get("error"):
                parts.append(f"error: {job.get('error')}")
                parts.append("")
                parts.append("----- 处理建议 -----")
                parts.append(self._friendly_generation_error(str(job.get("error"))))
            if job.get("audio_name"):
                parts.append(f"audio_name: {job.get('audio_name')}")
            tail = job.get("log_tail") or []
            parts.append("")
            parts.append("----- log_tail -----")
            parts.extend(str(line) for line in tail[-200:])
            if not tail:
                parts.append("（暂无 CLI 日志输出）")
            text = "\n".join(parts)
        try:
            self.job_log_text.configure(state="normal")
            self.job_log_text.delete("1.0", "end")
            self.job_log_text.insert("1.0", text + "\n")
            self.job_log_text.configure(state="disabled")
        except Exception:
            pass

    def _on_job_selected(self, _event: Any = None) -> None:
        selection = self.jobs_tree.selection() if hasattr(self, "jobs_tree") else ()
        if not selection:
            return
        jid = selection[0]
        if jid != self._selected_job_id:
            self._selected_job_id = jid
            self._refresh_job_log()
            self._refresh_gen_controls()
            self._refresh_recent_selection_only()

    def _refresh_recent_selection_only(self) -> None:
        try:
            if self._selected_job_id and self.recent_tree.exists(self._selected_job_id):
                current = self.recent_tree.selection()
                if current != (self._selected_job_id,):
                    self.recent_tree.selection_set(self._selected_job_id)
        except Exception:
            pass

    def _on_recent_selected(self, _event: Any = None) -> None:
        selection = self.recent_tree.selection() if hasattr(self, "recent_tree") else ()
        if not selection:
            return
        jid = selection[0]
        if jid == self._selected_job_id:
            return
        if jid not in self._recent_jobs:
            return
        self._selected_job_id = jid
        self._refresh_jobs_tree()
        self._refresh_job_log()
        self._refresh_gen_controls()

    def _on_recent_activated(self, _event: Any = None) -> None:
        selection = self.recent_tree.selection() if hasattr(self, "recent_tree") else ()
        if not selection:
            return
        jid = selection[0]
        if jid not in self._recent_jobs:
            return
        self._selected_job_id = jid
        self._refresh_jobs_tree()
        self._refresh_job_log()
        self._refresh_gen_controls()
        self._show_page("generate")

    def on_generate_download(self) -> None:
        job_id = self._selected_job_id
        if not job_id or job_id not in self._recent_jobs:
            messagebox.showwarning("未选择任务", "请先在任务列表中选中一个已完成的生成任务。", parent=self.root)
            return
        job = self._recent_jobs[job_id]
        if job.get("status") != "completed":
            messagebox.showwarning("音频未就绪", f"任务 {job_id} 当前状态为 {job.get('status')}，只有 completed 后才能下载。", parent=self.root)
            return
        if not self.bridge.is_running():
            messagebox.showwarning("桥接未运行", "下载需要正在运行的本机桥接服务。请先启动桥接。", parent=self.root)
            return
        if self._download_inflight:
            return
        if not self._begin_op("下载音频"):
            return
        self._download_inflight = True
        self._refresh_gen_controls()
        dest = self.output.downloads_dir()
        suggested = job.get("audio_name") or None
        self.gen_status_var.set(f"正在下载 {job_id} 到 {dest} ……")
        self.logger.log(f"开始下载 job_id={job_id} 的音频到 {dest}。", "INFO")
        self.runner.submit(self.client.download, job_id, dest, suggested,
                           on_done=lambda path, j=job_id: self._on_generate_downloaded(j, path),
                           on_error=self._on_generate_download_error)

    def _on_generate_downloaded(self, job_id: str, path: Path) -> None:
        self._download_inflight = False
        self._end_op()
        try:
            size_text = format_size(Path(path).stat().st_size)
        except OSError:
            size_text = "未知大小"
        self.logger.log(f"音频下载完成：{path}（{size_text}）", "OK")
        self.gen_status_var.set(f"下载完成：{path}（{size_text}）")
        job = self._recent_jobs.get(job_id)
        if job is not None:
            job["downloaded_path"] = str(path)
        self._refresh_gen_controls()
        self.on_refresh_outputs()
        messagebox.showinfo("下载完成", f"已保存到：\n{path}\n大小：{size_text}\n\n可在“输出目录”页播放或打开目录。", parent=self.root)

    def _on_generate_download_error(self, exc: BaseException) -> None:
        self._download_inflight = False
        self._end_op()
        message = str(getattr(exc, "message", str(exc)))
        self.logger.log(f"下载音频失败：{message}", "ERR")
        self.gen_status_var.set("下载失败：" + message)
        messagebox.showerror("下载失败", message, parent=self.root)

    def on_open_downloads_dir(self) -> None:
        dest = self.output.downloads_dir()
        try:
            dest.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.logger.log(f"无法创建下载目录 {dest}：{exc!r}", "ERR")
            messagebox.showerror("无法创建目录", str(exc), parent=self.root)
            return
        self._open_path(dest)

    # ---- 输出目录页事件 ---------------------------------------------------

    def on_open_cli_output(self) -> None:
        root = self.output.cli_root()
        try:
            root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self.logger.log(f"无法创建 CLI 输出目录 {root}：{exc!r}", "ERR")
            return
        self._open_path(root)

    def on_open_bridge_output(self) -> None:
        root = self.output.jobs_root()
        if not root.is_dir():
            messagebox.showinfo("尚无桥接任务输出", f"目录尚不存在：\n{root}\n\n启动桥接并提交一次生成后会产生任务输出。", parent=self.root)
            return
        self._open_path(root)

    def on_refresh_outputs(self) -> None:
        if self._output_refresh_pending:
            return
        self._output_refresh_pending = True
        self.runner.submit(self.output.scan, on_done=self._on_outputs_scanned, on_error=self._on_outputs_error)

    def _on_outputs_scanned(self, entries: List[Dict[str, Any]]) -> None:
        self._output_refresh_pending = False
        self._output_entries = list(entries)
        self._refresh_output_tree()

    def _on_outputs_error(self, exc: BaseException) -> None:
        self._output_refresh_pending = False
        self.logger.log(f"扫描输出目录失败：{exc!r}", "ERR")

    def _refresh_output_tree(self) -> None:
        if not hasattr(self, "output_tree"):
            return
        previous_path = None
        try:
            sel = self.output_tree.selection()
            if sel:
                index = int(sel[0])
                if 0 <= index < len(self._output_entries):
                    previous_path = self._output_entries[index]["path"]
            self.output_tree.delete(*self.output_tree.get_children())
            for index, entry in enumerate(self._output_entries):
                iid = str(index)
                self.output_tree.insert("", "end", iid=iid, values=(
                    entry["name"], format_size(entry["size"]), format_mtime(entry["mtime"]), entry["source"], entry["path"],
                ))
            if previous_path:
                for index, entry in enumerate(self._output_entries):
                    if entry["path"] == previous_path:
                        self.output_tree.selection_set(str(index))
                        break
        except Exception:
            pass
        count = len(self._output_entries)
        if hasattr(self, "outputs_count_var"):
            self.outputs_count_var.set(f"{count} 个音频")
            if hasattr(self, "outputs_count_pill"):
                self._set_pill_tone(self.outputs_count_pill, "info" if count else "neutral")
        if hasattr(self, "outputs_empty_label"):
            try:
                if count == 0:
                    if not self.outputs_empty_label.winfo_manager():
                        self.outputs_empty_label.pack(fill="x", pady=(2, 4))
                elif self.outputs_empty_label.winfo_manager():
                    self.outputs_empty_label.pack_forget()
            except Exception:
                pass
        self._refresh_output_actions()

    def _selected_output(self) -> Optional[Dict[str, Any]]:
        if not hasattr(self, "output_tree"):
            return None
        sel = self.output_tree.selection()
        if not sel:
            return None
        try:
            index = int(sel[0])
            return self._output_entries[index] if 0 <= index < len(self._output_entries) else None
        except Exception:
            return None

    def _on_output_selected(self, _event: Any = None) -> None:
        self._refresh_output_actions()

    def _refresh_output_actions(self) -> None:
        if not hasattr(self, "btn_output_copy"):
            return
        enabled = self._selected_output() is not None and not self._ops_busy
        for btn in (self.btn_output_copy, self.btn_output_play, self.btn_output_delete):
            self._set_enabled(btn, enabled)

    def on_copy_selected_output_path(self) -> None:
        entry = self._selected_output()
        if not entry:
            return
        self._copy_to_clipboard(str(entry["path"]))

    def on_play_output(self) -> None:
        entry = self._selected_output()
        if not entry:
            return
        self.runner.submit(self.output.play, Path(str(entry["path"])))

    def on_delete_output(self) -> None:
        entry = self._selected_output()
        if not entry:
            return
        if not self._begin_op("删除音频"):
            return
        extra = ""
        if self.bridge.is_running() or self._generation_active:
            extra = "\n\n注意：桥接正在运行或存在活动生成任务，请确认该文件不属于正在写入的任务。"
        ok = messagebox.askyesno(
            "确认删除音频",
            f"将永久删除：\n{entry['path']}\n大小：{format_size(entry['size'])}\n来源：{entry['source']}\n\n此操作不可撤销，是否继续？{extra}",
            parent=self.root, icon="warning",
        )
        if not ok:
            self._end_op()
            return
        self.logger.log(f"用户确认删除输出音频：{entry['path']}", "INFO")
        self.runner.submit(self.output.delete_file, Path(str(entry["path"])), on_done=self._on_output_deleted,
                           on_error=self._on_output_delete_error)

    def _on_output_deleted(self, ok: bool) -> None:
        self._end_op()
        if ok:
            self.on_refresh_outputs()
        else:
            messagebox.showwarning("未删除", "删除未执行或失败，请查看日志中的原因（路径越界、文件已不存在或权限问题）。", parent=self.root)

    def _on_output_delete_error(self, exc: BaseException) -> None:
        self._end_op()
        self.logger.log(f"删除音频异常：{exc!r}", "ERR")
        messagebox.showerror("删除异常", str(exc), parent=self.root)

    def on_remove_empty_job_dirs(self) -> None:
        if not self._begin_op("清理空任务目录"):
            return
        self.runner.submit(self.output.remove_empty_job_dirs, on_done=self._on_empty_dirs_removed, on_error=self._on_empty_dirs_error)

    def _on_empty_dirs_removed(self, _count: int) -> None:
        self._end_op()
        self.on_refresh_outputs()

    def _on_empty_dirs_error(self, exc: BaseException) -> None:
        self._end_op()
        self.logger.log(f"清理空目录异常：{exc!r}", "ERR")
        messagebox.showerror("清理失败", str(exc), parent=self.root)

    # ---- 日志页事件 -------------------------------------------------------

    def on_apply_log_filter(self) -> None:
        self._rebuild_log_view()

    def on_clear_log_view(self) -> None:
        self._log_buffer.clear()
        try:
            self.log_text.configure(state="normal")
            self.log_text.delete("1.0", "end")
            self.log_text.configure(state="disabled")
        except Exception:
            pass
        self.logger.log("已清空界面显示区（gui.log 文件保留不变）。", "INFO")

    def on_open_log_dir(self) -> None:
        directory = self.store.gui_log_path.parent
        if not directory.is_dir():
            self.logger.log(f"日志目录尚不存在：{directory}", "WARN")
            return
        self._open_path(directory)

    # ---- 卸载页事件 -------------------------------------------------------

    def _uninstall_options_from_form(self) -> Dict[str, bool]:
        return {key: bool(var.get()) for key, var in self.uninstall_vars.items()}

    def _on_uninstall_scope_change(self) -> None:
        self.var_delete_confirm.set("")
        if hasattr(self, "delete_hint_var"):
            if self.uninstall_vars["project_dir"].get():
                self.delete_hint_var.set("当前包含“删除整个项目目录（完整卸载）”：必须在右侧输入大写 DELETE，按钮才会执行。")
            else:
                self.delete_hint_var.set("当前不含整个项目目录：点击“确认卸载”后会按上方路径与范围再弹窗确认；无需输入 DELETE。")
        self._schedule_uninstall_plan(220)

    def _schedule_uninstall_plan(self, delay_ms: int = 220) -> None:
        if self._closed or not hasattr(self, "uninstall_vars"):
            return
        try:
            if self._uninstall_timer_id is not None:
                self.root.after_cancel(self._uninstall_timer_id)
        except Exception:
            pass
        self._uninstall_timer_id = self.root.after(max(0, int(delay_ms)), self._start_uninstall_plan)

    def _start_uninstall_plan(self) -> None:
        self._uninstall_timer_id = None
        if self._closed:
            return
        opts = self._uninstall_options_from_form()
        self._uninstall_seq += 1
        seq = self._uninstall_seq
        if hasattr(self, "uninstall_summary_var"):
            self.uninstall_summary_var.set("预计释放空间：计算中……")
        if hasattr(self, "uninstall_estimate_var"):
            self.uninstall_estimate_var.set("计算中…")
            self.uninstall_summary_note_var.set("按当前磁盘实际文件计算")
        self.runner.submit(self.uninstall.build_plan, opts,
                           on_done=lambda plan, s=seq: self._on_uninstall_plan_computed(s, plan),
                           on_error=lambda exc, s=seq: self._on_uninstall_plan_error(s, exc))

    def _on_uninstall_plan_computed(self, seq: int, plan: Dict[str, Any]) -> None:
        if seq != self._uninstall_seq:
            return
        self._current_uninstall_plan = plan
        amount_text = format_size(plan["estimate"])
        self.uninstall_summary_var.set(f"预计释放空间：{amount_text}（按当前磁盘实际文件计算）")
        if hasattr(self, "uninstall_estimate_var"):
            self.uninstall_estimate_var.set(amount_text)
            self.uninstall_summary_note_var.set("按当前磁盘实际文件计算")
        lines = list(plan.get("display_lines") or [])
        if plan.get("notes"):
            lines.append("")
            lines.extend("⚠ " + note for note in plan["notes"])
        if not lines:
            lines = ["（当前没有可显示的操作或路径）"]
        try:
            self.uninstall_paths_text.configure(state="normal")
            self.uninstall_paths_text.delete("1.0", "end")
            self.uninstall_paths_text.insert("1.0", "\n".join(lines) + "\n")
            self.uninstall_paths_text.configure(state="disabled")
        except Exception:
            pass
        opts = plan["options"]
        has_work = any(opts.values()) and not (not plan["delete_paths"] and not opts["stop_bridge"] and not opts["python312"])
        self._set_enabled(self.btn_uninstall_confirm, has_work and not self._ops_busy)

    def _on_uninstall_plan_error(self, seq: int, exc: BaseException) -> None:
        if seq != self._uninstall_seq:
            return
        self.uninstall_summary_var.set("预计释放空间：计算失败，请查看日志")
        if hasattr(self, "uninstall_estimate_var"):
            self.uninstall_estimate_var.set("—")
            self.uninstall_summary_note_var.set("计算失败，请查看日志")
        self.logger.log(f"计算卸载计划失败：{exc!r}", "ERR")

    def _set_uninstall_defaults(self) -> None:
        defaults = default_uninstall_options()
        for key, value in defaults.items():
            if key in self.uninstall_vars:
                self.uninstall_vars[key].set(value)

    def on_uninstall_cancel(self) -> None:
        self._set_uninstall_defaults()
        self._on_uninstall_scope_change()
        self.logger.log("已取消卸载确认输入并恢复默认安全范围（尚未删除任何文件）。", "INFO")

    def on_uninstall_confirm(self) -> None:
        opts = self._uninstall_options_from_form()
        if not any(opts.values()):
            messagebox.showwarning("未选择范围", "请至少勾选一项卸载操作。", parent=self.root)
            return
        if opts["project_dir"] and self.var_delete_confirm.get().strip() != "DELETE":
            messagebox.showwarning("需要输入 DELETE", "所选范围包含删除整个 mlx-Yue 项目目录（完整卸载）。\n请在确认输入框准确输入大写 DELETE 后再点击确认。", parent=self.root)
            return
        if self.bridge.is_running() and not opts["stop_bridge"] and (opts["venv"] or opts["bridge_script"] or opts["project_dir"] or opts["models"] or opts["outputs"] or opts["uv"] or opts["python312"]):
            messagebox.showwarning("请先停止桥接", "HTTP 桥接仍在运行，而“停止 HTTP 桥接服务”未勾选。\n删除其文件前必须勾选停止桥接。", parent=self.root)
            return
        if not opts["project_dir"]:
            plan = self._current_uninstall_plan
            if plan is not None and plan.get("options") == opts:
                lines = list(plan.get("display_lines") or [])
                estimate_text = "约 " + format_size(plan.get("estimate", 0))
                summary = "\n".join(plan.get("notes") or [])
            else:
                lines = ["（卸载页正在计算具体路径，执行时仍按当前勾选范围实时生成计划）"]
                estimate_text = "以实际为准"
                summary = ""
            detail = f"将执行以下不可撤销操作（预计释放 {estimate_text}）：\n\n" + "\n".join(lines[:16])
            if len(lines) > 16:
                detail += f"\n……另有 {len(lines) - 16} 项，详见卸载页路径列表。"
            if summary:
                detail += "\n\n" + summary
            detail += "\n\n确定执行？"
            if not messagebox.askyesno("确认卸载范围", detail, parent=self.root, icon="warning"):
                self.logger.log("用户取消了卸载确认。", "INFO")
                return
        if not self._begin_op("卸载"):
            return
        self.logger.log(f"用户确认执行卸载：{json.dumps(opts, ensure_ascii=False)}", "INFO")
        self.uninstall_summary_var.set("正在执行卸载……请查看日志输出。")
        self._apply_manager_progress("开始卸载", 0.0, "正在准备卸载")
        if hasattr(self, "uninstall_estimate_var"):
            self.uninstall_summary_note_var.set("正在执行卸载，请查看日志…")
        self.runner.submit(self.uninstall.perform, opts, on_done=self._on_uninstall_done, on_error=self._on_uninstall_error)

    def _on_uninstall_done(self, result: Dict[str, Any]) -> None:
        self._end_op()
        self._clear_manager_progress()
        ok = bool(result.get("ok"))
        project_removed = bool(result.get("project_removed"))
        if project_removed:
            self._after_project_deleted()
            messagebox.showinfo("完整卸载完成", "项目目录已删除，HTTP 桥接已停止。\n本管理器的配置、状态与日志目录随项目一并移除，界面已恢复初始默认值。\n下一次保存设置时会重新创建配置目录。", parent=self.root)
            return
        self.var_delete_confirm.set("")
        self.on_check_env()
        self.on_refresh_outputs()
        self._schedule_uninstall_plan(250)
        lines = "\n".join(str(m) for m in result.get("messages", [])[-6:])
        if ok:
            messagebox.showinfo("卸载完成", f"已成功删除 {len(result.get('removed', []))} 项。\n\n{lines}", parent=self.root)
        else:
            failed = result.get("failed") or []
            messagebox.showwarning("卸载未完全成功", f"失败项：{len(failed)}。请查看日志。\n\n{lines}", parent=self.root)

    def _on_uninstall_error(self, exc: BaseException) -> None:
        self._end_op()
        self._clear_manager_progress()
        self.logger.log(f"卸载执行异常：{exc!r}", "ERR")
        messagebox.showerror("卸载异常", str(exc), parent=self.root)

    def _after_project_deleted(self) -> None:
        """项目目录（含状态目录）已移除：内存回到初始默认值，不擅自重建目录。"""
        self.config = self.store.load_config()
        self.logger.set_secrets([str(self.config.get("bridge_token", "") or "")])
        self.dep.reset_statuses_no_save()
        self._bridge_was_running = False
        self._bridge_log_sig = None
        self._recent_jobs.clear()
        self._selected_job_id = None
        if getattr(self, "_recent_dock_open", False):
            self._toggle_recent_dock()
        self._generation_active = False
        self._submit_inflight = False
        self._poll_inflight = False
        self._download_inflight = False
        self._last_poll_error = None
        self._output_entries = []
        self._output_refresh_pending = False
        self.poll_status_var.set("桥接轮询：等待桥接运行")
        self.gen_status_var.set("尚未提交任务。同一时间只允许一个正在生成的任务，避免 16GB Mac 内存打满。")
        self._apply_config_to_widgets()
        self.var_delete_confirm.set("")
        self._set_uninstall_defaults()
        self._refresh_dep_tree()
        self._refresh_jobs_tree()
        self._refresh_job_log()
        self._refresh_output_tree()
        self._refresh_bridge_log_text()
        self._update_header()
        self._update_overview()
        self._apply_bridge_status(self.bridge.status())
        self._refresh_busy_controls()
        self._schedule_uninstall_plan(180)
        # 配置目录此时已随项目删除；此日志只进入界面显示区，不重建项目目录。
        self.logger.log("完整卸载后管理器已重置为初始默认值；原配置、状态和日志随项目目录一并删除。", "INFO")


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------

def run_gui() -> int:
    global tk, ttk, messagebox, filedialog, simpledialog
    try:
        import tkinter as _tk
        from tkinter import filedialog as _filedialog, messagebox as _messagebox, simpledialog as _simpledialog, ttk as _ttk
    except Exception as exc:
        print(f"无法导入 tkinter：{exc!r}\n请使用带 Tk 支持的原生 arm64 Python 3 运行界面。")
        return 2
    tk, ttk, messagebox, filedialog, simpledialog = _tk, _ttk, _messagebox, _filedialog, _simpledialog
    try:
        root = tk.Tk()
    except Exception as exc:
        print(f"无法创建 Tk 窗口：{exc!r}\n请在有图形会话的 Mac 桌面中用原生 arm64 Python 运行。")
        return 1
    app = GuiApp(root)
    root.protocol("WM_DELETE_WINDOW", app.on_close)
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(run_gui())



