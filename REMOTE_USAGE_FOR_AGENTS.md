# 远程使用 mlx-Yue2 生成音乐：Agent 执行说明书

本说明书自包含，面向没有本会话上下文的另一个 agent 或运维脚本。目标：从 Windows 或其他局域网电脑调用 Mac 上由 **YuE2 Mac Manager** 启动的 mlx-Yue2 HTTP 桥接，完成 **探活 → 提交 → 轮询 → 下载 → 排错**。文中 `192.168.1.81`、`8765` 均为示例值；实际地址、端口、Token 由调用方环境提供。

## 1. 适用场景

- Mac 本机已通过 YuE2 Mac Manager 安装 `mlx-Yue2-3B 8-bit CLI` 与项目虚拟环境，并启动了 HTTP 桥接服务。
- 生成设备是 Apple Silicon Mac；调用方可以是 Windows、Linux 或其他同局域网主机。
- 调用方只需要能发 HTTP 请求；无需 SSH，无需登录 Mac。桥接不是公网服务，没有 HTTPS、没有官方 WebUI。
- 每次生成由桥接拉起 `mlx-yue generate` 子进程；调用方负责串行提交、轮询状态并下载音频。

## 2. 前置条件（缺一不可）

1. Mac 端 10 项依赖中的必需项已就绪：uv、Python 3.12 arm64、git、`mlx-Yue` 仓库、`.venv`、AR 8-bit、NAR BF16、VAE、桥接脚本。ffmpeg 是可选项，只影响转录/转换，不影响桥接生成 FLAC。
2. Mac 端的 YuE2 Mac Manager 已启动 HTTP 桥接（“④ HTTP 桥接”显示运行中与 PID），或操作者用桥接脚本手动启动。未启动时任何请求都会连接失败。
3. 调用方与 Mac 网络可达：同一可信局域网、Mac 防火墙允许入站、桥接监听不是仅 `127.0.0.1`（GUI 默认 `0.0.0.0`）。
4. 已知实际 Token。GUI 首次运行随机生成并保存在 Mac 的 `~/mlx-Yue/.yue2_mac_manager/config.json`（默认权限 0600）；可在 GUI 桥接页查看/复制或向 Mac 操作者索取。不要猜测或使用示例 `change-me` 当真实 Token。
5. 调用方有可写本地目录保存下载文件。

## 3. 网络信息与健康检查

| 变量/占位符 | 示例默认值 | 说明 |
|---|---|---|
| `MLX_MAC_IP` / `$MacIp` | `192.168.1.81` | Mac 在局域网中的 IPv4 地址；不要照抄示例，用实际地址 |
| `MLX_PORT` / `$Port` | `8765` | GUI 默认桥接端口；若修改过以 GUI 或启动日志为准 |
| `MLX_TOKEN` / `$Token` | `<TOKEN>` | 运行中桥接的鉴权 Token；不要写入公开日志 |
| `MLX_BASE` / `$BaseUrl` | `http://192.168.1.81:8765` | `http://<MacIp>:<Port>`，不带尾部斜杠 |

- 健康检查：`GET /health`，**不需要 Token**。返回示例：

```json
{"ok": true, "service": "mlx-yue-http", "time": "2026-12-20T18:00:00+0800", "model": "/Users/<user>/mlx-Yue/models/mlx-Yue2-3B", "vae": "/Users/<user>/mlx-Yue/models/mlx-Yue2-3B-vae", "cli": ".../mlx-Yue/.venv/bin/mlx-yue", "auth_required": true}
```

- `/health` 200 只表示桥接收请求的 HTTP 线程在运行，不表示模型已加载或机器空闲；模型只在任务生成期间占用内存。
- `/health` 不校验 Token，但会暴露服务名与模型/CLI 路径；只应在可信局域网使用。
- PowerShell 探活：

```powershell
Invoke-RestMethod -Method Get -Uri "$BaseUrl/health" | ConvertTo-Json -Depth 5
```

## 4. API 端点说明

除 `/health` 外全部端点要求请求头 `X-API-Key: <TOKEN>`；也接受 `Authorization: Bearer <TOKEN>`。下文统一用 `X-API-Key`。错误响应 JSON 形如 `{"ok": false, "error": "..."}`。

| 方法 | 路径 | 鉴权 | 作用与成功响应 |
|---|---|---|---|
| GET | `/health` | 否 | 返回 `ok/service/time/model/vae/cli/auth_required`，200 |
| POST | `/generate` | 是 | 请求体 JSON `{style, lyrics, seed}`；成功 202 返回 `{"ok": true, "job_id": "<hex>", "status_url": "/status/<job_id>", "download_url": "/download/<job_id>"}`；`job_id` 为 32 位十六进制字符串 |
| GET | `/status/<job_id>` | 是 | 返回 `ok: true` 以及该任务字段：`job_id, status, created_at, updated_at, dir, style, lyrics, seed, log_tail`；运行/结束后还会有 `started_at, finished_at, command, returncode, error, audio_path, audio_name, audio_size` 中适用的字段。`log_tail` 是最近最多 200 行 CLI 输出数组。不存在 404 |
| GET | `/download/<job_id>` | 是 | 仅在任务 completed 且音频文件存在时 200 返回二进制流，`Content-Type: application/octet-stream`，`Content-Disposition: attachment; filename="<audio_name>"`；未就绪/无文件 409；不存在 404 |
| GET | `/jobs` | 是 | 返回 `{"ok": true, "jobs": [{"job_id", "status", "created_at", "updated_at", "audio_name"}, ...]}`；只有摘要，不是所有任务的完整状态。桥接进程重启后此内存列表清空，磁盘任务目录可能仍在 |

