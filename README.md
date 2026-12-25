# YuE2 Mac Manager

面向 Apple Silicon Mac 的原生 Tkinter 管理台：管理 `mlx-Yue2-3B 8-bit CLI` 的依赖、国内镜像、HTTP 桥接、生成测试、输出音频与安全卸载，并可在 Mac 上一键打包为 `.app` / `.dmg`。


## 1. 文件一览

| 文件 | 用途 |
|---|---|
| `yue2_mac_manager.py` | Tkinter GUI 单文件主程序，运行源码版直接执行它 |
| `mlx_yue_http_server.py` | HTTP 桥接脚本（协议与旧版一致，已按新模型目录规范调整 VAE 默认路径并支持可选 `--require-ac`）；GUI“安装 HTTP 桥接脚本”会把它复制到 `~/mlx-Yue/` |
| `mlx-yue-http-bridge-guide.md` | 原桥接说明副本，供离线参考 |
| `build_mac_app.sh` | Mac 上一键构建 `.app` 与 `.dmg` |
| `requirements-dev.txt` | 构建期依赖（PyInstaller），运行源码版不需要 |
| `README.md` | 本文档 |
| `REMOTE_USAGE_FOR_AGENTS.md` | 给其他 agent 的自包含远程调用说明书：探活 → 提交 → 轮询 → 下载 → 排错 |
| `tests/smoke_check.py` | 不启动 Tk、不联网的静态/结构自检脚本 |
| `AppIcon.icns` | macOS `.app` / DMG 应用图标，由构建脚本使用 |
| `AppIcon_1024.png` | 1024px PNG 图标，源码窗口图标及 PyInstaller 资源 |
| `AppIcon_source.png` | 图标源图，供后续改图或重新导出格式使用 |
| `PLAN.md` | 原始计划书（任务依据） |

## 2. Mac 环境要求

- Apple Silicon Mac（M1/M2/M3/M4 等 arm64）；原生 arm64 Python 3，建议 3.12。
- **Tk 支持**：运行源码前可执行 `python3 -m tkinter` 自检；若提示缺少 `_tkinter`，请安装带 Tk 的原生 arm64 Python 发行版。不要用 Rosetta x86_64 Python 打开管理器——程序会警告并禁用安装类操作。
- 上游 `mlx-Yue` 要求 macOS 14.2+（M1–M4；M5 系列上游要求 macOS 26.2+，以官方 README 为准）。低于 14.2 时管理器只警告，不强制阻止。
- 首次生成需下载上游转换目录的完整模型文件（含 `ar-bf16.safetensors`）和独立 VAE，总下载约 10 GB 权重，并预留虚拟环境、依赖、输出与日志空间；建议可用磁盘明显大于 15 GB。
- 网络：默认使用国内镜像（PyPI/清华、Hugging Face `hf-mirror.com`、GitHub `ghfast.top`、Homebrew 清华镜像），失败自动回退官方源；均可在界面修改或关闭。

## 3. 直接运行源码版

在 Mac 终端进入本项目目录（示例路径，按你的实际位置替换）：

```bash
cd ~/YuE2MacManager
python3 -m tkinter          # 弹出 Tk 测试小窗即具备 Tk 支持；关闭它
python3 yue2_mac_manager.py
```

- 程序只使用 Python 标准库；不需要先 `pip install` 任何运行依赖。
- 首次启动会在 `~/mlx-Yue/.yue2_mac_manager/` 创建配置目录（即使 `~/mlx-Yue` 尚未克隆）。这是正常的，仓库安装会把代码合并进该目录并保留管理器配置。
- 配置文件（`config.json`）保存项目/模型/输出路径、桥接监听地址/端口/随机 Token、镜像开关与各镜像地址；`state.json` 保存 10 项依赖最近状态。
- 界面采用 **Studio Light** 设计：墨夜蓝侧栏、暖白工作台、琥珀色主操作强调，绿色/红色/蓝色只表示成功、危险、信息状态。统一使用 Tk 内置 `clam` 主题与显式调色板、自动回退字体（macOS 优先 PingFang SC / SF Mono），不引入第三方 UI 库、外部图片或网络资源。
- 左侧八个模块导航：① 总览、② 网络与镜像、③ 依赖管理、④ HTTP 桥接、⑤ 生成测试、⑥ 输出目录、⑦ 日志、⑧ 卸载；悬停有反馈，当前项显示白色粗体 + 琥珀指示条，可用 macOS `⌘1…8`（Windows/Linux `Ctrl+1…8`）快捷切页。
- 顶部显示当前页标题/副标题，以及“环境：已安装 / 部分安装 / 未安装”和“桥接：运行/停止”语义色胶囊；侧栏底部显示桥接在线圆点/PID。
- 总览为三张 KPI 卡片（运行环境、依赖就绪度进度条、项目与输出路径）和条件警告条；依赖/任务/输出表使用语义行标签与双向滚动条；主日志及桥接/任务日志为深色等宽控制台，按 CMD/ENV/OK/WARN/ERR/STDERR/STDOUT 着色。生成中的任务显示琥珀不确定进度条。
- 各页面内容超出高度时自动出现垂直滚动条并支持鼠标滚轮；底部“最近任务”活动 Dock 默认收起只保留标题条，提交任务或发现新的桥接任务时自动展开，也可手动展开/收起（窗口默认约 `1320×880`，最小 `1120×760`）。
- 所有耗时动作在后台线程执行，窗口不会因安装/下载/轮询而卡死。关闭窗口不会自动停止已启动的 HTTP 桥接（它运行在独立进程组），下次打开管理器仍能通过 PID 文件识别并停止它。

