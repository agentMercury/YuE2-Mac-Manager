# mlx-Yue2-3B 8-bit CLI 远程使用方案（HTTP 桥接）

目标：在远端 Mac 上跑 `mlx-Yue2-3B 8-bit CLI`，本机通过 HTTP 提交 style/lyrics/seed，查询状态，下载音频。

已检查：`192.168.1.81:22` 当前不通，所以没有 SSH 方案。下面采用 HTTP 桥接。

---

## 文件

- 桥接服务端脚本：`D:\workspace\douyin\daily-bgm\mlx_yue_http_server.py`
- 把它复制到远端 Mac，例如：`~/mlx-Yue/mlx_yue_http_server.py`

---

## 一、在远端 Mac 上启动服务

先确认你已按前面步骤装好：

```bash
cd ~/mlx-Yue
source .venv/bin/activate
export MLX_ENABLE_TF32=0
mlx-yue doctor
```

设置模型路径和 token：

```bash
export MLX_YUE_MODEL="$HOME/mlx-Yue/models/mlx-Yue2-3B"
export MLX_YUE_VAE="$HOME/mlx-Yue/models/mlx-Yue2-3B/vae"
export MLX_YUE_CLI="mlx-yue"
export MLX_YUE_TOKEN="change-me"
```

启动桥接服务：

```bash
python mlx_yue_http_server.py --host 0.0.0.0 --port 8765
```

看到类似输出即成功：

```text
MODEL: /Users/.../models/mlx-Yue2-3B
VAE: /Users/.../models/mlx-Yue2-3B/vae
CLI: mlx-yue
TOKEN: set
Listening: http://0.0.0.0:8765
```

---

## 二、本机测试连通

```bash
curl -s http://192.168.1.81:8765/health
```

应返回：

```json
{
  "ok": true,
  "service": "mlx-yue-http",
  "auth_required": true
}
```

---

## 三、提交生成任务

Windows PowerShell 推荐写法：

```powershell
$body = @{
  style = "Mandarin, warm female vocal, city pop, 96 BPM, electric piano, groovy bass"
  lyrics = "[Verse]`n夜色落在窗台`n城市慢慢醒来`n`n[Chorus]`n跟着风跑起来`n把烦恼都留在门外"
  seed = 42
} | ConvertTo-Json -Depth 5

$resp = Invoke-RestMethod `
  -Method Post `
  -Uri "http://192.168.1.81:8765/generate" `
  -Headers @{ "X-API-Key" = "change-me" } `
  -ContentType "application/json; charset=utf-8" `
  -Body $body

$resp | ConvertTo-Json -Depth 5
```

返回示例：

```json
{
  "ok": true,
  "job_id": "xxxxxxxxxxxxxxxx",
  "status_url": "/status/xxxxxxxxxxxxxxxxxxxxxxxx",
  "download_url": "/download/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
}
```

保存返回的 `job_id`。

---

## 四、查询状态

PowerShell：

```powershell
$jobId = "上一步返回的 job_id"

Invoke-RestMethod `
  -Uri "http://192.168.1.81:8765/status/$jobId" `
  -Headers @{ "X-API-Key" = "change-me" } | ConvertTo-Json -Depth 6
```

状态值：

- `queued`：排队中（当前桥接服务不限制并发，但不建议并发）
- `running`：正在生成
- `completed`：完成
- `failed`：失败

`log_tail` 里是 `mlx-yue` 的最新输出，可以看到进度。

---

## 五、下载音频

PowerShell：

```powershell
$jobId = "上一步返回的 job_id"
$out = "D:\workspace\douyin\daily-bgm\music_out\mlx-$jobId.flac"

Invoke-WebRequest `
  -Uri "http://192.168.1.81:8765/download/$jobId" `
  -Headers @{ "X-API-Key" = "change-me" } `
  -OutFile $out

Get-Item $out | Select-Object FullName,Length
```

---

## 六、列出所有任务

```powershell
Invoke-RestMethod `
  -Uri "http://192.168.1.81:8765/jobs" `
  -Headers @{ "X-API-Key" = "change-me" } | ConvertTo-Json -Depth 5
```

---

## 七、启动为后台服务（可选）

用 `tmux`：

```bash
tmux new -s mlxyue
cd ~/mlx-Yue
source .venv/bin/activate
export MLX_ENABLE_TF32=0
export MLX_YUE_MODEL="$HOME/mlx-Yue/models/mlx-Yue2-3B"
export MLX_YUE_VAE="$HOME/mlx-Yue/models/mlx-Yue2-3B/vae"
export MLX_YUE_CLI="mlx-yue"
export MLX_YUE_TOKEN="change-me"
python mlx_yue_http_server.py --host 0.0.0.0 --port 8765
```

离开但保持运行：

```bash
Ctrl-b d
```

重新进入：

```bash
tmux attach -t mlxyue
```

---

## 八、安全提醒

- `/health` 不需要 token，其他接口都需要 `X-API-Key`。
- 只建议在可信局域网使用。
- 不要把 `8765` 端口映射到公网。
- 如果长期运行，换掉 `change-me` 这个 token。
- 如果 macOS 防火墙提示是否允许 Python 入站，选择允许。

---

## 九、故障排查

### 1. `curl /health` 不通

在 Mac 上检查：

```bash
lsof -nP -iTCP:8765 -sTCP:LISTEN
```

本机检查：

```bash
curl -v http://192.168.1.81:8765/health
```

### 2. token 错误

确认请求头是：

```text
X-API-Key: change-me
```

脚本也支持 `Authorization: Bearer <token>`。

### 3. 提交后任务 failed

在 Mac 上看：

```bash
cat ~/mlx-Yue/mlx_yue_server_jobs/<job_id>/run.log
```

或者本机查询 status 接口的 `log_tail`。

### 4. 模型路径错

在 Mac 上确认：

```bash
ls ~/mlx-Yue/models/mlx-Yue2-3B/ar-8bit.safetensors
ls ~/mlx-Yue/models/mlx-Yue2-3B/vae
```

---

## 十、这个方案的边界

- 这是自定义 HTTP 桥接，不是 mlx-Yue 官方功能。
- 没有官方 WebUI。
- 不建议并发多个任务，16GB Mac 会把内存打满。
- 本机可按 ComfyUI 风格远程调用它：提交、轮询、下载。