通用状态码：`400` 请求 JSON 无效、缺少 style/lyrics 或 seed 非整数；`401` Token 错误/缺失（`unauthorized`）；`404` 路径/任务不存在；`409` 音频未就绪；成功 `200`/`202`。没有删除任务、取消任务、列目录或远程安装的 HTTP 接口。

## 5. 提交格式

`POST /generate`，`Content-Type: application/json; charset=utf-8`，UTF-8 JSON 对象：

| 字段 | 类型 | 含义与限制 |
|---|---|---|
| `style` | string，必填 | 风格/人声/乐器/BPM 等提示词，服务端取 `str(value).strip()` 后必须非空；例：`Mandarin, warm female vocal, city pop, 96 BPM, electric piano, groovy bass` |
| `lyrics` | string，必填 | 要唱的歌词，取 `str(value).strip()` 后必须非空；可用换行分隔并放 `[Verse]`、`[Chorus]` 等段落标签；JSON 中必须正确转义换行 |
| `seed` | integer，可选，缺省 `0` | 整数，服务端 `int(value)` 解析；非整数（或不可转整数的值）返回 400。相同 style/lyrics/seed 用于复现实验；示例 `42` |

说明：桥接协议本身没有规定 style/lyrics 最大字符数或 seed 取值范围；不要虚构这些上限。过长/过难的内容可能由模型阶段失败或耗时很久。桥接把 `seed` 转为 int 后写入任务请求，CLI 实际的可接受范围以运行时反馈为准。未知额外字段被忽略。空请求体、非法 JSON、`style` 或 `lyrics` 为空/仅空白都会被拒。`bool` 等可被 `int()` 接受的值不在正常调用范围内，请显式传整数。

提交成功示例：

```json
{"ok": true, "job_id": "0123456789abcdef0123456789abcdef", "status_url": "/status/0123456789abcdef0123456789abcdef", "download_url": "/download/0123456789abcdef0123456789abcdef"}
```


### 可选扩展参数（与上游 mlx-Yue SongRequest/Sampling 对齐）

| 字段 | 类型 | 默认 | 含义与限制 |
|---|---|---|---|
| `cot` | string | `full` | 生成模式：`off`=直接生成、`melody`=旋律、`full`=生成 ABC 谱+音乐 |
| `abc` | string | 无 | 外部 ABC 谱，要求 `cot` 为 `melody` 或 `full`；与 `abc_path` 互斥 |
| `cfg_scale` | float | 无 | 引导强度，有限值且 `0 ≤ cfg_scale ≤ 20` |
| `instrumental` | boolean | `false` | 纯音乐开关；开启时 style/lyrics 可为空 |
| `id` | string | 无 | 文件名安全标识 `[A-Za-z0-9_.-]`，1–180 字符 |
| `max_duration` | number | 无 | 原 ComfyUI 工作流参数兼容别名，单位秒，范围 `(0, 3600]`；服务端按 25 帧/秒换算为 `semantic_sampling.max_tokens`（如 `60` → `1500`）。同时给了 `max_tokens` 时以 `max_tokens` 为准。上限而非保证时长 |
| `semantic_sampling` | object | 见上游默认 | 覆盖语义采样，键限 `temperature,top_p,top_k,repetition_penalty,penalty_window,min_tokens,max_tokens`；常用 `{"max_tokens":1500}` 控制长度（约 25 帧/秒，估算） |
| `abc_sampling` | object | 见上游默认 | 覆盖 ABC 阶段采样，字段同上 |

完整示例（纯音乐、约 60 秒）：

```json
{"style":"City Pop, upbeat, groovy bass", "lyrics":"", "seed":42, "cot":"full", "instrumental":true, "semantic_sampling":{"max_tokens":1500}}
```

旧版仅传 `style/lyrics/seed` 的请求完全兼容，行为不变（`cot=full`）。
## 6. 完整示例

### 6.1 PowerShell（Windows 推荐，探活→提交→轮询→下载）

先设置变量。`$Token` 从环境变量读取可避免写入命令历史：