## 4. 首次配置国内镜像

打开“② 网络与镜像”：

- [x] 优先使用国内镜像源；[x] 失败自动回退官方源（默认均开启）。
- 可编辑并单项测试：PyPI / uv 索引（默认 `https://pypi.tuna.tsinghua.edu.cn/simple`）、Hugging Face Endpoint（`https://hf-mirror.com`）、Homebrew BREW/CORE 远端（可选）、uv Python 下载镜像（可留空=uv 默认策略）。
- GitHub 加速前缀改为下拉框：第一项 `自动`（默认）会依次尝试内置前缀并在失败时回退官方 GitHub；中间项是内置加速前缀（`ghfast.top`、`gh-proxy.com`、`ghproxy.net`、`github.moeyy.xyz`）；最后一项 `自定义` 会启用右侧文本框，可输入自己的完整加速前缀，保存到 `config.json` 后生效。
- “测试”/“检查全部镜像”会把 DNS 解析失败、TLS/证书错误、HTTP 状态（含 404）、超时等显示在对应行下；这些只是开发机当前连通性，不保证镜像长期可用。
- 修改后点“保存设置”才生效。“重置”只恢复默认文本，仍需保存。“查看当前生效环境变量”会列出国内模式与官方回退模式的托管变量。
- 选中官方模式或关闭国内源时只使用官方源。

生成的托管环境变量：`PIP_INDEX_URL`、`UV_INDEX_URL`、`UV_DEFAULT_INDEX`、`HF_ENDPOINT`；可选 `HOMEBREW_BREW_GIT_REMOTE`、`HOMEBREW_CORE_GIT_REMOTE`、`UV_PYTHON_INSTALL_MIRROR`（仅在填写了 uv Python 镜像时）。pip/uv 换源失败会自动用官方 PyPI 重试；Git 克隆先用“前缀 + `https://github.com/vanch007/mlx-Yue.git`”，失败清理临时目录后改官方 URL；模型下载优先 `HF_ENDPOINT`，失败切官方端点并保留已下部分续传。最终 URL、托管变量、stdout/stderr、退出码都进日志。

## 5. 安装全部依赖

进入“③ 依赖管理”或总览页。

- “一键安装全部”默认不安装可选 ffmpeg。需要可选组件时先勾选“同时安装 ffmpeg（可选，默认不装）”，再点按钮。
- **按钮状态明确**：空闲时显示“一键安装全部”；点击后按钮立即切为红色“停止”，安装期间保持可点；再点“停止”会锁定为“停止中…”，终止当前子进程并阻止后续步骤；停止完成后按钮恢复为“一键安装全部”。已下载/已安装的文件不会回滚，可再次点击继续安装。
- **进度可见**：点击后顶部和依赖页会立即出现“准备开始 → 当前步骤 → 100%”的进度条与步骤名，即使从总览页发起也能看到；耗时命令会持续输出日志，界面不会看起来“没反应”。模型下载会把 `huggingface_hub` 的 `Fetching N files: x/N` / 百分比输出映射到当前步骤内的细分百分比，例如 AR 8-bit 阶段会看到 40%、42.5%、45% 之类逐步推进，而不是长时间停在一个整数步骤上。
- 串行顺序：uv → Python 3.12 arm64 → git → mlx-Yue 仓库 → 虚拟环境 → AR 8-bit → NAR BF16 → VAE → 桥接脚本 → ffmpeg（仅勾选时）。已就绪项跳过；必需项失败停止后续；可选 ffmpeg 失败不阻断其余结果。
- 每项也可单独安装/创建/克隆/下载，选中依赖行后用下方操作按钮。危险删除会确认；git 只给 `xcode-select --install` 指引，不自动装/卸载 Xcode CLT；不自动装 Homebrew，不调用 `sudo`。

