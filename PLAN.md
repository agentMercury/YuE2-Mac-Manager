# YuE2 Mac Manager 计划书（面向执行 Agent，目标目录已调整）

## 0. 计划书位置与目录约定

- 计划书落盘位置：`D:\workspace\YuE2MacManager\PLAN.md`
- 所有新建交付物目标目录：`D:\workspace\YuE2MacManager`
- 执行 agent 不得再把本项目新文件写入 `D:\workspace\douyin\daily-bgm\mac-gui`。
- 现有的 `D:\workspace\douyin\daily-bgm\mlx_yue_http_server.py` 和 `mlx-yue-http-bridge-guide.md` 只作为参考资料或源模板；如果 GUI 需要内置桥接脚本，应复制到 `D:\workspace\YuE2MacManager`。

目标目录结构：

```text
D:\workspace\YuE2MacManager\
├── PLAN.md                       # 本计划书
├── yue2_mac_manager.py           # Tkinter GUI 主程序，单文件优先
├── build_mac_app.sh              # Mac 上一键构建 .app 和 .dmg
├── requirements-dev.txt          # 构建期依赖，如 pyinstaller；可选
├── README.md                     # Mac 上运行、构建、安装、卸载说明
├── REMOTE_USAGE_FOR_AGENTS.md    # 面向 agent 的远程使用说明书
├── mlx_yue_http_server.py        # 内置桥接脚本副本（从现有脚本复制）
├── mlx-yue-http-bridge-guide.md  # 桥接说明副本（可选）
└── tests\
    └── smoke_check.py            # 静态/结构自检脚本
```

---

## 1. 文档目的

本计划书用于交给后续执行 agent 实现。它不是普通需求描述，而是实现决策文档。执行 agent 应按本计划直接创建源码、测试脚本、构建脚本和说明书，不要重新讨论大方向，除非遇到本计划未覆盖且与用户确认过的事实冲突。

本计划覆盖：

1. 为什么做这个 GUI；
2. 为什么从 ComfyUI YuE2 int8 切到 mlx-Yue2-3B 8-bit CLI；
3. 为什么取消“启动/关闭 mlx-Yue2”功能；
4. GUI 形态、运行位置、权限、依赖粒度；
5. 国内镜像源支持；
6. DMG / `.app` 打包；
7. 开发完成后必须输出的面向 agent 远程使用说明书；
8. 详细实现结构、数据流、验收标准与边界。

---

## 2. 背景与前因后果

### 2.1 原始问题

用户希望利用局域网内另一台 ComfyUI 电脑生成高质量音乐。后续确认远端是 macOS 上的 Comfy Desktop / ComfyUI，局域网 IP 为 `192.168.1.81`，ComfyUI 端口 `8188`。

此前已实测通过 ComfyUI 原生 YuE2 int8 模型生成一首约 52.88 秒音频：

- `prompt_id`: `789e65be-f943-4dc0-ba46-00a4aa6da4a7`
- 总耗时：`00:36:27`
- 模型：`yue2_3b_int8_convrot.safetensors`
- 设备：`mps`
- 输出：`daily-bgm-2026-12-20_00001.flac`
- 输出路径：`/Users/yanghan/ComfyUI-Shared/output/audio/daily-bgm-2026-12-20_00001.flac`

日志显示：

- `YuE2 ABC sampling` 约 `1 token/s`；
- `YuE2 music sampling` 约 `1.1～1.34 s/token`；
- 量化算子中大量是 `emulated ops`，`Native ops` 基本为空；
- 所以 CPU 不满、GPU 占用显示低，但任务仍在推进。

判断：ComfyUI 的 YuE2 int8 safetensors 在 macOS MPS 上可用但效率低；M1 Pro 能跑 AI，但这个模型/后端组合在 Mac 上不是最佳路线。

### 2.2 为什么切到 mlx-Yue2-3B 8-bit CLI

调研确认：

- `mlx-Yue2-3B` 是 Apple Silicon 原生 MLX 实现；
- 8-bit AR 权重约 `2.66 GB`，BF16 AR 约 `4.33 GB`；
- 官方在 M3 Max 上给的 AR 速度：BF16 约 `59.4 tokens/s`，8-bit 约 `83.1 tokens/s`；
- 官方 32-step 全曲 NAR（约 170 秒音频）耗时 `186.94 s`；
- 官方峰值内存约 `10.2 GiB`。