```powershell
$MacIp = "192.168.1.81"       # 改成实际 Mac IP
$Port  = 8765                   # 改成实际端口
$Token = $env:MLX_TOKEN         # 推荐：事先把真实 Token 放入环境变量 MLX_TOKEN
if ([string]::IsNullOrWhiteSpace($Token)) { throw "请先设置环境变量 MLX_TOKEN 为实际 Token（不要用占位符）。" }
$BaseUrl = "http://${MacIp}:${Port}"
$OutDir  = "D:\music_downloads"  # 改成实际保存目录

# 1) 探活（不需要 Token）
$health = Invoke-RestMethod -Method Get -Uri "$BaseUrl/health"
if (-not $health.ok) { throw "桥接健康检查未返回 ok=true" }
$headers = @{ "X-API-Key" = $Token; "Accept" = "application/json" }

# 2) 提交（UTF-8 字节避免 Windows PowerShell 5.1 的中文编码问题）
$Style  = "Mandarin, warm female vocal, city pop, 96 BPM, electric piano, groovy bass"
$Lyrics = @"
[Verse]
夜色落在窗台
城市慢慢醒来

[Chorus]
跟着风跑起来
把烦恼都留在门外
"@
$Seed = 42
$payload = @{ style = $Style; lyrics = $Lyrics; seed = [int]$Seed } | ConvertTo-Json -Depth 5
$bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($payload)
$submit = Invoke-RestMethod -Method Post -Uri "$BaseUrl/generate" -Headers $headers `
  -ContentType "application/json; charset=utf-8" -Body $bodyBytes
$jobId = $submit.job_id
if ([string]::IsNullOrWhiteSpace($jobId)) { throw "POST /generate 未返回 job_id" }
Write-Host "已提交 job_id=$jobId"

# 3) 每 5 秒轮询，直到 completed / failed
while ($true) {
  Start-Sleep -Seconds 5
  try {
    $st = Invoke-RestMethod -Method Get -Uri "$BaseUrl/status/$jobId" -Headers $headers
  } catch {
    Write-Warning "轮询出现网络/HTTP 错误，稍后重试：$($_.Exception.Message)"; continue
  }
  $tail = if ($st.log_tail) { $st.log_tail[-1] } else { "" }
  Write-Host ("status={0} updated={1} {2}" -f $st.status, $st.updated_at, $tail)
  if ($st.status -eq "completed") { break }
  if ($st.status -eq "failed") {
    Write-Host ("error: " + $st.error)
    Write-Host ("log_tail 末尾:`n" + (($st.log_tail | Select-Object -Last 40) -join "`n"))
    throw "生成任务 failed，请按第 11 节排查，不要自动重复提交"
  }
}

# 4) 下载：使用 audio_name 的 basename；不存在则回退 <job_id>.flac；重名不覆盖
$name = if ($st.audio_name) { [System.IO.Path]::GetFileName(($st.audio_name -replace '\\','/')) } else { "$jobId.flac" }
if ([string]::IsNullOrWhiteSpace($name)) { $name = "$jobId.flac" }
if ([System.IO.Path]::GetExtension($name).ToLowerInvariant() -notin @('.flac','.wav','.mp3','.m4a','.ogg')) { $name = "$jobId.flac" }
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$dest = Join-Path $OutDir $name
if (Test-Path $dest) {
  $stem = [System.IO.Path]::GetFileNameWithoutExtension($name); $ext = [System.IO.Path]::GetExtension($name); $i = 1
  do { $dest = Join-Path $OutDir ("{0}-{1}{2}" -f $stem, $i, $ext); $i++ } while (Test-Path $dest)
}
Invoke-WebRequest -Method Get -Uri "$BaseUrl/download/$jobId" -Headers @{ "X-API-Key" = $Token } -OutFile $dest
$item = Get-Item -LiteralPath $dest
if ($item.Length -le 0) { throw "下载文件为空：$dest" }
Write-Host ("完成：{0}  {1} bytes" -f $item.FullName, $item.Length)
```

### 6.2 Python 3（仅标准库，跨平台推荐）

将以下脚本保存为 `mlx_yue_remote.py` 后运行，示例：`set MLX_MAC_IP=192.168.1.81`、`set MLX_PORT=8765`、`set MLX_TOKEN=<真实 Token>`、`set MLX_OUT=D:\music_downloads`，再执行 `python mlx_yue_remote.py`（PowerShell 用 `$env:MLX_TOKEN="..."`）。Linux/macOS 用 `export`。也可直接修改脚本顶部示例默认值，但不要把真实 Token 提交到公开仓库。

```python
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MAC_IP = os.environ.get("MLX_MAC_IP", "192.168.1.81")  # 示例默认值，改成实际 Mac IP
PORT = int(os.environ.get("MLX_PORT", "8765"))
TOKEN = os.environ.get("MLX_TOKEN", "<TOKEN>")             # 实际 Token；占位符会直接报错
OUT_DIR = Path(os.environ.get("MLX_OUT", "downloads"))
POLL_SECONDS = float(os.environ.get("MLX_POLL_SECONDS", "5"))  # 建议 5 秒，不要高频轰炸
MAX_WAIT_SECONDS = int(os.environ.get("MLX_MAX_WAIT", "7200"))  # 0=不设上限；按任务可调
STYLE = os.environ.get("MLX_STYLE", "Mandarin, warm female vocal, city pop, 96 BPM, electric piano, groovy bass")
LYRICS = os.environ.get("MLX_LYRICS", "[Verse]\n夜色落在窗台\n城市慢慢醒来\n\n[Chorus]\n跟着风跑起来\n把烦恼都留在门外")
SEED = int(os.environ.get("MLX_SEED", "42"))