| # | 依赖 | 就绪判断 / 获取方式 |
|---|---|---|
| 1 | uv 包管理器 | `uv --version`；用官方 `install.sh` 装到用户目录，之后包安装走所选 PyPI 镜像 |
| 2 | Python 3.12 arm64 | `uv python find 3.12` 且解释器 `platform.machine()==arm64`；`uv python install 3.12`，Rosetta x86 不算就绪 |
| 3 | git / Xcode CLT | `git --version` 且 `xcode-select -p` 成功；安装仅给指引 |
| 4 | mlx-Yue 仓库 | `~/mlx-Yue/README.md`；先探测候选镜像 `git clone --depth 1`，不可达时自动尝试额外加速前缀与 GitHub tarball 归档，最后才用官方 Git 兜底，成功后再并入 `~/mlx-Yue` |
| 5 | Python 虚拟环境 | `~/mlx-Yue/.venv/bin/mlx-yue` 可执行；在仓库目录执行 `uv sync --frozen --no-dev`，注入 PyPI 镜像并可回退官方 |
| 6 | AR 8-bit 模型 | `models/mlx-Yue2-3B/ar-8bit.safetensors`；用项目 venv 的 `huggingface_hub.snapshot_download` 下载必要文件 |
| 7 | NAR BF16 模型 | 同目录 `nar-bf16.safetensors`；独立下载 |
| 8 | VAE 解码器 | `models/mlx-Yue2-3B/vae/model.safetensors` 与 `config.json`；下载 `vae/` 清单文件 |
| 9 | ffmpeg（可选） | `ffmpeg -version`；仅在已有 Homebrew 时 `brew install ffmpeg`（可选镜像/回退）；不存在 Brew 只给指引 |
| 10 | HTTP 桥接脚本 | `~/mlx-Yue/mlx_yue_http_server.py`；从程序内置副本复制 |

模型目录会按 `conversion.json` 下载完整转换产物，包括 `ar-8bit.safetensors`、`ar-bf16.safetensors`、`nar-bf16.safetensors`、`config.json`、`qwen.tiktoken`、`LICENSE`、许可证文件与 `conversion.json`。这是 `mlx-yue` 的 `verify_conversion()` 严格校验要求，缺少其中任何文件都会导致生成时失败。VAE 放在独立目录 `~/mlx-Yue/models/mlx-Yue2-3B-vae`，避免被严格校验当作模型目录里的多余子目录。下载后会自动清理 `.cache/huggingface` 元数据。界面显示实际占用与动态估算。下载失败时已写入的部分文件不会自动删除，可重试续传；只有明确选择删除模型或项目目录才移除。

镜像或网络失败时：查看日志中失败来源与退出码；可重试、修改镜像地址或点选官方源；保持“失败自动回退”开启会按策略自动重试官方。

**仓库克隆失败排查**：默认会依次尝试 `ghfast.top`、`gh-proxy.com`、`ghproxy.net`、`github.moeyy.xyz` 等加速前缀，再尝试官方 Git 与 GitHub tarball 归档，单个 Git 克隆最长 600 秒。若日志提示 `Could not resolve host`，说明该镜像域名在当前网络下无法解析：可到“② 网络与镜像”把 GitHub 加速前缀改成可用的镜像或直接清空（使用官方 GitHub），保存后重新点“克隆/安装”。所有通道都失败时，可在 Mac 终端手动执行 `git clone https://github.com/vanch007/mlx-Yue.git ~/mlx-Yue`，再回到依赖页点“重新检查”；程序不会覆盖已存在的非管理器文件。

## 6. 启动、停止与重启 HTTP 桥接

打开“④ HTTP 桥接”。默认监听 `0.0.0.0:8765`，Token 首次随机生成并保存在 `config.json`（权限 0600），界面默认遮罩显示，可点“显示 Token”或“随机生成”。修改监听地址、端口或 Token 后，点击“启动桥接”或“重启桥接”保存并生效。