与当前 ComfyUI int8/MPS 方案相比，mlx-Yue2 8-bit CLI 是真正为 Apple Silicon 准备的路径。

速度预估（写说明书时也这样表述，不要当作保证）：

- AR/ABC 阶段可能快一个数量级以上；
- 端到端在 M1 Pro 16GB 上保守预计快 `2～6 倍`；
- 不应用 M3 Max 的 `83 tokens/s` 直接估算 M1 Pro 全流程；
- 准确数据必须在 Mac 上对同一 style/lyrics/seed 做实测。

### 2.3 为什么取消“启动/关闭 mlx-Yue2”功能

用户曾要求软件增加“启动/关闭 mlx-Yue2”。经解释确认：

- mlx-Yue2 CLI 没有常驻模型服务；
- 每次 `mlx-yue generate` 才会启动进程、加载模型；
- 生成完成后进程自动退出，macOS 自动释放模型内存；
- 没有任务时模型不占内存；
- HTTP 桥接服务只是收请求并拉起 CLI 子进程，不常驻加载模型。

因此第一版不做“启动/关闭 mlx-Yue2 常驻模型”按钮，也不做模型热加载/卸载。执行 agent 必须避免实现该能力。

GUI 中仍保留：

- `启动 HTTP 桥接` / `停止 HTTP 桥接`；
- `开始生成测试`；
- 输出目录与任务状态展示。

第一版不做“终止当前生成任务”，除非用户后续明确要求。

---

## 3. 已确认决策

用户已确认：

1. GUI 形态：Tkinter 原生窗口。
2. 运行位置：Mac 本机直接运行。
3. 操作权限：允许真实执行安装、卸载、删除目录、启停服务；危险操作必须二次确认。
4. 依赖粒度：按 10 项展示，可单项安装/卸载，也支持一键安装全部/一键卸载全部。
5. 国内网络环境：需要默认使用国内镜像源，并支持配置/测试/回退官方源。
6. 打包形式：用户希望做成 DMG 拖拽安装形式；交付 GUI 源码 + Mac 一键构建脚本，生成 `.app` 和 `.dmg`。
7. 不实现“启动/关闭 mlx-Yue2 常驻模型”功能，因为 CLI 任务结束会自动退出并释放内存。
8. 开发完成后，必须写一份面向 agent 的远程使用 mlx-Yue2 生成音乐说明书。
9. 所有新建交付物目标目录改为 `D:\workspace\YuE2MacManager`。

---

## 4. 目标与成功标准

目标：在 macOS 上提供一个可运行、可打包为 DMG 的 Tkinter GUI 程序，管理 `mlx-Yue2-3B 8-bit CLI` 的完整生命周期，并集成 HTTP 桥接、国内镜像、依赖管理、输出目录管理、卸载管理。

成功标准：

1. Mac 用户可运行 `yue2_mac_manager.py` 打开原生窗口。
2. 可展示 10 个依赖项状态、路径、版本、占用空间。
3. 每项依赖可单独安装/卸载/删除；危险操作有二次确认。
4. 支持一键安装全部必需项；ffmpeg 为可选项，默认不强制安装。
5. 支持一键卸载，按勾选范围删除项目文件、模型、输出、虚拟环境、桥接脚本。
6. 支持国内镜像配置：PyPI、Hugging Face、GitHub、Homebrew、uv Python。
7. 支持镜像连通性测试和失败回退官方源。
8. 支持启动/停止/重启 HTTP 桥接，显示 PID、监听地址、Token 和最新日志。
9. 支持生成测试表单：style、lyrics、seed；提交到本机桥接；轮询状态；下载音频。
10. 支持显示 YuE2 输出目录：CLI output 与桥接 jobs output。
11. 支持构建 `.app` 与 `.dmg`，默认未签名自用版。
12. 日志区能显示每条命令、stdout/stderr、退出码、最终 URL、环境变量。
13. 开发完成后产出面向 agent 的远程使用说明书。
14. Windows 工作区阶段只能创建源码并做静态语法检查；真实运行与构建必须在 Mac 上完成。

---

## 5. 当前工作区事实与参考资料