if "<" in TOKEN or not TOKEN.strip():
    raise SystemExit("请先设置环境变量 MLX_TOKEN 为实际 Token，不要使用占位符。")
BASE = f"http://{MAC_IP}:{PORT}"
HEADERS = {"X-API-Key": TOKEN, "Accept": "application/json"}

def read_json(req, timeout=20):
    """返回 (http_status, dict)；HTTP 错误也尽量解析 JSON，401 等由调用方判断。"""
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        try:
            data = json.loads(body)
        except Exception:
            data = {"ok": False, "error": body[:300]}
        return exc.code, data
    except urllib.error.URLError as exc:
        raise SystemExit(f"无法连接 {BASE}：{exc.reason}。检查 Mac 桥接是否运行、IP/端口、防火墙、同一局域网。")

def api(method, path, payload=None, timeout=20):
    data = None
    headers = dict(HEADERS)
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    status, obj = read_json(req, timeout=timeout)
    if status == 401:
        raise SystemExit("401：Token 不匹配或缺失。核对 MLX_TOKEN 是否等于运行中桥接的 Token；改 Token 后需重启桥接。")
    if status not in (200, 202) or not obj.get("ok"):
        raise RuntimeError(f"{method} {path} 失败：HTTP {status} {obj}")
    return obj

def unique_destination(directory, filename):
    candidate = directory / filename
    if not candidate.exists():
        return candidate
    stem, suffix = candidate.stem, candidate.suffix
    i = 1
    while True:
        candidate = directory / f"{stem}-{i}{suffix}"
        if not candidate.exists():
            return candidate
        i += 1

def main():
    # 1) 探活（无 Token）
    status, health = read_json(urllib.request.Request(BASE + "/health", method="GET"), timeout=8)
    if status != 200 or not health.get("ok"):
        raise SystemExit(f"健康检查失败：HTTP {status} {health}")
    print("健康检查 OK：", {k: health.get(k) for k in ("service", "auth_required", "time")})

    # 2) 提交前检查是否已有活动任务，避免并发；桥接不强制排队，需调用方自觉。
    jobs = api("GET", "/jobs").get("jobs", [])
    active = [j for j in jobs if j.get("status") in ("queued", "running")]
    if active:
        raise SystemExit(f"已有活动任务，拒绝并行提交：{active}。等待其完成后再提交。")

    # 3) 提交
    submitted = api("POST", "/generate", {"style": STYLE, "lyrics": LYRICS, "seed": int(SEED)})
    job_id = submitted["job_id"]
    print("已提交 job_id=", job_id, "status=", submitted.get("status", "queued"))

    # 4) 轮询
    started = time.monotonic()
    status_obj = None
    while True:
        try:
            status_obj = api("GET", "/status/" + urllib.parse.quote(job_id, safe=""))
        except RuntimeError as exc:
            print("轮询返回错误，保留 job_id 稍后重试：", exc, file=sys.stderr)
        except SystemExit:
            raise
        except Exception as exc:
            print("轮询暂时失败，稍后重试：", repr(exc), file=sys.stderr)
        if status_obj:
            state = status_obj.get("status")
            tail = (status_obj.get("log_tail") or [])[-1:] 
            print(f"[{time.strftime('%H:%M:%S')}] status={state} updated={status_obj.get('updated_at')} {tail[0] if tail else ''}".rstrip())
            if state == "completed":
                break
            if state == "failed":
                print("任务 failed。error=", status_obj.get("error"), file=sys.stderr)
                print("log_tail 末尾：", file=sys.stderr)
                print("\n".join((status_obj.get("log_tail") or [])[-40:]), file=sys.stderr)
                raise SystemExit(2)
        if MAX_WAIT_SECONDS > 0 and time.monotonic() - started > MAX_WAIT_SECONDS:
            print(f"等待超过 {MAX_WAIT_SECONDS} 秒仍未完成，保留 job_id={job_id}，可继续查询 /status/{job_id}，不要自动重新提交。", file=sys.stderr)
            raise SystemExit(3)
        time.sleep(POLL_SECONDS)

    # 5) 下载到指定目录：audio_name 只取 basename，重名加序号，写 .part 后原子改名
    raw_name = str(status_obj.get("audio_name") or "")
    name = os.path.basename(raw_name.replace("\\", "/"))
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip().strip(".") or f"{job_id}.flac"
    if Path(name).suffix.lower() not in (".flac", ".wav", ".mp3", ".m4a", ".ogg"):
        name = f"{job_id}.flac"
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    dest = unique_destination(OUT_DIR, name)
    part = dest.with_name(dest.name + ".part")
    req = urllib.request.Request(BASE + "/download/" + urllib.parse.quote(job_id, safe=""), headers={"X-API-Key": TOKEN}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=600) as resp, open(part, "wb") as fh:
            total = 0
            while True:
                chunk = resp.read(1024 * 64)
                if not chunk:
                    break
                fh.write(chunk); total += len(chunk)
        if total <= 0:
            raise RuntimeError("下载内容为空")
        os.replace(part, dest)
    except urllib.error.HTTPError as exc:
        try: part.unlink()
        finally: pass
        raise SystemExit(f"下载失败 HTTP {exc.code}：{exc.read().decode('utf-8', errors='replace')[:300]}")
    except Exception:
        if part.exists(): part.unlink()
        raise
    print(f"下载完成：{dest.resolve()}（{dest.stat().st_size} bytes）")

