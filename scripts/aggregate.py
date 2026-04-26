#!/usr/bin/env python3
"""Run every check script, collect JSON results, compute weighted risk score.

Output: single JSON object:
  {
    "score": 0-100 (0 = safest, 100 = definitely banned soon),
    "level": "safe" | "watchful" | "at_risk" | "critical",
    "checks": [ {check, status, evidence, fix, weight, points}, ... ],
    "errors": [ "check-xyz.py: <traceback snippet>", ... ]
  }

Weights reflect封号因子的相对权重 (from the source material):
  env.ip_type          30  # machine-room IP is #1 cause
  env.ip_stability     15  # cross-region jumps
  env.locale          10  # tz/lang/IP mismatch
  env.proxy            8
  env.dns              7
  account.footprint   20  # multi-key rotation / multi-device sync
  behavior.sessions   15
  behavior.shell      15  # batch/sub2api = instant ban
  behavior.background 10  # cron/launchd

Status → points multiplier:
  ok       0.00
  warn     0.50
  high     1.00
  unknown  0.20   (modest penalty — don't count heavily against missing data)
"""
import json
import os
import pathlib
import subprocess
import sys


SCRIPTS_DIR = pathlib.Path(__file__).parent

# Order matters: ip first so downstream checks can reuse IP_COUNTRY env
CHECKS = [
    ("check-ip.py",            30),
    ("check-ip-stability.py",  15),
    ("check-timezone.py",      10),
    ("check-proxy.py",          8),
    ("check-dns.py",            7),
    ("check-account.py",       20),
    ("check-sessions.py",      15),
    ("check-shell-history.py", 15),
    ("check-cron.py",          10),
]

STATUS_MULT = {"ok": 0.00, "warn": 0.50, "high": 1.00, "unknown": 0.20}


def run_check(script: str, env: dict) -> tuple[dict | None, str | None]:
    path = SCRIPTS_DIR / script
    try:
        proc = subprocess.run(
            [sys.executable, str(path)],
            capture_output=True, text=True, timeout=15, env=env,
        )
    except subprocess.TimeoutExpired:
        return None, f"{script}: 超时"
    except (OSError, subprocess.SubprocessError) as e:
        return None, f"{script}: {e}"
    if proc.returncode != 0:
        return None, f"{script}: exit={proc.returncode} stderr={proc.stderr[:200]}"
    try:
        return json.loads(proc.stdout.strip().splitlines()[-1]), None
    except (json.JSONDecodeError, IndexError):
        return None, f"{script}: 输出非合法 JSON: {proc.stdout[:200]}"


def level_from_score(score: float) -> str:
    if score < 15:
        return "safe"
    if score < 35:
        return "watchful"
    if score < 60:
        return "at_risk"
    return "critical"


def main() -> int:
    env = os.environ.copy()

    # Run IP check first to seed IP_COUNTRY for downstream checks.
    results = []
    errors = []

    ip_result, err = run_check("check-ip.py", env)
    if err:
        errors.append(err)
    if ip_result:
        results.append(("check-ip.py", 30, ip_result))
        country = (ip_result.get("meta") or {}).get("country")
        if country and country != "?":
            env["IP_COUNTRY"] = country

    for script, weight in CHECKS:
        if script == "check-ip.py":
            continue
        res, err = run_check(script, env)
        if err:
            errors.append(err)
            continue
        if res:
            results.append((script, weight, res))

    total_weight = sum(w for _, w, _ in results) or 1
    total_points = 0.0
    check_rows = []
    for script, weight, r in results:
        status = r.get("status", "unknown")
        mult = STATUS_MULT.get(status, 0.2)
        points = weight * mult
        total_points += points
        check_rows.append({
            "script": script,
            "check": r.get("check", script),
            "status": status,
            "evidence": r.get("evidence", ""),
            "fix": r.get("fix", ""),
            "weight": weight,
            "points": round(points, 1),
            "meta": r.get("meta", {}),
        })

    # Normalize: if all checks fired, total_weight == sum of CHECKS weights (130)
    # Score out of 100 = total_points / total_weight * 100
    score = round(total_points / total_weight * 100, 1)

    output = {
        "score": score,
        "level": level_from_score(score),
        "checks": check_rows,
        "errors": errors,
        "summary": {
            "total_weight": total_weight,
            "total_points": round(total_points, 1),
            "counts": {
                s: sum(1 for r in check_rows if r["status"] == s)
                for s in ("ok", "warn", "high", "unknown")
            },
        },
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
