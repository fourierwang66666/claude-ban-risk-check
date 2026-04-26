#!/usr/bin/env python3
"""Detect account footprint: current login + multi-account/multi-key rotation.

Signals:
  1. OAuth credential in macOS Keychain ("Claude Code-credentials")
  2. ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN env var
  3. Both (1) and (2) present → user is mixing subscription + API → often OK but
     can confuse Anthropic's session attribution. Flag as warn.
  4. Multiple distinct keys in env history (shell history / settings.json) →
     high risk, looks like multi-account rotation.
  5. ~/.claude/ folder stored in sync provider (iCloud, Dropbox, OneDrive, Git)
     → cross-device contamination risk.

macOS-specific: uses `security find-generic-password` to peek at keychain.
"""
import json
import os
import pathlib
import platform
import re
import subprocess
import sys


HOME = pathlib.Path.home()
CLAUDE_DIR = HOME / ".claude"


def get_oauth_credential() -> dict | None:
    if platform.system() != "Darwin":
        return None
    try:
        out = subprocess.check_output(
            ["security", "find-generic-password", "-s", "Claude Code-credentials", "-w"],
            text=True, stderr=subprocess.DEVNULL, timeout=3,
        )
        raw = json.loads(out.strip())
    except (subprocess.SubprocessError, FileNotFoundError, json.JSONDecodeError):
        return None
    # Keychain wraps the OAuth payload under "claudeAiOauth"
    if isinstance(raw, dict) and "claudeAiOauth" in raw:
        return raw["claudeAiOauth"]
    return raw


def collect_api_keys_in_history() -> set[str]:
    """Scan shell history for distinct sk-ant-* values (masked by prefix)."""
    keys: set[str] = set()
    for shell_file in (HOME / ".zsh_history", HOME / ".bash_history"):
        if not shell_file.exists():
            continue
        try:
            text = shell_file.read_text(errors="ignore")
        except OSError:
            continue
        for m in re.finditer(r"sk-ant-(?:api|oat|ort|admin)\d*-[A-Za-z0-9_\-]{20,}", text):
            keys.add(m.group(0)[:30] + "…")  # prefix marker
    return keys


def detect_sync_folder() -> list[str]:
    """Check if ~/.claude/ or critical subfolders are in a known sync location."""
    flags = []
    real = os.path.realpath(str(CLAUDE_DIR))
    real_lower = real.lower()
    if "icloud" in real_lower or "mobile documents" in real_lower:
        flags.append(f"~/.claude/ 实际路径在 iCloud Drive：{real}")
    if "/dropbox/" in real_lower:
        flags.append(f"~/.claude/ 在 Dropbox：{real}")
    if "onedrive" in real_lower:
        flags.append(f"~/.claude/ 在 OneDrive：{real}")
    # Check if .claude dir is inside a git repo
    git_dir = CLAUDE_DIR / ".git"
    if git_dir.exists():
        flags.append("~/.claude/ 是 git 仓库 —— 凭证/配置可能被提交到远端")
    # Walk up to see if a parent .git covers it
    p = CLAUDE_DIR
    for _ in range(5):
        if p == p.parent:
            break
        p = p.parent
        if (p / ".git").exists() and p != HOME.parent:
            flags.append(f"~/.claude/ 位于 git 仓库 {p} 内部，可能随 dotfiles 同步")
            break
    return flags


def main() -> int:
    evidence_parts = []
    status = "ok"
    fixes = []

    oauth = get_oauth_credential()
    env_key = os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")

    # Current login
    if oauth:
        sub = oauth.get("subscriptionType", "?")
        tier = oauth.get("rateLimitTier", "?")
        expires = oauth.get("expiresAt")
        expiry_days = "?"
        if expires:
            from datetime import datetime, timezone
            expiry_days = (datetime.fromtimestamp(expires / 1000, tz=timezone.utc) - datetime.now(timezone.utc)).days
        evidence_parts.append(f"OAuth 登录（订阅={sub} tier={tier} expires_in={expiry_days}d）")
    if env_key:
        evidence_parts.append(f"环境变量 API key（前缀 {env_key[:15]}…）")

    if not oauth and not env_key:
        evidence_parts.append("未检测到登录凭证（可能未登录或 Keychain 已锁定）")
        status = "warn"
        fixes.append("运行 `claude setup-token` 或检查登录状态")
    elif oauth and env_key:
        status = "warn"
        fixes.append(
            "OAuth 订阅 + 环境变量 API key 同时存在。Claude Code 会优先用环境变量，"
            "但两者可能对应不同账号 → 清除 ANTHROPIC_API_KEY 环境变量，只用一个。"
        )

    # Multi-key scan
    historical_keys = collect_api_keys_in_history()
    # Remove the current active key from the comparison set
    if env_key:
        historical_keys.discard(env_key[:30] + "…")
    if len(historical_keys) >= 2:
        status = "high"
        evidence_parts.append(f"shell 历史里发现 {len(historical_keys)} 个不同的 sk-ant-* key 前缀")
        fixes.append(
            "多个 API key 轮换使用看起来像多账号操作，触发 Anthropic 风控。"
            "只用一个 key，清理 shell 历史：`history -c && rm ~/.zsh_history.bak 2>/dev/null`。"
        )
    elif historical_keys:
        evidence_parts.append(f"shell 历史里有 {len(historical_keys)} 个历史 key 前缀（可接受）")

    # Sync folder check
    sync_flags = detect_sync_folder()
    if sync_flags:
        status = "high" if status != "high" else status
        evidence_parts.extend(sync_flags)
        fixes.append(
            "把 ~/.claude/ 移出 iCloud/Dropbox/OneDrive/git；"
            "同一份凭证在多设备同步 = 「多地同时登录」，必触发风控。"
        )

    evidence = "；".join(evidence_parts) if evidence_parts else "未找到相关信号"
    fix = "\n".join(f"• {f}" for f in fixes) if fixes else "保持单账号、单凭证来源。"

    print(json.dumps({
        "check": "account.footprint",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {
            "has_oauth": bool(oauth),
            "has_env_key": bool(env_key),
            "historical_key_count": len(historical_keys),
            "sync_flags": sync_flags,
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