- “启动桥接”会检查 venv Python、CLI、桥接脚本、模型目录与 VAE 目录，以独立会话启动 `mlx_yue_http_server.py --host … --port …`，环境含 `MLX_ENABLE_TF32=0`、`MLX_YUE_MODEL`、`MLX_YUE_VAE`、`MLX_YUE_CLI`、`MLX_YUE_TOKEN`、`MLX_YUE_REQUIRE_AC`，并轮询 `http://127.0.0.1:<port>/health` 直到 200 或超时。
- **生成电源要求**：桥接页有“要求接入电源（`--require-ac`，默认开启）”开关。开启时生成命令带 `--require-ac`，未插电会直接报 `AC power is required for an acceptance benchmark`；关闭后桥接通过 `MLX_YUE_REQUIRE_AC=0` 不再传该参数，可用电池供电生成，但可能降频、变慢或中途休眠。改完开关需要“重启桥接”才生效。
- **内存预算自动适配**：上游 `mlx-yue` 默认 `--memory-budget-gib 16`，但要求该值必须 `> 5` 且 `≤ 总内存 − 4`。16GB 机器上限只有 12 GiB，用默认值会直接报 `Memory budget must exceed 5 GiB and leave 4 GiB OS headroom`。桥接现在会读取 `hw.memsize` 自动推算安全值（`min(16, 总内存 − 6)`：16GB → 10 GiB，32GB → 16 GiB），并把 `--memory-budget-gib` 传给 CLI。
- **可在界面调整内存预算**：桥接页有「内存预算」输入框（单位 GiB），留空 = 自动计算，点「自动」可一键还原；旁边的文字会显示本机内存、推荐值与上限。参考区间：
  - 8GB：内存不足，不建议在本机运行
  - 16GB：推荐 10（上限 12）
  - 32GB：推荐 16（上限 28）
  - 64GB：推荐 16（上限 60）

  修改后需**重启桥接**才生效。也可直接用环境变量 `MLX_YUE_MEMORY_BUDGET_GIB` 指定（超限会自动收敛）。数值越小越不容易触发 macOS 内存压力，但可用余量越少、可能更慢。
- **内存压力友好提示**：生成报 `System memory pressure is not normal` / `Memory budget must exceed` / `AC power is required` 时，界面会给出中文处理建议（释放内存、调低预算、插电或关闭电源要求）。
- **内存压力上限可调**：桥接页「生成电源要求」右侧有「内存压力上限」下拉框（1/2/4）。上游 `mlx-yue` 硬性要求压力等级必须为 1，否则直接中止；选择 2 或 4 时，本程序**只放宽这一项判定**（进程占用预算、可用内存下限、新增 swap 检查仍按上游原样）。放宽后可能出现换页、明显变慢甚至被 macOS 终止，建议同时调小内存预算。改完需重启桥接。
- **双通道实现**：主通道是 `mlx_yue_runner.py`（显式包装 `mlx-yue` 调用）；兜底通道是项目目录下的 `sitecustomize.py`（通过 `PYTHONPATH` 让 Python 启动时自动加载并打补丁），因此即使桥接脚本是旧版也能生效。两个文件在启动桥接时自动同步到 `~/mlx-Yue/`。
- **自诊断**：任务日志（`run.log`）开头会打印 `COMMAND:`、`MAX_PRESSURE_LEVEL:`、`RUNNER_USED:`；若看到 `RUNNER_USED: no` 说明放宽通道没生效，需检查桥接脚本版本与 runner/sitecustomize 是否已同步。
- **桥接脚本自动同步**：程序更新后，`~/mlx-Yue/mlx_yue_http_server.py`（安装时复制过去的一份）不会自动更新，导致新功能不生效。管理器现在会在**每次启动桥接前**比对内置副本与磁盘副本的 SHA-256，发现落后就自动覆盖并记录日志；依赖页也会把该项标注为“与内置副本不同”，提示重新安装。
- **锁屏也能继续生成**：启动桥接时会同时拉起 `caffeinate -d`（必要时补 `-i`）阻止系统空闲自动睡眠，Mac 锁屏后远程任务不会卡在 `queued`；停止桥接时该进程一并关闭。注意 `caffeinate` 无法阻止**合盖休眠、手动睡眠（Apple 菜单 → 睡眠）和关机**，这三种情况任务仍会挂起直到唤醒。
- “停止桥接”只对确认属于本程序启动的桥接进程组先 `SIGTERM`，超时再 `SIGKILL`。陈旧 PID 或 PID 被其他进程复用时只清理自己的 PID 文件，不发信号。端口被未知进程占用时仅提示，不杀未知进程。
- 界面显示 PID、运行状态、本机与局域网 `/health`、最新 `bridge.log`；“复制局域网地址”复制 `http://<本机局域网IP>:<端口>`。监听 `127.0.0.1` 时局域网不可达，界面会提示。
- 第一版不接 launchd、不做开机常驻；桥接只是本机 HTTP 收请求并拉起 CLI 子进程。
- 安全：只在可信局域网使用，不要把 8765 映射到公网；Token 在界面可见但日志/命令/环境变量输出中统一脱敏为 `***`，仍建议不要把日志发给无关人员。

