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

## 把项目放到 GitHub：方式 B（GitHub App / GitHub Desktop）

可以，用 GitHub Desktop 更符合“GitHub App”的方式，而且它通常会帮你处理登录和凭据。

1. 安装并登录 GitHub Desktop。
2. 点 `File` → `Add Local Repository`。
3. 选择本目录：`D:\workspace\YuE2MacManager`。
4. 如果 GitHub Desktop 识别到已有 Git 仓库，直接打开即可；不要在这里重新初始化。
5. 点顶部 `Publish repository`。
6. 填写仓库名 `YuE2MacManager`，选择 Public/Private，点 Publish。
7. 以后在 GitHub Desktop 里：左侧写 Commit message → `Commit to main` → 右上 `Push origin`。

GitHub Desktop 适合日常提交和推送；命令行适合排查问题和执行高级操作。两者操作的是同一个 `.git` 仓库，可以混用。

## 注意事项

- 不要把真实 Token、API Key、本机绝对路径、生成音频、模型权重传到 GitHub。
- `mlx_yue_http_server.py` 是桥接脚本，不含硬编码 Token，Token 来自环境变量；提交它没有问题。
- 如果以后仓库要公开，建议把 README 中的示例 IP 视为示例，不要贴真实局域网地址或 Token。
- 大模型和输出音频应始终留在 Mac 本地，靠 `.gitignore` 排除。