if __name__ == "__main__":
    main()
```

### 6.3 curl（可选，适合脚本片段）

```bash
export MLX_BASE="${MLX_BASE:-http://192.168.1.81:8765}"   # 示例默认值，改成实际 http://<MacIp>:<Port>
export MLX_TOKEN="${MLX_TOKEN:-}"                           # 从环境读取真实 Token，不要把值写进脚本
: "${MLX_TOKEN:?请先导出 MLX_TOKEN}"

# 探活（无需 Token）
curl -fsS "$MLX_BASE/health"
# 任务列表
curl -fsS -H "X-API-Key: $MLX_TOKEN" "$MLX_BASE/jobs"
# 提交：request.json 为 {"style":"...","lyrics":"...","seed":42} 的 UTF-8 文件
curl -fsS -X POST -H "X-API-Key: $MLX_TOKEN" -H "Content-Type: application/json; charset=utf-8" --data-binary @request.json "$MLX_BASE/generate"
# 查询/下载：把 <JOB_ID> 替换为实际返回值
curl -fsS -H "X-API-Key: $MLX_TOKEN" "$MLX_BASE/status/<JOB_ID>"
curl -fsS -H "X-API-Key: $MLX_TOKEN" -o "<本地保存路径>/audio.flac" "$MLX_BASE/download/<JOB_ID>"
```

## 7. 轮询策略

- 提交成功后保存 `job_id`，用它查 `GET /status/<job_id>`。
- 建议首次等待 2–5 秒，之后每 **5 秒**（范围 3–10 秒）查询一次；不要小于 1 秒高频轮询，更不要每个请求都重新提交。单次可能运行数分钟到数十分钟，取决于 Mac 型号、歌曲长度、内存压力；调用方应设合理总等待上限或人工监控，超时只保留 `job_id` 继续查，不自动重复 POST。
- `status` 值：`queued` 已入队、后台线程即将/尚未拉起 CLI；`running` 正在生成；`completed` 成功且有音频；`failed` 失败。`completed`/`failed` 后不再需要轮询该任务。
- 进度观察：`log_tail` 是最近最多 200 行 `mlx-yue` 输出，常包含 token 采样进度与耗时；完整日志在 Mac `~/mlx-Yue/mlx_yue_server_jobs/<job_id>/run.log`，任务请求 `request.json`、状态 `status.json` 与输出目录 `output/` 同在该任务目录。
- 失败：读状态里的 `error`（例如退出码非 0、未找到音频、异常 repr），取 `log_tail` 最后 20–50 行报告原始错误。常见为模型/VAE 路径错、缺权重、CLI 不存在、内存不足、`--offline` 下试图联网、非法输入导致 CLI 拒绝。保留完整 job_id 与日志，不要吞掉错误后自动重试。
- 瞬时网络错误可有限退避重试查询（例如连续 3–5 次失败后停止并告警）；如果拿到 `404` 且此前桥接重启过，内存任务记录已丢失，`/download` 也不可用；可检查 Mac 任务磁盘目录，必要时在确认 Mac 空闲后重新提交一次。401 不应重试，需修正 Token。

## 8. 下载策略

- 只有 `status == completed` 才调用 `GET /download/<job_id>`；未完成/没有可下载文件会得到 409 `audio not ready`。
- 文件名优先取状态里的 `audio_name`（桥接选出的最新音频，通常为 `.flac`）；也兼容 `Content-Disposition` 的 `filename`。只取 basename：把反斜杠统一为 `/` 后取最后一段，去掉控制字符与路径穿越，空名/无扩展名时回退 `<job_id>.flac`，只接受音频扩展名 `.flac .wav .mp3 .m4a .ogg`。
- 保存到调用方指定的本地目录（示例 `D:\music_downloads` 或 `MLX_OUT`）；目录不存在先创建。目标重名时在扩展名前加 `-1`、`-2`…，不要覆盖已有作品；先写 `<文件名>.part`，成功且总字节数 > 0 再原子改名，失败删除临时文件。
- 下载流 `Content-Type: application/octet-stream`，不是 JSON；不要用 `Invoke-RestMethod` 处理二进制。可用 `Invoke-WebRequest -OutFile`、Python 流式写入或 `curl -o`。
- 完成后核对文件大小与状态里的 `audio_size`（若存在）一致、文件非空；需要更严格可检查 FLAC 文件头 `fLaC` 或用本机 ffprobe 检查。

## 9. 安全限制

- 只允许在**可信局域网**使用：HTTP 明文传输，Token 与歌词均为明文经过网络；不要把端口映射到公网、不要做公网反向代理、不要发给不可信网络。
- 除 `/health` 外始终带 Token；Token 不写入公开日志、脚本仓库、截图、聊天群或命令行参数明文。用环境变量/秘密管理器传递；日志中如出现 `X-API-Key`、`Authorization`、`MLX_YUE_TOKEN` 必须脱敏。调用失败时只输出状态码与通用原因，不打印请求头原值。
- `/health` 不需要鉴权且会暴露 Mac 上的路径信息，不要公开暴露该端口。
- 任何拿到有效 Token 的调用方都能消耗 Mac 的 CPU/GPU/内存/磁盘；桥接没有速率限制、配额、用户隔离。不要在 Mac 上有人使用重要工作或内存紧张时提交。
- 改 Token 在 Mac GUI 重启桥接后生效，旧 Token 立即失效；怀疑泄露立即更换并重启。不要尝试暴力猜测 Token。
- 调用方只读生成的音频并保存到自己的目录；不要通过本 HTTP API 删除 Mac 文件，API 不提供该能力。

## 10. 并发限制

- **同一时间只跑一个生成任务**。mlx-Yue2 推理峰值内存可达约 10 GiB，16GB Mac 并发多个任务容易内存打满、交换抖动、OOM 或系统卡死。
- 桥接服务器自身不强制并发上限；Mac 上的 YuE2 Mac Manager 只约束它自己界面的提交按钮。远程调用方必须在 POST 前 `GET /jobs` 检查 `queued`/`running`；若已有活动任务，等待其完成/失败后再提交。多调用方需要外部约定操作者/锁，不要同时抢提交。
- Mac GUI 的生成测试若正在跑，也可能出现在 `/jobs`；同样要等待。不要通过重复 POST 来“加速”或覆盖卡住的任务。远程 API 没有取消/终止接口；如确需处理，由 Mac 本机操作者在 GUI/系统处理。
- 建议生成任务期间不要同时在 Mac 上跑其他大型推理/编译/内存密集程序。

## 11. 常见错误与排查

| 现象 | 可能原因 | 排查步骤与处理 |
|---|---|---|
| 连接被拒绝/超时/无法连接 | 桥接未启动；IP 或端口错；不是同一局域网；macOS 防火墙；监听地址仅 `127.0.0.1` | 先确认 Mac GUI 桥接运行；在 Mac 本机 `curl -fsS http://127.0.0.1:<Port>/health`；Mac 执行 `lsof -nP -iTCP:<Port> -sTCP:LISTEN` 看监听；确认调用方能 ping/路由到 Mac IP；防火墙允许入站或改用同网段/正确地址。有限重试后停止，不无限刷。 |
| HTTP 401 `unauthorized` | 缺 `X-API-Key`；Token 错/有空白；Mac 改 Token 重启过；误用了旧 `change-me` | 核对运行中 GUI 的 Token 与 `$Token`/`MLX_TOKEN` 一致；请求头名字精确为 `X-API-Key`，或 `Authorization: Bearer <TOKEN>`；health 响应 `auth_required` 应为 true。修正后重试一次；不要暴力枚举。 |
| POST 400 `style and lyrics are required` / `seed must be integer` / `invalid json` | 字段缺失、空串、非 UTF-8 编码、seed 非整数 | 确认 JSON UTF-8；`style`、`lyrics` 去空白后非空；seed 传整数（42 而非字符串/小数）；PowerShell 用 `[Text.Encoding]::UTF8.GetBytes($payload)` 发字节。 |
| POST 返回正常但任务 `failed` | CLI 退出码非 0、模型/VAE/CLI 路径错、缺权重、内存不足、输入导致错误 | 读 `/status/<job_id>` 的 `error` 与 `log_tail`；Mac 查看 `~/mlx-Yue/mlx_yue_server_jobs/<job_id>/run.log` 尾部；确认日志中实际命令的 `--model`、`--vae`、CLI 路径。修复由 Mac 本机 GUI 完成，远程调用方报告原始错误不要自动重交。 |
| `error` 或日志提示模型/VAE 路径错、文件不存在、缺 safetensors | Mac 模型未下完整或被移动到别处；配置路径与磁盘不一致 | Mac 运行 `ls -lh ~/mlx-Yue/models/mlx-Yue2-3B/ar-8bit.safetensors ~/mlx-Yue/models/mlx-Yue2-3B/ar-bf16.safetensors ~/mlx-Yue/models/mlx-Yue2-3B/nar-bf16.safetensors ~/mlx-Yue/models/mlx-Yue2-3B-vae/model.safetensors ~/mlx-Yue/models/mlx-Yue2-3B-vae/config.json`；在 GUI 依赖页重新下载/检查；确认桥接使用 GUI 保存的 `MLX_YUE_MODEL`、`MLX_YUE_VAE` 后重启。远程调用方无法直接改 Mac 环境。 |
| `Converted directory has missing or unexpected files: missing=[...], unexpected=[...]` | 模型目录被上游严格校验拒绝：缺 `ar-bf16.safetensors` 或许可证文件，或多出 `.DS_Store`、`.cache/`、`vae/` 子目录 | 缺文件：在 GUI 依赖页重新下载 AR 8-bit（会拉取 `conversion.json` 声明的完整文件集）。多文件：GUI 启动桥接或提交生成时会自动清理；仍失败则 Mac 上执行 `find ~/mlx-Yue/models/mlx-Yue2-3B -name .DS_Store -delete` 并删除 `~/mlx-Yue/models/mlx-Yue2-3B/.cache`。**VAE 必须位于 `models/mlx-Yue2-3B-vae`（模型目录之外）**，放在 `models/mlx-Yue2-3B/vae` 会被判定为 unexpected 子目录。 |
| `ValueError: Memory budget must exceed 5 GiB and leave 4 GiB OS headroom` | 上游默认 `--memory-budget-gib 16`，但要求 `> 5` 且 `≤ 总内存 − 4`；16GB 机器上限只有 12 GiB，用默认值直接被拒 | 由 Mac 操作者在 GUI「HTTP 桥接 → 内存预算」设置（留空 = 自动，16GB 机器推荐 10）并**重启桥接**；也可用环境变量 `MLX_YUE_MEMORY_BUDGET_GIB=10`。参考：8GB 内存不足、16GB 推荐 10（上限 12）、32GB 推荐 16（上限 28）、64GB 推荐 16（上限 60）。 |
| `MemoryError: System memory pressure is not normal (level=2)` | macOS 内存压力处于警告级（level=2），上游在加载 NAR 声学模型时熔断。16GB 机器同时要装 BF16 AR (4.33GB) + NAR (2.93GB)，峰值约 7.3 GiB | Mac 侧：关闭占内存的其他程序（浏览器大量标签、IDE、其他模型程序）；把「内存预算」调小到 9–10 并重启桥接；清理旧输出音频与任务目录。压力值可在 Mac 上用 `sysctl -n kern.memorystatus_vm_pressure_level` 查看（1=正常，2=警告，4=严重）。处理后由调用方**重新提交一次**，不要在失败任务上重试下载。 |
| `RuntimeError: AC power is required for an acceptance benchmark` | 未接电源，上游要求插电 | 插上电源后重试；或由 Mac 操作者取消 GUI「HTTP 桥接 → 生成电源要求」的勾选并重启桥接（可电池供电，但可能降频、变慢或中途休眠）。 |
| 任务报 `System memory pressure is not normal (level=2)` | macOS 内存压力处于警告级；上游严格要求等级为 1 | 由 Mac 操作者在 GUI「HTTP 桥接 → 内存压力上限」选择 2（允许警告）或 4（允许严重）并**重启桥接**；同时建议调小内存预算、释放其他占内存程序。也可只把「内存预算」调小后重试。**远程调用方无法直接改 Mac 设置。** |
| 桥接日志已打印 `MEMORY_BUDGET_GIB:`，任务仍报内存错误 | 桥接进程未重启，仍使用旧环境变量与旧预算 | 在 GUI「HTTP 桥接」点「停止桥接」再「启动桥接」；确认日志开头的 `MEMORY_BUDGET_GIB` 与界面设置一致。桥接启动时还会自动把项目目录里过期的 `mlx_yue_http_server.py` 同步为内置副本，日志出现「检测到桥接脚本为旧版本，已自动更新为内置副本」即说明脚本已同步。 |
| 端口占用/桥接启动失败 | 已有服务或未知进程占用 `<Port>` | Mac 执行 `lsof -nP -iTCP:<Port> -sTCP:LISTEN`；GUI 会提示占用且不会杀未知进程。确认是旧桥接则从 GUI 停止，或选其他端口在 GUI 重启并把调用方 `MLX_PORT` 改为新端口；不要随意 kill 未知进程。 |
| Mac 本机 health OK，但另一台电脑不通 | macOS 防火墙阻止入站；监听 127.0.0.1；IP 变化；局域网隔离/不同 Wi-Fi 段 | Mac“系统设置 → 网络 → 防火墙”允许 Python/虚拟环境或对应入站；确认 GUI 监听 `0.0.0.0` 且显示局域网地址；Mac `ipconfig getifaddr en0` 查实际 IP；用另一台设备 `curl -v http://<MacIp>:<Port>/health`。只在可信网络开放。 |
| HTTP 404 `job not found` / `not found` | job_id 拼错；桥接重启导致内存任务表清空；路径错 | 核对 `job_id` 与 `/jobs`；若桥接重启，旧任务不能再经 API 查询/下载，但磁盘 `~/mlx-Yue/mlx_yue_server_jobs/<job_id>/output` 可能仍有音频。确认 Mac 空闲后重新提交新任务。 |
| HTTP 409 `audio not ready` | 任务未 completed 或音频文件不存在 | 再查 `/status` 等到 completed 且有 `audio_name`/`audio_size`；仍 409 则在 Mac 查看任务 `output/` 与 `run.log`，报告 Mac 操作者。 |
| 下载中断/文件不完整 | 网络中断、客户端超时过短、磁盘满 | 检查本地磁盘与剩余空间；删除 `.part` 后对同一 job 重试下载，已生成音频仍保留在 Mac；不要重新提交生成任务；校验大小与音频可播放性。 |
| 任务长时间 `queued`/`running` 无进展 | 模型仍在采样（可能很慢）；内存压力换页；CLI 卡住；日志尾部看真实进度 | 看 `log_tail` 是否持续更新与时间；确认只有一个任务、Mac 内存/交换与 GUI 状态；不要因短时间无响应重复提交。必要时由 Mac 操作者处理，本 API 无终止端点。 |

