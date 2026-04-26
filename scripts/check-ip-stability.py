#!/usr/bin/env python3
"""Track public-IP history across runs. Flags cross-region jumps within 1 hour.

Claude Code doesn't log client-side IP on each request, so we can't audit
past requests directly. Instead, this script appends a row on every run to
~/.claude/skills/claude-ban-risk-check/.cache/ip-history.jsonl, and reports:
  - OK: only one IP/country seen in last 7 days
  - WARN: multiple IPs but same country
  - HIGH: country jumps within 1 hour

First run shows status=unknown with a "baseline recorded" note — this is
expected and not a problem.
"""
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone


CACHE = pathlib.Path.home() / ".claude" / "skills" / "claude-ban-risk-check" / ".cache" / "ip-history.jsonl"


def current_ip() -> tuple[str, str]:
    try:
        req = urllib.request.Request(
            "https://ipapi.co/json/", headers={"User-Agent": "claude-ban-risk-check/1.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("ip", "?"), data.get("country", "?")
    except (urllib.error.URLError, OSError, json.JSONDecodeError):
        return "?", "?"


def load_history() -> list[dict]:
    if not CACHE.exists():
        return []
    rows = []
    for line in CACHE.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def append_history(ip: str, country: str) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    row = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "ip": ip,
        "country": country,
    }
    with CACHE.open("a") as f:
        f.write(json.dumps(row) + "\n")


def main() -> int:
    ip, country = current_ip()
    if ip == "?":
        print(json.dumps({
            "check": "env.ip_stability",
            "status": "unknown",
            "evidence": "无法获取当前公网 IP",
            "fix": "检查网络",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    history = load_history()
    append_history(ip, country)

    recent = [r for r in history if r.get("ts") and
              datetime.fromisoformat(r["ts"]) > datetime.now(timezone.utc) - timedelta(days=7)]

    if not recent:
        status = "unknown"
        evidence = f"首次记录：IP={ip} 国家={country}（已写入基线，后续运行才能判断稳定性）"
        fix = "保持同一 IP 长期使用；下次体检时本项会有对比数据。"
    else:
        unique_ips = sorted({r["ip"] for r in recent} | {ip})
        unique_countries = sorted({r["country"] for r in recent} | {country})

        # Check 1h cross-country jumps
        jumps = []
        sorted_history = sorted(recent + [{"ts": datetime.now(timezone.utc).isoformat(), "ip": ip, "country": country}],
                                key=lambda r: r["ts"])
        for i in range(1, len(sorted_history)):
            prev, cur = sorted_history[i - 1], sorted_history[i]
            if prev["country"] != cur["country"] and prev["country"] != "?" and cur["country"] != "?":
                dt = datetime.fromisoformat(cur["ts"]) - datetime.fromisoformat(prev["ts"])
                if dt < timedelta(hours=1):
                    jumps.append(f"{prev['country']}({prev['ip']}) → {cur['country']}({cur['ip']}) 间隔 {int(dt.total_seconds() / 60)}min")

        if jumps:
            status = "high"
            evidence = "7 天内存在 1 小时内跨国 IP 跳变：" + "；".join(jumps[:3])
            fix = "固定一个地区（美/日/新）长期不换；1 小时内跨国 = 极高风险。如必须切换，至少间隔 24 小时。"
        elif len(unique_countries) > 1:
            status = "warn"
            evidence = f"7 天内出现过多个国家：{unique_countries}（间隔已超 1 小时，风险可控但非最优）"
            fix = "尽量固定在一个地区；跨国切换频率越低越好。"
        elif len(unique_ips) > 5:
            status = "warn"
            evidence = f"7 天内出现 {len(unique_ips)} 个不同 IP（同国家），说明代理在轮换出口"
            fix = "改用静态住宅代理（固定 IP），动态住宅也会触发行为异常告警。"
        else:
            status = "ok"
            evidence = f"7 天内 IP 稳定：{unique_ips}  国家：{unique_countries}"
            fix = "保持当前稳定性。"

    print(json.dumps({
        "check": "env.ip_stability",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {"current_ip": ip, "current_country": country, "history_count": len(history)},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