桥接协议与现有脚本完全一致；详见 `REMOTE_USAGE_FOR_AGENTS.md`。

## 7. 生成测试

1. 切到“⑤ 生成测试”，填写 Style、Lyrics（支持 `[Verse]` / `[Chorus]` 等分段）、Seed（整数，默认 42），可先用默认示例。
2. 点“提交生成”。若桥接未运行，GUI 会先保存桥接设置并自动启动 HTTP 桥接，等待 `/health` 成功后再提交；若启动失败，会保留填写内容并提示到“HTTP 桥接”页检查。桥接已运行时则直接提交。
3. GUI 用 `POST /generate` 提交到本机桥接，得到 `job_id`。**同一时间 GUI 只允许一个 `queued/running` 任务**，活动期间提交按钮禁用；桥接协议本身未改，其他客户端仍应自觉串行，避免 16GB 内存打满。
3. GUI 约每 2 秒轮询 `/status/<job_id>`，显示任务列表（job_id/status/created_at/updated_at/audio）与所选任务 `log_tail`/错误。“刷新状态”可手动刷新；“桥接轮询”一行显示最近成功/失败。
4. `completed` 后选中任务点“下载音频到 gui-downloads”，保存到 `~/mlx-Yue/output/gui-downloads/`，优先用状态中的 `audio_name`（清洗为安全文件名），重名自动加 `-1`、`-2`… 不覆盖，先写 `.part` 再原子改名，空文件不保存。
5. “打开下载目录”在 Finder 打开保存位置。

`queued` 排队、`running` 运行、`completed` 完成、`failed` 失败由桥接返回。若桥接重启导致本会话活动任务丢失，GUI 会把本地任务标成 `lost`（仅界面的本地状态，不是服务端新增状态）并允许重新提交。生成期间不要手动删除对应输出文件。

### 为什么没有“启动/关闭 mlx-Yue2 模型”按钮

`mlx-Yue generate` 没有常驻模型服务：每次生成才启动进程、加载权重，生成结束进程退出，macOS 自动释放模型内存；没有任务时模型不占内存。HTTP 桥接进程也不加载模型，只是收请求并拉起 CLI。所以第一版不提供模型启动/关闭、热加载/卸载按钮，也没有“终止当前生成任务”。

### 扩展生成参数

生成测试页与 HTTP API 现已支持上游 mlx-Yue 的完整可调参数（向后兼容旧的三字段请求）：
- `cot`：`full`（默认，生成 ABC 谱+音乐）/ `melody` / `off`；
- 外部 ABC 谱：仅在 `cot` 为 `full`/`melody` 时生效，可指定旋律；
- `cfg_scale`（0–20）、`instrumental`（纯音乐开关）；
- `max_duration`（秒，原 ComfyUI 兼容别名）或 `semantic_sampling.max_tokens` 控制生成长度（按 25 帧/秒换算，60 秒约 1500，上限而非保证）；
- API 也支持 `abc_sampling`、`id` 等上游全部字段；详见 `REMOTE_USAGE_FOR_AGENTS.md`。

## 8. 输出目录

“⑥ 输出目录”列出两处音频：

- CLI 输出：`~/mlx-Yue/output`（含 GUI 下载子目录 `gui-downloads`），来源显示“CLI 输出”或“GUI 下载”。
- 桥接任务输出：`~/mlx-Yue/mlx_yue_server_jobs/<job_id>/output`，来源显示“桥接任务 <job_id 前 8 位>”。

支持打开两处根目录、复制所选路径、刷新、用 `afplay` 播放（缺失时回退系统默认应用）、确认后删除所选音频、清理空任务目录。删除解析后校验必须位于允许的输出根内并拒绝符号链接/越界路径；仅删除支持扩展名 `.flac .wav .mp3 .m4a .ogg`。“删除空任务目录”只移除真正为空的任务输出/任务目录，不删非空元数据。

## 9. 日志

