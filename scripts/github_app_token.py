#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 GitHub App 私钥换取 installation access token。

用法：
  python scripts/github_app_token.py \
    --app-id 123456 \
    --private-key ~/secrets/yue2-manager.private-key.pem \
    --installation-id 78901234

依赖：
  python -m pip install "PyJWT[crypto]"

注意：
  - 私钥不要放进仓库。
  - 输出的 token 有效期很短（GitHub 默认约 1 小时），不要写入日志或聊天。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict


def load_jwt_module() -> Any:
    try:
        import jwt  # type: ignore
    except Exception as exc:
        raise SystemExit(
            '缺少 PyJWT，请先执行：python -m pip install "PyJWT[crypto]"\n' + repr(exc)
        )
    return jwt


def make_app_jwt(app_id: str, private_key_path: Path, jwt_module: Any) -> str:
    key_data = private_key_path.read_bytes()
    now = int(time.time())
    payload = {"iat": now - 60, "exp": now + 540, "iss": str(app_id)}
    return jwt_module.encode(payload, key_data, algorithm="RS256")


def request_installation_token(app_jwt: str, installation_id: str, api_url: str) -> Dict[str, Any]:
    url = api_url.rstrip("/") + "/app/installations/" + installation_id + "/access_tokens"
    request = urllib.request.Request(url, data=b"{}", method="POST", headers={
        "Authorization": "Bearer " + app_jwt,
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "YuE2-Mac-Manager-GitHub-App-Token",
    })
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        raise SystemExit("GitHub API 返回 HTTP " + str(exc.code) + ": " + body[:800])
    except Exception as exc:
        raise SystemExit("请求 installation token 失败: " + repr(exc))


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate a GitHub App installation access token")
    parser.add_argument("--app-id", required=True, help="GitHub App ID")
    parser.add_argument("--private-key", required=True, help="Path to GitHub App private key PEM")
    parser.add_argument("--installation-id", required=True, help="Installation ID")
    parser.add_argument("--api-url", default="https://api.github.com", help="GitHub API base URL")
    parser.add_argument("--show-expires", action="store_true", help="Print expires_at to stderr")
    args = parser.parse_args()

    jwt_module = load_jwt_module()
    key_path = Path(args.private_key).expanduser()
    if not key_path.is_file():
        raise SystemExit("私钥文件不存在: " + str(key_path))

    app_jwt = make_app_jwt(args.app_id, key_path, jwt_module)
    payload = request_installation_token(app_jwt, args.installation_id, args.api_url)
    token = str(payload.get("token") or "")
    if not token:
        raise SystemExit("GitHub API 未返回 token: " + json.dumps(payload, ensure_ascii=False)[:500])
    if args.show_expires:
        print("expires_at=" + str(payload.get("expires_at", "")), file=sys.stderr)
    print(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
