#!/usr/bin/env python3
"""Detect proxy chain: env vars + ~/.claude/settings.json.

Proxy itself is not a sin — Anthropic's API is often accessed through proxies in
mainland China. The risk is: (a) using a datacenter proxy flagged by Anthropic,
(b) forgetting to set ANTHROPIC_BASE_URL vs real proxy, (c) having conflicting
settings between env and settings.json that produce unstable egress IP.

This check reports *what the proxy stack is* so the user can decide if it's a
residential proxy (good) or a datacenter / machine-room VPN (bad).
"""
import json
import os
import pathlib
import sys


PROXY_ENV_KEYS = [
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    "ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY",
]


def read_settings() -> dict:
    path = pathlib.Path.home() / ".claude" / "settings.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


def mask(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return value[:4] + "***" + value[-4:]


def main() -> int:
    env_proxies = {k: os.environ.get(k, "") for k in PROXY_ENV_KEYS}
    env_proxies = {k: v for k, v in env_proxies.items() if v}

    settings = read_settings()
    settings_env = (settings.get("env") or {}) if isinstance(settings, dict) else {}
    settings_proxy = {
        k: v for k, v in settings_env.items()
        if any(tag in k.upper() for tag in ("PROXY", "ANTHROPIC_BASE_URL"))
    }

    # Evidence — mask credential-like values
    detail_env = {
        k: (mask(v) if "TOKEN" in k.upper() or "KEY" in k.upper() else v)
        for k, v in env_proxies.items()
    }
    detail_settings = {
        k: (mask(v) if "TOKEN" in k.upper() or "KEY" in k.upper() else v)
        for k, v in settings_proxy.items()
    }

    conflicts = []
    for key in ("ANTHROPIC_BASE_URL", "HTTP_PROXY", "HTTPS_PROXY"):
        env_val = env_proxies.get(key) or env_proxies.get(key.lower())
        set_val = settings_proxy.get(key)
        if env_val and set_val and env_val != set_val:
            conflicts.append(f"{key}: env={env_val} vs settings.json={set_val}")

    uses_custom_endpoint = bool(
        env_proxies.get("ANTHROPIC_BASE_URL")
        or settings_proxy.get("ANTHROPIC_BASE_URL")
    )
    uses_proxy = any(
        k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
        for k in list(env_proxies.keys()) + list(settings_proxy.keys())
    )

    if conflicts:
        status = "high"
        evidence = "环境变量与 settings.json 的代理配置冲突：" + "；".join(conflicts)
        fix = "只在一个地方（推荐 settings.json）配置 ANTHROPIC_BASE_URL/HTTP_PROXY；删除环境变量避免出口 IP 飘移。"
    elif uses_custom_endpoint:
        status = "warn"
        endpoint = env_proxies.get("ANTHROPIC_BASE_URL") or settings_proxy.get("ANTHROPIC_BASE_URL")
        evidence = f"正在通过自定义 endpoint 访问 Claude：{endpoint}"
        fix = (
            "确认该 endpoint 背后是住宅 IP 出口；如果是 sub2api / 公共中转，属于 sub2api 分销场景 → 高封号风险，建议改用官方 + 住宅代理。"
        )
    elif uses_proxy:
        status = "warn"
        evidence = f"检测到代理环境变量：{detail_env}  settings.json：{detail_settings}"
        fix = "确认代理出口是住宅 IP（静态住宅代理），不是机场 VPN / 机房；机房代理是封号首因。"
    else:
        status = "ok"
        evidence = "未检测到代理配置，使用直连。"
        fix = "若所在地区访问 Anthropic 需要代理，请用静态住宅代理而非机场 VPN。"

    print(json.dumps({
        "check": "env.proxy",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {
            "env": detail_env,
            "settings_proxy": detail_settings,
            "conflicts": conflicts,
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
