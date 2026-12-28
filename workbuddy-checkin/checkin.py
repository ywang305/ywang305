#!/usr/bin/env python3
"""WorkBuddy 每日签到（GitHub Actions 云端 / 本机均可运行，纯标准库）。

云端：把 accessToken 和 uid 配置为仓库 Secrets，工作流注入环境变量。
本机：未设置 token 时，可通过同目录的 wb_decrypt.js 从 WorkBuddy 登录态解密获取。
令牌仅存在于内存与请求头中，不打印、不落盘。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

API_BASE = os.environ.get("WORKBUDDY_DOMAIN", "https://www.codebuddy.cn").rstrip("/")
STATUS_URL = f"{API_BASE}/v2/billing/meter/checkin-activity-status"
CHECKIN_URL = f"{API_BASE}/v2/billing/meter/daily-checkin"
TIMEOUT = 20


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {msg}", flush=True)


def local_decrypt() -> tuple[str, str]:
    """Fallback: decrypt desktop at-rest auth via WorkBuddy's Electron runtime."""
    helper = Path(__file__).resolve().parent / "wb_decrypt.js"
    electron = os.environ.get(
        "WORKBUDDY_ELECTRON", "/Applications/WorkBuddy.app/Contents/MacOS/Electron"
    )
    if not helper.is_file() or not Path(electron).is_file():
        return "", ""
    env = {**os.environ, "ELECTRON_RUN_AS_NODE": "1"}
    out = subprocess.run(
        [electron, str(helper)], env=env, capture_output=True, text=True, timeout=30
    ).stdout
    fields = dict(line.split(":", 1) for line in out.strip().splitlines() if ":" in line)
    tok = fields.get("DECRYPT_RESULT", "")
    return ("" if tok.startswith("ERR") else tok), fields.get("ACCOUNT_UID", "")


def creds() -> tuple[str, str]:
    token = os.environ.get("WORKBUDDY_ACCESS_TOKEN", "").strip()
    uid = os.environ.get("WORKBUDDY_USER_ID", "").strip()
    if not token and not os.environ.get("GITHUB_ACTIONS"):
        token, uid = local_decrypt()
    return token, uid


def post(url: str, token: str, uid: str) -> tuple[int, dict]:
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "Authorization": f"Bearer {token}",
    }
    if uid:
        headers["X-User-Id"] = uid
    req = urllib.request.Request(url, data=b"{}", headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            body = json.loads(exc.read().decode("utf-8"))
        except Exception:
            body = {}
        return exc.code, body


def main() -> int:
    log("WorkBuddy 每日签到开始")
    token, uid = creds()
    if len(token) < 100:
        log("✗ 未获取到有效令牌：请配置 WORKBUDDY_ACCESS_TOKEN（或本机登录 WorkBuddy 桌面端）")
        return 1

    code, body = post(STATUS_URL, token, uid)
    if code in (401, 403):
        log(f"✗ 令牌已过期或无权限（HTTP {code}），请更新仓库 Secret WORKBUDDY_ACCESS_TOKEN")
        return 1
    if code == 200 and body.get("code") == 0:
        data = body.get("data") or {}
        if data.get("today_checked_in"):
            log(
                f"✓ 今日已签到，无需重复领取 | 积分={data.get('today_credit')} "
                f"连签={data.get('streak_days')}天 累计={data.get('total_credits')}"
            )
            return 0

    code, body = post(CHECKIN_URL, token, uid)
    if code in (401, 403):
        log(f"✗ 令牌已过期或无权限（HTTP {code}），请更新仓库 Secret WORKBUDDY_ACCESS_TOKEN")
        return 1
    api_code = body.get("code")
    data = body.get("data") or {}
    if api_code == 0:
        log(
            f"✓ 签到成功，领取 {data.get('credit', data.get('today_credit', '?'))} 积分 | "
            f"连签={data.get('streak_days', '?')}天 累计={data.get('total_credits', '?')}"
        )
        return 0
    if api_code == 10001:
        log("✓ 今日已签到，无需重复领取（接口返回 code=10001）")
        return 0
    log(f"✗ 签到未成功：HTTP {code} code={api_code} msg={body.get('msg', '')}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