当前工作目录：`D:\workspace\douyin`

新目标目录：`D:\workspace\YuE2MacManager`

参考资料（只读或复制到新目录）：

- `D:\workspace\douyin\daily-bgm\mlx_yue_http_server.py`
- `D:\workspace\douyin\daily-bgm\mlx-yue-http-bridge-guide.md`
- `D:\workspace\douyin\daily-bgm\yue2-comfy-cli-agent-guide.md`
- `D:\workspace\douyin\daily-bgm\audio_yue2_text2music.json`

执行 agent 必须先读取现有桥接脚本与指南，复用设计，不要重写协议。

已检查事实：

- `192.168.1.81:22` 不通，因此不做 SSH 远程管理方案。
- GUI 运行位置是 Mac 本机。
- Windows 侧不能构建真正 macOS `.app` / `.dmg`。

---

## 6. GUI 页面原型

### 6.1 主窗口

```text
┌────────────────┐
│ YuE2 Mac Manager             环境：未安装 / 部分安装 / 已安装 │
│ mlx-Yue2-3B 8-bit CLI 管理台 桥接：停止 / 运行中(PID 1234)   │
├───────────────┬────────────────────────┤
│ ① 总览        │ 系统状态                                     │
│ ② 网络与镜像  │ - macOS 14.x / Apple M1 Pro / arm64          │
│ ③ 依赖管理    │ - Python 3.12 arm64 ✅                        │
│ ④ HTTP 桥接   │ - uv ✅  git ✅  ffmpeg（可选）               │
│ ⑤ 生成测试    │ - 项目目录：~/mlx-Yue                         │
│ ⑥ 输出目录    │ - 输出目录：~/mlx-Yue/output                  │
│ ⑦ 日志        │ - 国内镜像：开启                             │
│ ⑧ 卸载        │                                              │
│               │ [检查环境] [安装全部] [打开输出目录]         │
├───────────────┴────────────────────┤
│ 最近任务：job_id / 状态 / 创建时间 / 输出 / 操作              │
└────────────────┘
```

### 6.2 网络与镜像页

```text
[x] 优先使用国内镜像源     [x] 失败自动回退官方源

PyPI / uv 包索引：
  [https://pypi.tuna.tsinghua.edu.cn/simple] [测试] [重置]
Hugging Face Endpoint：
  [https://hf-mirror.com                  ] [测试] [重置]
GitHub 加速前缀：
  [https://ghfast.top/                    ] [测试] [重置]
  留空 = 使用官方 GitHub
Homebrew 镜像（可选）：
  BREW: [https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/brew.git]
  CORE: [https://mirrors.tuna.tsinghua.edu.cn/git/homebrew/homebrew-core.git]
uv Python 下载镜像：
  [留空则使用 uv 默认策略]

[保存设置] [检查全部镜像] [查看当前生效环境变量]
```

### 6.3 依赖管理页

```text
[一键安装全部] [一键卸载全部...] [重新检查] [显示命令]

状态  依赖项                    路径/版本                  操作
✅/⬜ 1. uv 包管理器            ~/.local/bin/uv            [安装][卸载][打开]
✅/⬜ 2. Python 3.12 arm64      uv python list             [安装][移除][打开]
✅/⬜ 3. git                    /usr/bin/git               [安装][说明]
✅/⬜ 4. mlx-Yue 仓库           ~/mlx-Yue                  [克隆][删除][打开]
✅/⬜ 5. Python 虚拟环境        ~/mlx-Yue/.venv            [创建][删除][打开]
✅/⬜ 6. AR 8-bit 模型          ar-8bit.safetensors        [下载][删除][打开]
✅/⬜ 7. NAR BF16 模型          nar-bf16.safetensors       [下载][删除][打开]
✅/⬜ 8. VAE 解码器             models/.../vae             [下载][删除][打开]
✅/⬜ 9. ffmpeg（可选）         /opt/homebrew/bin/ffmpeg   [安装][卸载]
✅/⬜ 10. HTTP 桥接脚本         ~/mlx-Yue/mlx_yue_http_server.py [安装][删除]
```

### 6.4 HTTP 桥接页