## 11.1 提交前预检（建议执行一次）

在 Mac 端完成配置后，可在提交任务前先让 Mac 操作者跑一次自检，避免把失败留到提交后才发现：

```bash
cd ~/mlx-Yue
source .venv/bin/activate
mlx-yue doctor --model ~/mlx-Yue/models/mlx-Yue2-3B --vae ~/mlx-Yue/models/mlx-Yue2-3B-vae --verify-hashes
```

同时确认系统状态：

```bash
sysctl -n kern.memorystatus_vm_pressure_level   # 1=正常 2=警告 4=严重
sysctl -n hw.memsize                                # 物理内存，用于核对内存预算
```

桥接自身的健康检查与预算可在 GUI「HTTP 桥接」页确认，或看 `bridge.log` 开头的 `MEMORY_BUDGET_GIB` 与 `REQUIRE_AC` 两行。

## 12. 完成后行为

- 任务完成后桥接后台线程把状态写为 `completed`，保存 `audio_name/audio_path/audio_size/returncode` 等，并通过 `/download/<job_id>` 提供音频直到桥接进程退出或文件被 Mac 本机删除。
- `mlx-yue generate` 是**一次性子进程**：生成成功或失败后进程自动退出，macOS/MLX 自动释放模型与中间张量内存；桥接本身不加载模型、不占模型内存。**不需要关闭 mlx-Yue2，也没有“关闭模型”调用**。桥接会继续运行等待下一个请求，你可稍后提交新任务。
- 下载完成后即可在调用方本机使用音频（FLAC 常用于无损保存；ffmpeg 可选用于转码）。
- 任务记录只保存在桥接进程内存与 Mac 任务目录中；Mac 桥接停止/重启后 `/jobs` 与 `/status` 不再包含旧任务，但磁盘输出文件不自动删除。需要保留结果请及时下载到调用方。