“⑦ 日志”占满整页高度，持续显示每条命令、工作目录、托管环境变量、stdout/stderr、退出码、耗时、最终镜像/模型 URL、桥接 PID/健康状态等。支持文本过滤、自动滚动、清空显示区（不删除文件）、打开日志目录。
- 日志采用不折行的深色终端显示，并提供横向滚动条；最后一行保留完整可见高度，不会被底部裁掉半行。
- **自动跟随**：滚动条在底部时新日志会自动跟进；手动向上翻阅历史时新增日志不会把你拉回底部，滚回底部后自动恢复跟随。

完整日志追加保存在 `~/mlx-Yue/.yue2_mac_manager/gui.log`；桥接进程输出在 `bridge.log`。Token 不写入命令行、环境变量日志或 gui.log（脱敏为 `***`），但 `config.json` 本身含 Token。

## 10. 卸载

“⑧ 卸载”顶部红色警示，逐项勾选并实时显示去重后的绝对路径、操作和按实际文件计算的预计释放空间。

- **进度可见**：确认卸载后，顶部、卸载页会显示当前阶段/已处理项和百分比进度；删除大目录或卸载 Python 时也能看到推进，不再只是“点了没反应”。
- 默认只勾选：停止 HTTP 桥接服务、删除 `.venv`、删除桥接脚本。删除前仍有二次确认弹窗。
- 默认不勾选：整个 `mlx-Yue` 项目目录、模型权重、输出音频、移除 uv、卸载 Python 3.12（后两者可能影响其他项目）。
- **完整卸载**：勾选“删除整个 mlx-Yue 项目目录”，在输入框准确输入大写 `DELETE` 后点“确认卸载”。这将删除仓库、模型、虚拟环境、输出、桥接任务以及管理器自己的配置/状态/日志目录 `.yue2_mac_manager`，界面随后回到初始默认值（新的随机 Token）；下一次保存设置时会重新创建配置目录。
- 删除模型权重只删独立的 `ar-8bit.safetensors`、`nar-bf16.safetensors` 与 `vae/`；不误删其他模型。删除输出音频只删允许根内的音频（含 GUI 下载），不动桥接任务日志/非音频文件。
- 删除 uv 只删 `~/.local/bin/uv` 与 `uvx`；Python 3.12 用 `uv python uninstall 3.12`，两者都可能影响其他项目。本程序不会卸载 git/Xcode CLT、Homebrew 或未知进程，不调用 `sudo`。
- 桥接仍在运行而“停止 HTTP 桥接服务”未勾选时，拒绝删除依赖文件；单项删除也要求先停止桥接。单项删除对话框同样列出绝对路径与不可撤销提示。

## 11. 在 Mac 上构建 `.app` 与 `.dmg`

要求：Apple Silicon Mac、带 tkinter 的原生 arm64 `python3`、可访问 PyPI（默认国内清华镜像，失败自动回退官方）。在项目目录执行：

```bash
cd ~/YuE2MacManager
bash build_mac_app.sh
```

脚本流程：

1. 校验 macOS/arm64/Python 架构/Tk/源码与 README 存在；拒绝在 Windows 或其他平台伪造构建。
2. 在项目内创建隔离构建环境 `.build-venv`，默认用 `https://pypi.tuna.tsinghua.edu.cn/simple` 安装 `requirements-dev.txt` 的 PyInstaller；镜像失败默认回退 `https://pypi.org/simple`（由 `BUILD_FALLBACK_TO_OFFICIAL=0` 可关闭回退）。可用 `PYTHON_BIN=/path/to/python3-arm64` 或 `PIP_INDEX_URL=...` 覆盖。
3. 用 PyInstaller `--windowed --name "YuE2 Mac Manager" --add-data "mlx_yue_http_server.py:."` 生成 `dist/YuE2 Mac Manager.app`，桥接副本作为应用资源打包，源码态/打包态都能定位。
4. 用 `ditto` 把 `.app` 放进暂存目录并创建指向 `/Applications` 的符号链接，再 `hdiutil create -volname "YuE2 Mac Manager" -srcfolder … -ov -format UDZO` 生成 `dist/YuE2 Mac Manager.dmg`。

成功后会打印两个产物的绝对路径。构建中间文件位于 `build/`、`.build-venv/`，可删除后重建。默认不做 Apple Developer ID 签名与公证，无需开发者账号，属于未签名/自用版本；如未来有开发者账号可再加签名公证。