```text
状态：○ 已停止 / ● 运行中(PID)
监听：[0.0.0.0] 端口：[8765] Token：[change-me] [随机生成]
[启动桥接] [停止桥接] [重启桥接] [复制局域网地址] [查看日志]
本机：http://127.0.0.1:8765/health
局域网：http://192.168.1.81:8765/health
提示：只允许可信局域网访问，不要把 8765 暴露到公网。
```

### 6.5 生成测试页

```text
Style:   [Mandarin, warm female vocal, city pop, 96 BPM       ]
Lyrics:  [多行文本框，输入 [Verse] / [Chorus] 歌词            ]
Seed:    [42]

[提交生成] [刷新状态] [下载音频] [打开下载目录]

任务列表：job_id / status / created_at / updated_at / log_tail / audio
```

### 6.6 输出目录页

```text
CLI 输出：~/mlx-Yue/output
桥接任务输出：~/mlx-Yue/mlx_yue_server_jobs/*/output

[打开 CLI 输出] [打开桥接输出] [复制路径] [刷新] [删除空任务目录]

文件列表：文件名 / 大小 / 修改时间 / 来源 / [播放] [删除]
```

### 6.7 卸载页

```text
⚠ 卸载会删除本机文件，不可撤销。
[x] 停止 HTTP 桥接服务
[x] 删除虚拟环境 .venv
[x] 删除桥接脚本
[x] 删除 mlx-Yue 项目目录
[ ] 删除模型权重（约 10GB）
[ ] 删除输出音频
[ ] 删除 uv / Python 3.12（不建议，可能影响其他项目）

预计释放空间：显示估算
将删除路径：逐行显示绝对路径
请输入 DELETE 确认： [        ]
[取消] [确认卸载]
```

---

## 7. 技术设计

### 7.1 总体架构

单文件 Tkinter GUI 优先，内部划分为：

1. `MirrorConfig`：管理国内镜像配置，生成网络环境变量。
2. `Dependency`：数据类，字段包括 id、name、desc、check_cmd、install_cmd、uninstall_cmd、path、status、version、optional。
3. `DepManager`：执行检查/安装/卸载，维护 state。
4. `BridgeManager`：启动/停止/重启 HTTP 桥接，PID 管理，health 轮询，日志读取。
5. `OutputManager`：扫描 CLI output 与桥接 jobs output，打开/复制/播放/删除。
6. `GuiApp`：Tkinter 窗口、Notebook、Treeview、Text 日志、对话框。
7. `AsyncRunner`：ThreadPool + subprocess.Popen，stdout/stderr 实时进入 Tk 队列，避免阻塞 UI。

### 7.2 配置与状态文件

默认配置目录：

```text
~/mlx-Yue/.yue2_mac_manager/
├── config.json
├── state.json
├── gui.log
├── bridge.pid
└── bridge.log
```

`config.json` 关键字段：

- `project_dir`: `~/mlx-Yue`
- `model_dir`: `~/mlx-Yue/models/mlx-Yue2-3B`
- `vae_dir`: `~/mlx-Yue/models/mlx-Yue2-3B/vae`
- `cli_output_dir`: `~/mlx-Yue/output`
- `bridge_jobs_dir`: `~/mlx-Yue/mlx_yue_server_jobs`
- `bridge_host`: `0.0.0.0`
- `bridge_port`: `8765`
- `bridge_token`: 默认随机生成，可手动修改
- `use_domestic_mirrors`: `true`
- `fallback_to_official`: `true`
- `pypi_index_url`: `https://pypi.tuna.tsinghua.edu.cn/simple`
- `hf_endpoint`: `https://hf-mirror.com`
- `github_mirror_prefix`: `https://ghfast.top/`
- `brew_git_remote` / `brew_core_remote`
- `uv_python_mirror`: 可选

`state.json` 记录 10 项依赖 status、version、path、last_checked、last_action、used_mirror。

### 7.3 国内镜像策略

所有网络命令必须通过 `MirrorConfig.env()` 生成环境变量。

默认环境变量：

```text
HF_ENDPOINT=<hf_endpoint>
UV_INDEX_URL=<pypi_index_url>
UV_DEFAULT_INDEX=<pypi_index_url>
PIP_INDEX_URL=<pypi_index_url>
```

Homebrew 可选：

