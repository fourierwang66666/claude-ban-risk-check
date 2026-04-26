#!/usr/bin/env python3
"""Analyze Claude Code session jsonl files for bot-like frequency patterns.

Red flags:
  - Sustained rate > 5 requests/second (pattern of a script, not a human)
  - Any 1-minute window with > 60 user-turn events
  - 24/7 usage without any multi-hour gaps (script running unattended)
"""
import json
import pathlib
import sys
from collections import defaultdict
from datetime import datetime, timedelta, timezone


PROJECTS = pathlib.Path.home() / ".claude" / "projects"


def iter_events(max_days: int = 7):
    """Yield (ts, session_id, type) tuples from the last max_days."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=max_days)
    for jsonl in PROJECTS.rglob("*.jsonl"):
        try:
            with jsonl.open() as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        row = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    ts_str = row.get("timestamp")
                    if not ts_str:
                        continue
                    try:
                        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                    except ValueError:
                        continue
                    if ts < cutoff:
                        continue
                    yield ts, row.get("sessionId", ""), row.get("type", "")
        except OSError:
            continue


def main() -> int:
    events = list(iter_events(max_days=7))
    if not events:
        print(json.dumps({
            "check": "behavior.session_frequency",
            "status": "unknown",
            "evidence": "近 7 天无会话数据（未用 Claude Code 或 jsonl 未生成）",
            "fix": "属正常情况，继续使用后再体检。",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    events.sort(key=lambda e: e[0])
    user_events = [(ts, sid) for ts, sid, t in events if t == "user"]

    # Burst: max events in any 1-second sliding window
    max_per_second = 0
    if user_events:
        buckets = defaultdict(int)
        for ts, _ in user_events:
            buckets[int(ts.timestamp())] += 1
        max_per_second = max(buckets.values()) if buckets else 0

    # Max in any 60-second rolling window
    max_per_minute = 0
    if user_events:
        minute_buckets = defaultdict(int)
        for ts, _ in user_events:
            minute_buckets[int(ts.timestamp()) // 60] += 1
        max_per_minute = max(minute_buckets.values()) if minute_buckets else 0

    # Gap analysis: longest gap between any two adjacent user events in last 3 days
    three_day_cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    recent_user = [ts for ts, _ in user_events if ts > three_day_cutoff]
    max_gap_hours = 0.0
    if len(recent_user) > 1:
        gaps = [(recent_user[i + 1] - recent_user[i]).total_seconds() / 3600
                for i in range(len(recent_user) - 1)]
        max_gap_hours = max(gaps) if gaps else 0.0

    findings = []
    status = "ok"

    if max_per_second > 5:
        status = "high"
        findings.append(f"某秒内 {max_per_second} 次用户事件（>5/秒 = 脚本行为特征）")
    elif max_per_second > 3:
        if status != "high":
            status = "warn"
        findings.append(f"某秒内 {max_per_second} 次用户事件（接近脚本阈值）")

    if max_per_minute > 60:
        status = "high" if status != "high" else status
        findings.append(f"某分钟内 {max_per_minute} 次用户事件（持续高频）")

    if len(recent_user) > 200 and max_gap_hours < 2.0:
        status = "high" if status != "high" else status
        findings.append(f"近 3 天 {len(recent_user)} 次用户事件且最长间隔仅 {max_gap_hours:.1f} 小时（疑似 24/7 自动化）")

    if status == "ok":
        evidence = (
            f"近 7 天用户事件 {len(user_events)} 次；峰值 {max_per_second}/秒、{max_per_minute}/分；"
            f"近 3 天最长间隔 {max_gap_hours:.1f} 小时（正常人类节奏）"
        )
        fix = "保持当前使用节奏即可。"
    else:
        evidence = "；".join(findings) + f"  [总量 {len(user_events)} / 7d]"
        fix = (
            "API 调用节奏：单秒 ≤5 次、有自然间隔、有长短对话、偶尔编辑。"
            "如果是脚本批量调用 → 停掉脚本，用 Claude API 官方 batch 接口而非循环调用。"
        )

    print(json.dumps({
        "check": "behavior.session_frequency",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {
            "user_events_7d": len(user_events),
            "max_per_second": max_per_second,
            "max_per_minute": max_per_minute,
            "max_gap_hours_3d": round(max_gap_hours, 2),
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
