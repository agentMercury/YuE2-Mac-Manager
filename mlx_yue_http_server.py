#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mlx_yue_http_server.py

把 Mac 本地的 mlx-Yue2-3B 8-bit CLI 包成局域网 HTTP 服务，方便另一台电脑远程生成音频。

在 Mac 上启动：
    cd ~/mlx-Yue
    source .venv/bin/activate
    export MLX_ENABLE_TF32=0
    export MLX_YUE_TOKEN=change-me
    python mlx_yue_http_server.py --host 0.0.0.0 --port 8765

端点：
    GET  /health
    POST /generate       JSON: {"style":"...", "lyrics":"...", "seed":42}
    GET  /status/<job_id>
    GET  /download/<job_id>
    GET  /jobs

安全：
    设置 MLX_YUE_TOKEN 后，除 /health 外所有请求都要带 X-API-Key 头。
    只建议在可信局域网使用，不要暴露到公网。
"""

import argparse
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlparse

BASE_DIR = Path(__file__).resolve().parent
JOBS_DIR = BASE_DIR / "mlx_yue_server_jobs"
JOBS_DIR.mkdir(parents=True, exist_ok=True)

MODEL = os.environ.get("MLX_YUE_MODEL", str(BASE_DIR / "models" / "mlx-Yue2-3B"))
VAE = os.environ.get("MLX_YUE_VAE", str(BASE_DIR / "models" / "mlx-Yue2-3B-vae"))
CLI = os.environ.get("MLX_YUE_CLI", "mlx-yue")
RUNNER = os.environ.get("MLX_YUE_RUNNER", str(BASE_DIR / "mlx_yue_runner.py"))
MAX_PRESSURE_LEVEL = os.environ.get("MLX_YUE_MAX_PRESSURE_LEVEL", "1").strip() or "1"
TOKEN = os.environ.get("MLX_YUE_TOKEN", "")
REQUIRE_AC = os.environ.get("MLX_YUE_REQUIRE_AC", "1").strip().lower() not in ("0", "false", "no", "off")


def _system_memory_gib():
    """读取物理内存（GiB）；取不到时返回 None。优先用 sysctl，失败再退回 psutil。"""
    try:
        out = subprocess.run(
            ["sysctl", "-n", "hw.memsize"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL, text=True, timeout=5,
        )
        value = (out.stdout or "").strip()
        if value.isdigit():
            return int(value) / (1024 ** 3)
    except Exception:
        pass
    try:
        import psutil

        return psutil.virtual_memory().total / (1024 ** 3)
    except Exception:
        return None


# 上游要求 memory_budget_gib > 5 且 <= 总内存 - 4 GiB，默认值 16 在 16GB 机器上会直接报错。
# 8bit 推理的模型峰值约 7.3 GiB（BF16 AR 4.33 + NAR 2.93，8bit AR 在切换时释放），
# 因此这里给系统留出更宽的余量：默认总内存 - 6 GiB，并允许环境变量 / GUI 覆盖。
MEMORY_HEADROOM_GIB = 6.0
MEMORY_MIN_GIB = 5.0


def recommended_memory_budget_gib(total_gib):
    """按机器内存给出推荐预算；total_gib 为 None 时返回 None。"""
    if not total_gib:
        return None
    upper = total_gib - 4.0
    budget = min(16.0, total_gib - MEMORY_HEADROOM_GIB)
    if budget > MEMORY_MIN_GIB and budget <= upper:
        return budget
    if upper > MEMORY_MIN_GIB:
        return upper
    return None


def resolve_memory_budget_gib():
    """返回本次应使用的内存预算（GiB），None 表示不传该参数。

    优先级：MLX_YUE_MEMORY_BUDGET_GIB 环境变量 > 按实际内存自动计算。
    超出安全上限的值会被自动收敛；低于上游下限 5 GiB 的值视为无效。
    """
    requested = os.environ.get("MLX_YUE_MEMORY_BUDGET_GIB", "").strip()
    total_gib = _system_memory_gib()
    if total_gib is None:
        try:
            return float(requested) if requested else None
        except ValueError:
            return None
    upper = total_gib - 4.0
    if requested:
        try:
            value = float(requested)
        except ValueError:
            value = 0.0
        if value > 0:
            budget = min(value, upper)
            return budget if budget > MEMORY_MIN_GIB else None
    return recommended_memory_budget_gib(total_gib)


MEMORY_BUDGET_GIB = resolve_memory_budget_gib()

AUDIO_EXTS = (".flac", ".wav", ".mp3", ".m4a", ".ogg")
JOBS = {}
JOBS_LOCK = threading.Lock()


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def tail_lines(text, max_lines=200):
    lines = text.splitlines()
    return lines[-max_lines:]


def find_audio(output_dir):
    output_dir = Path(output_dir)
    candidates = []
    for p in output_dir.rglob("*"):
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
            candidates.append(p)
    if not candidates:
        return None
    candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return candidates[0]


def update_job(job_id, **kwargs):
    with JOBS_LOCK:
        job = JOBS.get(job_id)
        if not job:
            return
        job.update(kwargs)
        job["updated_at"] = now()
        status_path = Path(job["dir"]) / "status.json"
        payload = dict(job)
        payload["log_tail"] = list(job.get("log_tail", []))
        status_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def run_job(job_id, request_data):
    job = JOBS[job_id]
    job_dir = Path(job["dir"])
    request_path = job_dir / "request.json"
    output_dir = job_dir / "output"
    log_path = job_dir / "run.log"
    output_dir.mkdir(parents=True, exist_ok=True)

    request_payload = {
        "style": request_data["style"],
        "lyrics": request_data["lyrics"],
        "seed": int(request_data.get("seed", 0)),
    }
    request_path.write_text(json.dumps(request_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # 内存压力放宽（>1 时）需要经由 runner 包装器调用，其余情况直接用 CLI。
    runner = os.path.join(BASE_DIR, "mlx_yue_runner.py")
    use_runner = MAX_PRESSURE_LEVEL not in ("", "1") and os.path.isfile(runner)
    if MAX_PRESSURE_LEVEL not in ("", "1") and not use_runner:
        print("WARN: MLX_YUE_MAX_PRESSURE_LEVEL=%s 但找不到 %s，内存压力放宽未生效！" % (MAX_PRESSURE_LEVEL, runner), file=sys.stderr, flush=True)
    if use_runner:
        cmd = [
            sys.executable, runner,
            "generate",
            str(request_path),
            "--model", MODEL,
            "--vae", VAE,
            "--precision", "8bit",
            "--offline",
        ]
    else:
        cmd = [
            CLI,
            "generate",
            str(request_path),
            "--model", MODEL,
            "--vae", VAE,
            "--precision", "8bit",
            "--offline",
        ]
    if MEMORY_BUDGET_GIB:
        cmd.extend(["--memory-budget-gib", ("%g" % MEMORY_BUDGET_GIB)])
    if REQUIRE_AC:
        cmd.append("--require-ac")
    cmd.extend([
        "--output", str(output_dir),
    ])

    env = os.environ.copy()
    env["MLX_ENABLE_TF32"] = "0"
    env["MLX_YUE_MAX_PRESSURE_LEVEL"] = MAX_PRESSURE_LEVEL
    env["MLX_YUE_PRESSURE_RELAXED_LOG"] = "1"
    # 双保险：把项目目录加入 PYTHONPATH，使 mlx-yue 子进程启动时自动导入
    # 项目内的 sitecustomize.py，从而打上内存压力补丁（不依赖桥接脚本是否为新版）。
    existing_pythonpath = env.get("PYTHONPATH", "")
    parts = [p for p in existing_pythonpath.split(os.pathsep) if p]
    if str(BASE_DIR) not in parts:
        parts.insert(0, str(BASE_DIR))
    env["PYTHONPATH"] = os.pathsep.join(parts)

    print("COMMAND:", " ".join(cmd), flush=True)
    print("MAX_PRESSURE_LEVEL:", MAX_PRESSURE_LEVEL, flush=True)
    print("RUNNER_USED:", "yes" if use_runner else "no", flush=True)
    if use_runner:
        print("RUNNER_PATH:", runner, flush=True)
    else:
        print("WARN: 内存压力放宽未生效（缺少 runner 或等级为 1）", flush=True)

    update_job(job_id, status="running", started_at=now(), command=cmd)
    try:
        with log_path.open("w", encoding="utf-8") as logf:
            proc = subprocess.Popen(
                cmd,
                cwd=str(BASE_DIR),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                env=env,
                bufsize=1,
            )
            assert proc.stdout is not None
            for line in proc.stdout:
                logf.write(line)
                logf.flush()
                with JOBS_LOCK:
                    JOBS[job_id]["log_tail"].append(line.rstrip())
            rc = proc.wait()
        if rc != 0:
            update_job(
                job_id,
                status="failed",
                returncode=rc,
                finished_at=now(),
                error="mlx-yue 退出码非 0，查看 /status/<job_id> 的 log_tail",
            )
            return
        audio = find_audio(output_dir)
        if not audio:
            update_job(
                job_id,
                status="failed",
                returncode=rc,
                finished_at=now(),
                error="命令成功但没找到音频文件",
            )
            return
        update_job(
            job_id,
            status="completed",
            returncode=0,
            finished_at=now(),
            audio_path=str(audio),
            audio_name=audio.name,
            audio_size=audio.stat().st_size,
        )
    except Exception as exc:
        update_job(
            job_id,
            status="failed",
            finished_at=now(),
            error=repr(exc),
        )


class Handler(BaseHTTPRequestHandler):
    server_version = "mlx-yue-http/1.0"

    def log_message(self, fmt, *args):
        pass

    def _authorized(self):
        if not TOKEN:
            return True
        if self.headers.get("X-API-Key") == TOKEN:
            return True
        auth = self.headers.get("Authorization", "")
        return auth == "Bearer " + TOKEN

    def _json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _error(self, message, status=400):
        self._json({"ok": False, "error": message}, status=status)

    def _read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            raise ValueError("empty body")
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self):
        path = urlparse(self.path).path

        if path == "/health":
            self._json({
                "ok": True,
                "service": "mlx-yue-http",
                "time": now(),
                "model": MODEL,
                "vae": VAE,
                "cli": CLI,
                "auth_required": bool(TOKEN),
            })
            return

        if not self._authorized():
            self._error("unauthorized", 401)
            return

        if path == "/jobs":
            with JOBS_LOCK:
                items = []
                for jid, job in JOBS.items():
                    items.append({
                        "job_id": jid,
                        "status": job.get("status"),
                        "created_at": job.get("created_at"),
                        "updated_at": job.get("updated_at"),
                        "audio_name": job.get("audio_name"),
                    })
            self._json({"ok": True, "jobs": items})
            return

        if path.startswith("/status/"):
            job_id = unquote(path[len("/status/"):])
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if not job:
                    self._error("job not found", 404)
                    return
                payload = dict(job)
                payload["log_tail"] = list(job.get("log_tail", []))
            self._json({"ok": True, **payload})
            return

        if path.startswith("/download/"):
            job_id = unquote(path[len("/download/"):])
            with JOBS_LOCK:
                job = JOBS.get(job_id)
                if not job:
                    self._error("job not found", 404)
                    return
                audio_path = job.get("audio_path")
            if not audio_path or not Path(audio_path).exists():
                self._error("audio not ready", 409)
                return
            audio = Path(audio_path)
            data = audio.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Disposition", 'attachment; filename="' + audio.name + '"')
            self.end_headers()
            self.wfile.write(data)
            return

        self._error("not found", 404)

    def do_POST(self):
        path = urlparse(self.path).path

        if path != "/generate":
            self._error("not found", 404)
            return

        if not self._authorized():
            self._error("unauthorized", 401)
            return

        try:
            body = self._read_json()
        except Exception as exc:
            self._error("invalid json: " + repr(exc), 400)
            return

        style = str(body.get("style", "")).strip()
        lyrics = str(body.get("lyrics", "")).strip()
        if not style or not lyrics:
            self._error("style and lyrics are required", 400)
            return

        try:
            seed = int(body.get("seed", 0))
        except Exception:
            self._error("seed must be integer", 400)
            return

        job_id = uuid.uuid4().hex
        job_dir = JOBS_DIR / job_id
        job_dir.mkdir(parents=True, exist_ok=True)

        job = {
            "job_id": job_id,
            "status": "queued",
            "created_at": now(),
            "updated_at": now(),
            "dir": str(job_dir),
            "style": style,
            "lyrics": lyrics,
            "seed": seed,
            "log_tail": deque(maxlen=200),
        }
        with JOBS_LOCK:
            JOBS[job_id] = job
            (job_dir / "status.json").write_text(json.dumps({
                "job_id": job_id,
                "status": "queued",
                "created_at": job["created_at"],
                "style": style,
                "lyrics": lyrics,
                "seed": seed,
            }, ensure_ascii=False, indent=2), encoding="utf-8")

        t = threading.Thread(target=run_job, args=(job_id, body), daemon=True)
        t.start()

        self._json({
            "ok": True,
            "job_id": job_id,
            "status_url": "/status/" + job_id,
            "download_url": "/download/" + job_id,
        }, status=202)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    args = ap.parse_args()

    print("MODEL:", MODEL)
    print("VAE:", VAE)
    print("CLI:", CLI)
    print("TOKEN:", "set" if TOKEN else "not set")
    print("REQUIRE_AC:", "yes" if REQUIRE_AC else "no")
    print("MEMORY_BUDGET_GIB:", ("%g" % MEMORY_BUDGET_GIB) if MEMORY_BUDGET_GIB else "auto")
    print("MAX_PRESSURE_LEVEL:", MAX_PRESSURE_LEVEL)
    print("JOBS_DIR:", JOBS_DIR)
    print("Listening:", "http://" + args.host + ":" + str(args.port))

    server = ThreadingHTTPServer((args.host, args.port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