```text
HOMEBREW_BREW_GIT_REMOTE=<brew_git_remote>
HOMEBREW_CORE_GIT_REMOTE=<brew_core_remote>
```

GitHub clone：

- 优先 URL = `github_mirror_prefix + https://github.com/vanch007/mlx-Yue.git`；
- 前缀为空则使用官方；
- 失败且开启回退时，用官方仓库重试；
- 日志必须显示最终 clone URL。

模型下载：

- 优先用 `HF_ENDPOINT` 对应的镜像端点；
- 用户可改成官方 `https://huggingface.co`；
- 必须支持失败后切换端点重试；
- 日志必须显示最终 resolve URL。

### 7.4 10 项依赖定义

1. uv：检查 `command -v uv && uv --version`；安装用官方 install.sh，但后续包安装用国内 PyPI；卸载仅删除 `~/.local/bin/uv`、`uvx`，提示可能影响其他项目。
2. Python 3.12 arm64：检查架构必须 arm64；安装 `uv python install 3.12`；如 uv 支持镜像变量则使用；卸载 `uv python uninstall 3.12`，二次确认。
3. git：检查 `git --version` 和 `xcode-select -p`；安装提示 `xcode-select --install`；不自动卸载 Xcode CLT。
4. mlx-Yue 仓库：检查 `~/mlx-Yue/README.md`；安装 clone 镜像或官方 URL；卸载删除目录，二次确认。
5. 虚拟环境：检查 `.venv/bin/mlx-yue`；安装 `uv sync --frozen --no-dev`，注入 PyPI 镜像；卸载删除 `.venv`。
6. AR 8-bit：检查 `ar-8bit.safetensors`；下载；删除单文件。
7. NAR BF16：检查 `nar-bf16.safetensors`；下载；删除单文件。
8. VAE：检查 `vae/model.safetensors` 和 `vae/config.json`；下载 VAE 文件；删除 VAE 目录。
9. ffmpeg：检查 `ffmpeg -version`；安装 `brew install ffmpeg`，可选 Homebrew 镜像；卸载 `brew uninstall ffmpeg`；brew 不存在时只显示指引，不自动 sudo。
10. HTTP 桥接脚本：检查 `~/mlx-Yue/mlx_yue_http_server.py`；从 `D:\workspace\YuE2MacManager\mlx_yue_http_server.py` 复制安装；卸载删除脚本。

### 7.5 一键安装顺序

串行：uv → Python 3.12 arm64 → git → 仓库 → venv → AR 8bit → NAR BF16 → VAE → 桥接脚本 → ffmpeg（可选，勾选才装）。

失败策略：

- 必需项失败则停止后续必需项；
- 可选项失败只标记失败，不停止；
- 日志保留完整输出、最终 URL、环境变量；
- 已下载但不完整的文件不自动删除，除非用户确认。

### 7.6 一键卸载范围

默认勾选：停止桥接、删除 `.venv`、删除桥接脚本。

默认不勾选：uv、Python、git、模型、输出、整个项目目录。

完整卸载要求输入 `DELETE`，并显示所有绝对路径。

### 7.7 HTTP 桥接管理

启动命令由 GUI 组装：

```text
cd ~/mlx-Yue
source .venv/bin/activate
export MLX_ENABLE_TF32=0
export MLX_YUE_MODEL=...
export MLX_YUE_VAE=...
export MLX_YUE_CLI=~/mlx-Yue/.venv/bin/mlx-yue
export MLX_YUE_TOKEN=...
python mlx_yue_http_server.py --host ... --port ...
```

实现细节：

- `subprocess.Popen(..., start_new_session=True)`；
- PID 写入 `bridge.pid`；
- 停止用 `os.killpg(pid, SIGTERM)`，超时后 `SIGKILL`；
- 启动后轮询 `/health` 直到成功或超时；
- 端口占用时显示提示，不杀未知进程；
- 第一版不接 launchd。

### 7.8 生成测试页

流程：

1. `POST http://127.0.0.1:<port>/generate`。
2. 获得 `job_id`。
3. 定时轮询 `/status/<job_id>`。
4. completed 后 `GET /download/<job_id>` 下载到 `~/mlx-Yue/output/gui-downloads`。
5. 提供打开下载目录按钮。

