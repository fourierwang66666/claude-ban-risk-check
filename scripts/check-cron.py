#!/usr/bin/env python3
"""Detect cron / launchd jobs that invoke claude / anthropic APIs.

Scheduled background calls are the most machine-like usage pattern. Even if
content is benign, the regularity looks automated and raises risk.
"""
import json
import pathlib
import re
import subprocess
import sys


TRIGGERS = re.compile(r"(claude(-code)?\b|anthropic|api\.anthropic\.com)", re.IGNORECASE)


def get_crontab() -> str:
    try:
        return subprocess.check_output(["crontab", "-l"], text=True, stderr=subprocess.DEVNULL, timeout=3)
    except (subprocess.SubprocessError, FileNotFoundError):
        return ""


def get_launchd_user_agents() -> list[tuple[str, str]]:
    results = []
    for base in [
        pathlib.Path.home() / "Library" / "LaunchAgents",
        pathlib.Path("/Library/LaunchAgents"),
        pathlib.Path("/Library/LaunchDaemons"),
    ]:
        if not base.exists():
            continue
        for plist in base.glob("*.plist"):
            try:
                text = plist.read_text(errors="ignore")
            except OSError:
                continue
            if TRIGGERS.search(text):
                results.append((str(plist), text[:500]))
    return results


def main() -> int:
    cron_text = get_crontab()
    cron_hits = [
        line for line in cron_text.splitlines()
        if line.strip() and not line.lstrip().startswith("#") and TRIGGERS.search(line)
    ]
    launchd_hits = get_launchd_user_agents()

    if not cron_hits and not launchd_hits:
        print(json.dumps({
            "check": "behavior.background_jobs",
            "status": "ok",
            "evidence": "cron/launchd 未发现调用 claude/anthropic 的后台任务",
            "fix": "保持无定时批量调用。",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    parts = []
    if cron_hits:
        parts.append(f"crontab 发现 {len(cron_hits)} 条相关定时任务")
        for line in cron_hits[:3]:
            parts.append(f"  · {line.strip()[:150]}")
    if launchd_hits:
        parts.append(f"launchd plist 发现 {len(launchd_hits)} 个相关后台任务")
        for path, _ in launchd_hits[:3]:
            parts.append(f"  · {path}")

    evidence = "\n".join(parts)
    fix = (
        "定时批量调用 Claude = 机器人行为。\n"
        "• 删除 cron 项：`crontab -e` 去掉对应行\n"
        "• 卸载 launchd：`launchctl unload ~/Library/LaunchAgents/<name>.plist && rm <file>`\n"
        "• 合规替代：改走 Messages Batch API、或把它拆成你手动触发。"
    )

    print(json.dumps({
        "check": "behavior.background_jobs",
        "status": "high",
        "evidence": evidence,
        "fix": fix,
        "meta": {
            "cron_hits": cron_hits,
            "launchd_paths": [p for p, _ in launchd_hits],
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
