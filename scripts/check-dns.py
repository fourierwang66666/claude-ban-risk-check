#!/usr/bin/env python3
"""Check DNS resolver vs IP egress location.

Classic leak scenario: proxy tunnels HTTPS through US egress, but DNS still
resolves via local Chinese ISP (114.114.114.114 / 223.5.5.5), so browser
fingerprint mismatches geography. Anthropic can correlate this.

macOS: `scutil --dns` lists active resolvers.
Linux: /etc/resolv.conf.
"""
import json
import os
import pathlib
import platform
import re
import subprocess
import sys
import urllib.error
import urllib.request


CN_ONLY_RESOLVERS = {
    "114.114.114.114", "114.114.115.115",  # 114 DNS
    "223.5.5.5", "223.6.6.6",              # Ali DNS
    "119.29.29.29", "182.254.116.116",     # DNSPod
    "180.76.76.76",                        # Baidu
    "240C::6666", "240c::6666",            # CN IPv6
}

GLOBAL_RESOLVERS = {
    "1.1.1.1", "1.0.0.1",                  # Cloudflare
    "8.8.8.8", "8.8.4.4",                  # Google
    "9.9.9.9", "149.112.112.112",          # Quad9
    "208.67.222.222", "208.67.220.220",    # OpenDNS
}


def get_resolvers_macos() -> list[str]:
    try:
        out = subprocess.check_output(["scutil", "--dns"], text=True, timeout=3)
    except (subprocess.SubprocessError, FileNotFoundError):
        return []
    resolvers = []
    for line in out.splitlines():
        m = re.search(r"nameserver\[\d+\]\s*:\s*(\S+)", line)
        if m:
            resolvers.append(m.group(1))
    seen = set()
    out_list = []
    for r in resolvers:
        if r not in seen:
            seen.add(r)
            out_list.append(r)
    return out_list


def get_resolvers_linux() -> list[str]:
    try:
        text = pathlib.Path("/etc/resolv.conf").read_text()
    except OSError:
        return []
    return re.findall(r"^\s*nameserver\s+(\S+)", text, re.MULTILINE)


def get_ip_country() -> str:
    c = os.environ.get("IP_COUNTRY")
    if c:
        return c
    try:
        req = urllib.request.Request(
            "https://ipapi.co/country/", headers={"User-Agent": "claude-ban-risk-check/1.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.read().decode("utf-8").strip()
    except (urllib.error.URLError, OSError):
        return "?"


def main() -> int:
    if platform.system() == "Darwin":
        resolvers = get_resolvers_macos()
    else:
        resolvers = get_resolvers_linux()

    if not resolvers:
        print(json.dumps({
            "check": "env.dns",
            "status": "unknown",
            "evidence": "无法读取 DNS 解析器（scutil/resolv.conf 不可用）",
            "fix": "手动检查系统网络设置中的 DNS",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    country = get_ip_country()
    cn_resolvers = [r for r in resolvers if r in CN_ONLY_RESOLVERS]
    global_resolvers = [r for r in resolvers if r in GLOBAL_RESOLVERS]
    lan_only = all(r.startswith(("192.168.", "10.", "172.", "fe80", "fd")) for r in resolvers)

    if country not in ("?", "CN") and cn_resolvers:
        status = "high"
        evidence = (
            f"IP 出口国家 {country} 但 DNS 仍在用国内解析器 {cn_resolvers}。"
            "这是典型 DNS 泄露，出口 IP 与 DNS 查询源国家不一致。"
        )
        fix = (
            "把 DNS 改成与出口 IP 同国的公共解析器：\n"
            "  系统设置 → 网络 → 当前网卡 → 详细信息 → DNS → 只填 1.1.1.1 / 8.8.8.8\n"
            "或在代理软件里开启 'remote DNS / DNS over proxy'。"
        )
    elif country == "CN" and global_resolvers and not cn_resolvers:
        status = "warn"
        evidence = f"IP 在 CN 但只用海外 DNS {global_resolvers}，可能解析缓慢或被污染。"
        fix = "国内网络使用海外 DNS 会影响速度但不增加封号风险，可忽略；如需更稳可混合配置。"
    elif lan_only:
        status = "unknown"
        evidence = f"仅检测到 LAN DNS：{resolvers}（可能是路由器转发），无法判断真实出口"
        fix = "检查路由器的上游 DNS，或在系统 DNS 设置里手动填写公共 DNS 以便判断"
    else:
        status = "ok"
        evidence = f"DNS 解析器：{resolvers}  IP 国家：{country}（未检测到泄露）"
        fix = "保持当前 DNS 与 IP 出口的一致性。"

    print(json.dumps({
        "check": "env.dns",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {"resolvers": resolvers, "ip_country": country},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