注意：生成完成后 CLI 进程自动退出，内存自动释放；GUI 不需要做“启动/关闭 mlx-Yue2”。

---

## 8. DMG / .app 打包

用户希望得到类似常见 macOS 软件的安装体验：打开 DMG，把应用图标拖进应用程序。

实现：

1. 在 Mac 上运行 `build_mac_app.sh`。
2. 脚本用 PyInstaller 生成 `dist/YuE2 Mac Manager.app`。
3. 脚本用 `hdiutil` 生成 `dist/YuE2 Mac Manager.dmg`。
4. README 说明：打开 DMG，把 `.app` 拖进 `/Applications`。

构建命令模板：

```bash
python3 -m pip install pyinstaller
pyinstaller --windowed --name "YuE2 Mac Manager" yue2_mac_manager.py
hdiutil create \
  -volname "YuE2 Mac Manager" \
  -srcfolder "dist/YuE2 Mac Manager.app" \
  -ov \
  -format UDZO \
  "dist/YuE2 Mac Manager.dmg"
```

签名策略：

- 第一版默认未签名自用 DMG；
- 不要求 Apple Developer 账号；
- README 写明首次打开方法：右键打开，或 `xattr -dr com.apple.quarantine "/Applications/YuE2 Mac Manager.app"`；
- 后续若有 Apple Developer 账号，可增加签名与公证。

---

## 9. 面向 Agent 的远程使用说明书（必交）

完成开发后，执行 agent 必须额外写一份面向其他 agent 阅读和执行的说明书：

- 文件路径：`D:\workspace\YuE2MacManager\REMOTE_USAGE_FOR_AGENTS.md`
- 目标读者：不了解本会话上下文的其它 agent。
- 写作要求：命令可执行、变量有默认值、危险操作有警告、错误有排查步骤；不要写“前面提到”“如上所述”之类依赖上下文的表述。

说明书必须包含：

1. 适用场景：从 Windows / 其它电脑远程调用 Mac 上的 mlx-Yue2 HTTP 桥接生成音乐。
2. 前置条件：Mac 端已安装依赖、已启动 HTTP 桥接、局域网可达、Token 已知。
3. 网络信息：Mac IP 示例 `192.168.1.81`，端口默认 `8765`，健康检查 `/health`。
4. 端点说明：`GET /health`、`POST /generate`、`GET /status/<job_id>`、`GET /download/<job_id>`、`GET /jobs`。
5. 提交格式：`style`、`lyrics`、`seed`；字段含义与限制。
6. 完整示例：PowerShell、curl、Python 三种至少给一种；推荐 PowerShell + Python。
7. 轮询策略：多久查一次状态，status 值有哪些，失败如何看 `log_tail`。
8. 下载策略：保存到本地指定目录，扩展名与文件名处理。
9. 安全限制：只在可信局域网使用、不要暴露公网、Token 不要写入公开日志。
10. 并发限制：同一时间只跑一个生成任务，避免 16GB Mac 内存打满。
11. 常见错误：连接失败、401、任务 failed、模型路径错、端口占用、macOS 防火墙。
12. 完成后行为：CLI 进程自动退出、模型内存自动释放，无需关闭 mlx-Yue2。

验收标准：

- 另一个 agent 只看这份说明书，就能完成“探活 → 提交 → 轮询 → 下载 → 排错”全流程。
- 说明书不依赖用户会话上下文。
- 所有命令中的 IP、端口、Token 都用变量或占位符表示，并给出示例。

---

## 10. 安全与失败处理

1. 所有危险操作显示绝对路径、影响范围和注意事项。
2. 完整卸载输入 `DELETE` 才可执行。
3. 不自动执行 `sudo`。
4. 不自动卸载 git/Xcode CLT。
5. uv/Python 默认不勾选卸载，并显示“可能影响其他项目”。
6. Rosetta x86 Python 检测：禁止安装并提示使用 arm64 Python。
7. macOS < 14.2 检测：警告并显示 mlx-Yue 官方要求，不强制阻止。
8. 国内镜像失败：显示 DNS/TLS/404/超时原因，提供重试、换源、切官方。
9. 端口占用：显示提示，不自动杀未知进程。
10. 日志始终保留命令、最终 URL、环境变量、stdout/stderr、退出码。

---

## 11. 测试与验收

