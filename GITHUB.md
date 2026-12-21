# 使用 Git 与发布到 GitHub

本项目已经初始化为 Git 仓库，当前分支为 `main`，并已完成首次提交：

```text
c176623 feat: 初始化 YuE2 Mac Manager
```

仓库里已加入 `.gitignore`，不会提交 `models/`、`output/`、`mlx_yue_server_jobs/`、`.yue2_mac_manager/`、`.venv/`、`.build-venv/`、`build/`、`dist/`、`*.log`、字节码缓存等本地运行产物。

## 本地日常用法

```bash
git status
git add -A
git commit -m '说明本次改动'
```

当前仓库使用本地提交身份 `YuE2 Mac Manager <yue2-mac-manager@local>`。如果要以你的真实 GitHub 身份提交，建议设置：

```bash
git config user.name "你的 GitHub 用户名"
git config user.email "你的 GitHub 邮箱"
git commit --amend --reset-author --no-edit   # 仅在只想修改首次提交作者时执行
```

## 把项目放到 GitHub：方式 A（推荐，GitHub 网页 + HTTPS + PAT）

1. 打开 GitHub，点右上角 `+` → `New repository`。
2. 仓库名建议填 `YuE2MacManager`，可设为 Public 或 Private。
3. **不要**勾选 Add a README / .gitignore / license，因为本地已经有这些文件。
4. 创建后复制仓库 HTTPS 地址，例如：

```text
https://github.com/<你的用户名>/YuE2MacManager.git
```

5. Windows 上用 HTTPS 推送通常需要 Personal Access Token（PAT）。到 GitHub：`Settings` → `Developer settings` → `Personal access tokens` → `Tokens (classic)`，生成时至少勾 `repo`。把 token 当作密码保存，不要写进仓库、日志或聊天。
6. 在本项目目录执行：

```bash
git remote add origin https://github.com/<你的用户名>/YuE2MacManager.git
git branch -M main
git push -u origin main
```

弹窗要求用户名/密码时：用户名填 GitHub 用户名，密码填 PAT。

## 把项目放到 GitHub：方式 B（GitHub Desktop 客户端）

GitHub Desktop 不是 GitHub Apps/Integrations 里的 GitHub App，但它是普通用户最省事的桌面客户端方式。

1. 安装并登录 GitHub Desktop。
2. 点 `File` → `Add Local Repository`。
3. 选择本目录：`D:\workspace\YuE2MacManager`。
4. 如果 GitHub Desktop 识别到已有 Git 仓库，直接打开即可；不要在这里重新初始化。
5. 点顶部 `Publish repository`。
6. 填写仓库名 `YuE2MacManager`，选择 Public/Private，点 Publish。
7. 以后在 GitHub Desktop 里：左侧写 Commit message → `Commit to main` → 右上 `Push origin`。

## 把项目放到 GitHub：方式 C（GitHub Apps / Integrations & Applications）

如果你指的是 GitHub 设置里的 `Developer settings → GitHub Apps`，这是真正的 GitHub App 集成方式。它可以用，但**不是用 GitHub Desktop 登录**，而是用 GitHub App 的私钥换取 installation access token，再把 token 当作 Git HTTPS 密码推送。

### 1. 在 GitHub 网页创建 GitHub App

1. 打开 GitHub → 头像 → `Settings` → `Developer settings` → `GitHub Apps` → `New GitHub App`。
2. App name 可填 `YuE2 Mac Manager Publisher`。
3. Homepage URL 可先填你的 GitHub 主页或任意占位 URL。
4. 取消 Webhook（本地推送不需要）。
5. 权限设置：
   - Repository permissions → Contents：选 `Read and write`。这是 push 必须的；如果只给 Read-only，installation token 能列出仓库但 `push=False`，推送会被拒绝。
   - 如果还要建仓库/改仓库设置，再给 Administration：`Read and write`；仅推送已有仓库不需要。
   - 修改权限后，需要回到 App 的 `Installations` 页面点 `Configure`，确认目标仓库已勾选，并接受新的权限。
6. Where can this GitHub App be installed? 选 `Only on this account`。
7. 创建后记下 **App ID**。
8. 在 App 页面 → `Private keys` → `Generate a private key`，下载 `.pem` 文件。这个私钥不要提交进仓库。
9. 左侧 `Install App`，把它安装到你的账号，并选择目标仓库，或安装到所有仓库。安装后 URL 里会出现 installation ID，例如：

```text
https://github.com/settings/installations/12345678
```

记下这个 **Installation ID**。

### 2. 创建 GitHub 仓库

GitHub App 最适合推送到已有仓库。先在 GitHub 网页新建仓库 `YuE2MacManager`，不要勾选 README/gitignore/license。

### 3. 用 App 私钥生成 installation token

本项目附带脚本：`scripts/github_app_token.py`。

依赖：

```bash
python -m pip install "PyJWT[crypto]"
```

在 PowerShell 中临时保存 token（不要写进文件或聊天）：

```powershell
$AppId = "123456"
$InstallId = "87654321"
$KeyPath = "C:\path\to\yue2-manager.private-key.pem"

$Token = python scripts/github_app_token.py --app-id $AppId --installation-id $InstallId --private-key $KeyPath
if ($LASTEXITCODE -ne 0) { throw "生成 installation token 失败" }
```

### 4. 设置 remote 并推送

因为 installation token 对应的 username 不是你普通账号，Git 用户名要固定填 `x-access-token`：

```powershell
git remote add origin https://github.com/<你的用户名>/YuE2MacManager.git
# 如果 remote 已存在：git remote set-url origin https://github.com/<你的用户名>/YuE2MacManager.git

$RepoUrl = "https://x-access-token:$Token@github.com/<你的用户名>/YuE2MacManager.git"
git push -u $RepoUrl main
```

成功后，本地 remote 仍然是干净的 HTTPS 地址，下次重新生成 token 再 push 即可。

### 5. 自动化场景的改进

如果你要频繁推送，可以写一个小脚本每次：

1. 调 GitHub App API 生成短时 token；
2. 用 token 执行 `git push`；
3. 不把 token 写入仓库、日志或 shell 历史。

本项目已经提供了生成 token 的脚本，推送命令可按上面的方式拼接。

### 6. GitHub App 方式是否适合你？

- 只是你自己手动上传：PAT 或 GitHub Desktop 更简单。
- 机器人/自动化/多仓库统一权限：GitHub App 更合适。
- GitHub Desktop 不能直接登录 GitHub App；它只支持普通 GitHub 用户账号。

## 注意事项

- 不要把真实 Token、API Key、本机绝对路径、生成音频、模型权重传到 GitHub。
- `mlx_yue_http_server.py` 是桥接脚本，不含硬编码 Token，Token 来自环境变量；提交它没有问题。
- 如果以后仓库要公开，建议把 README 中的示例 IP 视为示例，不要贴真实局域网地址或 Token。
- 大模型和输出音频应始终留在 Mac 本地，靠 `.gitignore` 排除。