**Shell 兼容性**：脚本只使用 bash 3.2（macOS 自带 `/bin/bash`）支持的语法，不使用 `${BASH_SOURCE[0]}`、`mapfile`、关联数组、`${var^^}` 等新特性，因此 `bash build_mac_app.sh`、`./build_mac_app.sh`、`sh build_mac_app.sh` 都能正常解析，不会出现 `bad substitution`。脚本目录定位使用 `$0` 与 `${BASH_SOURCE+x}` 组合，兼容从任意工作目录调用；构建期会打印实际使用的 Shell 版本便于排查。

## 12. 安装 DMG 与首次打开

1. 双击 `dist/YuE2 Mac Manager.dmg`。
2. 在打开的卷窗口中把 `YuE2 Mac Manager.app` 拖到 `Applications`（相当于拖进 `/Applications`）。
3. 推出磁盘映像，从“应用程序”启动。
4. 由于是未签名/未公证自用版，macOS 可能提示“无法验证开发者/已损坏”或阻止首次打开。可在 Finder 中对应用 **右键 → 打开 → 仍要打开**；若确认这是你自己刚构建、来源可信的文件，也可在终端移除隔离属性：

```bash
xattr -dr com.apple.quarantine "/Applications/YuE2 Mac Manager.app"
```

不要对来源不明的应用执行该命令；也不要把“绕过隔离”用于分发他人。后续正式分发需 Apple Developer 签名与公证。

## 13. 从另一台电脑调用

Mac 启动桥接后，在 Windows/其他局域网电脑访问 `http://<Mac局域网IP>:8765`，除 `/health` 外携带 `X-API-Key: <Token>`。`192.168.1.81`、`8765` 只是示例默认值；以 Mac 实际 IP、界面显示地址/端口/Token 为准。

给其他 agent 直接阅读执行：[REMOTE_USAGE_FOR_AGENTS.md](REMOTE_USAGE_FOR_AGENTS.md)，包含完整 PowerShell/Python 示例、轮询与下载、错误排查。发给 agent 时请一并提供实际 `MLX_BASE`、`MLX_TOKEN`，不要公开贴 Token。

## 14. 速度与资源预期（不是保证）

- ComfyUI 的 YuE2 int8 在 macOS MPS 上大量算子走 emulated，AR 约 1 token/s、music sampling 约 1.1–1.34 s/token，不理想。
- `mlx-Yue2-3B` 是 Apple MLX 原生实现，8-bit AR 约 2.66 GB；官方在 M3 Max 上测得 AR BF16 约 59.4 tokens/s、8-bit 约 83.1 tokens/s，32-step 全曲 NAR 约 186.94 s，峰值内存约 10.2 GiB。
- 据此 AR 阶段可能快一个数量级以上；M1 Pro 16GB 端到端保守预计可能快 2–6 倍，**不能把 M3 Max 的 83 tokens/s 直接当成 M1 Pro 全流程速度**。准确数据必须在目标 Mac 上对同一 style/lyrics/seed 实测。

## 15. 故障排查要点

| 现象 | 处理 |
|---|---|
| 启动提示缺 tkinter | 用带 Tk 的原生 arm64 Python 3；源码可用 `python3 -m tkinter` 验证；打包见构建脚本报错 |
| 环境一直“未安装/部分安装” | 到依赖页点“重新检查”，看每行路径/版本/备注与日志；先确认 uv/Python arm64/git |
| 国内镜像失败 | 看测试行与日志的 DNS/TLS/HTTP/超时原因，重试/换源/关闭国内优先；或保持回退用官方源 |
| git 克隆失败 | 检查加速前缀（空=官方）、开启回退；git 不存在先 `xcode-select --install`；不要覆盖已有非管理器文件的目录 |
| 模型下载中断 | 部分文件保留可重试续传；确认 venv 已成功创建且含 `huggingface_hub`；可切官方端点；不必重下整个快照 |
| 桥接启动失败 | 看 gui.log/bridge.log：venv/CLI/脚本/模型/VAE 路径是否存在、端口是否被占用、Token 是否合法；程序不会杀未知进程 |
| 生成提交 401 | 核对桥接页 Token 与运行中服务一致；改 Token 后需重启桥接 |
| 生成 failed | 选中任务看 `log_tail`；Mac 查看 `~/mlx-Yue/mlx_yue_server_jobs/<job_id>/run.log`；常见为模型路径错、内存不足、CLI 参数/环境问题 |
| 下载 409/无音频 | 只有任务 completed 且状态有 `audio_name` 才可下；检查输出页与任务日志 |
| 局域网访问不了 | 确认 Mac 防火墙允许、监听不是 127.0.0.1、同一局域网 IP 正确；不要映射公网 |

更多远程侧错误见 `REMOTE_USAGE_FOR_AGENTS.md`。

