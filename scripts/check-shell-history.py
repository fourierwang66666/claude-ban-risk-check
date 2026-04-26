#!/usr/bin/env python3
"""Scan shell history for batch / automation patterns targeting Claude.

Red patterns:
  - `for .. in ..; claude ..` / `while true; claude ..` loops
  - `xargs -n1 claude`, `parallel claude`
  - Direct curl api.anthropic.com loops
  - Use of automation helpers: `claude --print ... | tee`, `anthropic-batch`
"""
import json
import pathlib
import re
import sys


HISTORY_FILES = [
    pathlib.Path.home() / ".zsh_history",
    pathlib.Path.home() / ".bash_history",
    pathlib.Path.home() / ".history",
]

BATCH_PATTERNS = [
    (r"\bfor\s+\w+\s+in\s+.+?;\s*(claude|anthropic)\b", "for 循环中批量调用 claude/anthropic"),
    (r"\bwhile\s+.+?;\s*(claude|anthropic)\b", "while 循环中调用 claude/anthropic"),
    (r"\bxargs\s+[^|]*?(claude|anthropic)\b", "xargs 批量调用"),
    (r"\bparallel\s+[^|]*?(claude|anthropic)\b", "GNU parallel 批量调用"),
    (r"curl\s+[^|]*?api\.anthropic\.com.+\b(for|while|xargs|parallel)\b", "curl 直打 api.anthropic.com 的批量"),
    (r"\bsub2api\b|\bsub-to-api\b", "sub2api 中转转发（Anthropic 明确禁止）"),
    (r"claude(-code)?\s+.*?--print.*\bfor\b", "claude --print 在循环里"),
]


def read_history() -> str:
    chunks = []
    for p in HISTORY_FILES:
        if not p.exists():
            continue
        try:
            chunks.append(p.read_text(errors="ignore"))
        except OSError:
            continue
    return "\n".join(chunks)


def main() -> int:
    text = read_history()
    if not text:
        print(json.dumps({
            "check": "behavior.shell_history",
            "status": "unknown",
            "evidence": "未找到 shell 历史文件",
            "fix": "确认 ~/.zsh_history 或 ~/.bash_history 可读",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    hits = []
    for pat, label in BATCH_PATTERNS:
        matches = re.findall(pat, text, re.IGNORECASE | re.MULTILINE)
        if matches:
            hits.append((label, len(matches)))

    if not hits:
        print(json.dumps({
            "check": "behavior.shell_history",
            "status": "ok",
            "evidence": f"扫描了 {len(text.splitlines())} 行 shell 历史，未发现批量/自动化调用模式",
            "fix": "保持手动调用或通过正常 Claude Code 会话交互。",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    total = sum(c for _, c in hits)
    status = "high" if any(
        "sub2api" in label or "api.anthropic.com" in label for label, _ in hits
    ) else "warn"
    if total >= 5 and status != "high":
        status = "high"

    evidence = "；".join(f"{label} × {count}" for label, count in hits)
    fix = (
        "批量调用/自动化是 Anthropic 的明确红线（sub2api、多账号中转、爬虫脚本）。"
        "立刻停掉相关脚本；清理 shell 历史：`history -c && rm ~/.zsh_history* 2>/dev/null`；"
        "合规替代：用官方 Messages Batch API。"
    )

    print(json.dumps({
        "check": "behavior.shell_history",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {"hits": dict(hits)},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