## 12.1 锁屏与休眠期间的可用性

Mac 锁屏后桥接**进程不会退出**（独立会话启动），`/health` 仍可访问；但 macOS 在空闲一段时间后会进入系统睡眠，
此时 CPU 被挂起，已提交的任务会停留在 `queued` 直到机器被唤醒。

为避免这一点，YuE2 Mac Manager 在**启动桥接时同时拉起 `caffeinate`**，阻止系统空闲自动睡眠：

- 桥接日志会出现：`已启用 caffeinate -d 防休眠（PID …）`；
- 停止/重启桥接时该防休眠进程会一并关闭；
- `caffeinate` 只能阻止**空闲自动睡眠**，无法阻止：合盖休眠、手动睡眠（Apple 菜单 → 睡眠）、关机。

因此：

| 场景 | 远程调用方预期 |
|---|---|
| 仅锁屏（未睡眠） | 完全正常，任务照常排队与执行 |
| 锁屏且系统保持唤醒（已启用 caffeinate） | 正常，任务不会卡在 `queued` |
| 合盖 / 手动睡眠 / 关机 | 任务会挂起直到唤醒；`/status` 长时间停在 `queued` 即属此情况 |

若轮询发现任务长时间 `queued` 且 `log_tail` 无输出，先确认 Mac 是否处于睡眠状态，再让 Mac 操作者唤醒或保持唤醒后重试。
## 13. 一页式agent检查清单

1. 设置 `$BaseUrl`（或 Python `BASE`）与 Token；确认 Token 不是占位符，不打印 Token。
2. `GET /health` 应为 200 且 `ok=true`；失败查连接/防火墙，不要提交。
3. `GET /jobs` 确认无 `queued`/`running`；有则等待，不并发。
4. `POST /generate` 带 `style/lyrics/seed`，记录返回的 `job_id`；不要重复 POST。
5. 每约 5 秒 `GET /status/<job_id>`；completed 停，failed 读 `error/log_tail` 报告并停。
6. completed 后 `GET /download/<job_id>`，文件名取 `audio_name` basename/回退 `<job_id>.flac`，保存到指定目录且不覆盖，校验非空。
7. 完成后无模型残留占用；不要尝试关闭模型，不需要重启桥接。