### 11.1 Windows 工作区阶段

执行 agent 必须完成：

1. 创建所有源码文件到 `D:\workspace\YuE2MacManager`。
2. 用现有 Python 做 `py_compile` 语法检查。
3. `smoke_check.py` 检查：依赖 id 唯一、按钮事件绑定存在、无未定义函数、镜像配置入口存在。
4. 静态检查所有网络路径经过 MirrorConfig，无硬编码单一官方源。
5. 静态检查 `REMOTE_USAGE_FOR_AGENTS.md` 存在并包含所有必需章节标题。
6. 报告无法在 Windows 上验证 Tk 窗口和 macOS shell 操作。

### 11.2 Mac 上验收清单

1. `python3 yue2_mac_manager.py` 能打开窗口。
2. 网络与镜像页可保存/测试/重置配置。
3. 检查环境能识别 arm64、macOS、uv、git、Python。
4. 单项安装 uv、Python、仓库、venv、模型、桥接脚本均可用，日志显示实际镜像 URL。
5. 切换官方源后仍可安装全部依赖。
6. 一键安装全部能完成必需项。
7. HTTP 桥接可启动，`/health` 返回 200；可停止并确认进程退出。
8. 生成测试可提交、轮询、下载 flac。
9. 输出目录页能看到 CLI 输出和桥接 jobs 输出。
10. 单项删除前有确认；确认后路径消失。
11. 一键卸载默认不删全局工具；勾选项按勾选范围删除。
12. 完整卸载输入 DELETE 后删除项目目录并停止桥接。
13. `build_mac_app.sh` 能生成 `.app` 和 `.dmg`。
14. DMG 打开后可把 `.app` 拖进应用程序并启动。
15. 另一个 agent 只看 `REMOTE_USAGE_FOR_AGENTS.md`，能远程完成生成音乐全流程。

---

## 12. 执行 Agent 工作顺序

1. 读取现有 `mlx_yue_http_server.py` 与 `mlx-yue-http-bridge-guide.md`。
2. 确认目标目录为 `D:\workspace\YuE2MacManager`，后续所有新文件都写到这里。
3. 复制桥接脚本与指南到目标目录（如需要内置）。
4. 创建或更新本计划 `PLAN.md`。
5. 实现配置层：`MirrorConfig`、`ConfigStore`、`StateStore`。
6. 实现命令执行层：`AsyncRunner`、`DepManager`。
7. 实现 10 项依赖定义与一键安装/卸载。
8. 实现 `BridgeManager` 与桥接页。
9. 实现生成测试页，调用 HTTP 桥接 API。
10. 实现输出目录页。
11. 实现卸载页与 DELETE 确认。
12. 实现 `build_mac_app.sh` 和 README。
13. 编写 `REMOTE_USAGE_FOR_AGENTS.md`。
14. 编写 `smoke_check.py`。
15. 运行静态检查并报告结果。
16. 最终回复中列出所有交付文件绝对路径，尤其是 `PLAN.md` 与 `REMOTE_USAGE_FOR_AGENTS.md`。

---

## 13. 明确不做的边界

1. 不做“启动/关闭 mlx-Yue2 常驻模型”；CLI 任务完成自动退出并释放内存。
2. 第一版不做 Windows 远程控制 Mac 的安装/卸载管理。
3. 第一版不做 launchd 常驻安装。
4. 第一版不自动安装 Homebrew。
5. 第一版不自动卸载 git/Xcode CLT。
6. 第一版不做 Apple Developer 签名与公证，只做未签名自用 DMG。
7. 不保证某个国内镜像长期可用；必须用可配置 + 测试 + 回退策略。

---

## 14. 最终给用户的交付说明应包括

- 所有文件都在 `D:\workspace\YuE2MacManager`。
- 如何运行源码版；
- 如何在 Mac 上构建 DMG；
- 如何安装 DMG 中的 `.app`；
- 第一次打开未签名应用的处理方法；
- 如何配置国内镜像；
- 如何安装全部依赖；
- 如何启动 HTTP 桥接；
- 如何从另一台电脑调用；
- 如何查看输出目录；
- 如何卸载；
- 面向 agent 的远程使用说明书路径与用途；
- 为什么没有“启动/关闭 mlx-Yue2”按钮。