## 16. 设计边界（第一版不做）

不做常驻 mlx-Yue2 模型、热加载/卸载、终止当前生成、Windows 远程管理 Mac 安装卸载、SSH 管理、launchd 开机常驻、自动装 Homebrew、自动卸载 Xcode CLT、公网暴露、Apple Developer 签名/公证，也不保证某个国内镜像永久可用。

## 17. Windows 已执行的检查与 Mac 待验收清单

Windows 工作区实际执行（详见 `tests/smoke_check.py`）：

- `python -m py_compile` 编译主程序、桥接副本、自检脚本；`bash -n` 检查构建脚本语法。
- 静态/结构自检（当前 **103/103 项通过**）：10 项依赖 id 唯一、界面 command/回调绑定均有方法实现、AST 检查未定义名称、镜像入口与托管环境变量存在、业务网络地址不由依赖函数硬编码、远程说明书必需章节齐全；并断言 Studio Light 调色板、clam 主题、无第三方 UI 依赖、八页注册与 `_show_page` 导航、已移除旧 Notebook、日志着色标签、进度条、滚动页、Dock 自动展开与卸载危险区；另覆盖安装/卸载进度回调、日志自动跟随后端、克隆多镜像与归档兜底。
- 在临时目录离线验证随机 Token、配置原子保存/损坏备份、环境变量国内/官方/回退、文件名清洗、音频扫描与越界删除拒绝、卸载计划去重与临时目录内删除行为。
- 在 Windows 上做了隐藏真实 Tk 窗口冒烟：临时主目录实例化新版 `GuiApp`，确认八页/侧栏注册、真实鼠标事件点击切页与 `Ctrl+1…8` 快捷键、激活态颜色、逐页 Canvas 滚动与最小尺寸、Dock 收起/展开、依赖/任务行标签、镜像探测结果着色、日志过滤与按级别着色、生成进度条启停、卸载估算、头部/侧栏状态胶囊与关闭流程。另用桥接脚本副本 + 临时伪 CLI 在本机回环实际跑通 `BridgeClient` 的 `/health`、提交、轮询、下载重名处理、401/400/404 错误映射及输出扫描。
- 这些验证只覆盖跨平台逻辑、控件构造与可见窗口事件，不代替真实 Mac 上的原生渲染、字体观感与真实 `mlx-yue` 推理验收。

**未在 Windows 验证**：macOS 原生渲染/字体观感、`uv`/`brew`/`xcode-select`/`open`/`afplay`/`ps`/`killpg` 行为、真实网络安装与模型下载、真实 Mac 生成、PyInstaller 打包与 DMG 挂载启动。以下清单需在 Mac 真机完成：

1. `python3 yue2_mac_manager.py` 能打开新版界面：墨夜侧栏/品牌标志/暖白卡片/语义色正常，字体（PingFang SC、SF Mono）不缺字，八页可点击与 `⌘1…8` 切换，默认与最小窗口下滚动、Dock 展开收起正常；系统信息识别 macOS 版本/arm64，环境检查列出 10 项状态、路径、版本、占用。
2. 镜像页修改/保存/测试/重置有效；测试国内源与官方源均可用；查看生效变量正确。
3. 单项安装 uv、Python 3.12 arm64、仓库（镜像回退官方）、venv、AR、NAR、VAE、桥接脚本均可用；日志显示最终 URL/索引/环境变量；ffmpeg 在未装 Brew 时只给指引，装了可选安装/回退。
4. 关闭国内源切官方后仍可一键安装全部必需项；中间失败停止后续必需项；ffmpeg 可选失败不阻断。
5. 桥接启动后本机 `/health` 200，界面显示 PID/地址/Token/最新日志；停止后进程退出；端口被未知进程占用只提示不杀。
6. 生成测试提交 → 每约 2 秒轮询 → completed → 下载 flac 到 `gui-downloads`；输出页能看到 CLI、GUI 下载与桥接任务输出，可播放/确认删除。
7. 单项删除有确认且路径消失；默认一键卸载仅影响桥接/`.venv`/脚本；勾选范围准确；完整卸载输入 DELETE 后停止桥接并删项目目录。
8. `bash build_mac_app.sh` 成功生成 `dist/YuE2 Mac Manager.app` 与 `.dmg`；`hdiutil verify` 通过；DMG 可打开、拖入应用程序、按首次打开说明启动。
9. 另一个 agent 只读 `REMOTE_USAGE_FOR_AGENTS.md` 即可完成远程探活 → 提交 → 轮询 → 下载 → 故障排查。
