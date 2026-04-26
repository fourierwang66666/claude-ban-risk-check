#!/usr/bin/env python3
"""Check current public IP: type, abuse score, shared-user indicator.

Primary source: ipapi.is (free, no key, 1000/day)
  Returns is_datacenter, is_vpn, is_proxy, is_abuser, abuser_score (0-1),
  company.type (hosting/isp/business), and ASN info.

Optional escalation: AbuseIPDB (set $ABUSEIPDB_KEY)
  Returns abuseConfidenceScore (0-100) and numDistinctUsers — the literal
  count of distinct users who have reported this IP. When available, we take
  the stricter of the two signals.

Fallback: ipapi.co (if ipapi.is unreachable)

Output: single-line JSON with fields check, status, evidence, fix, meta.
"""
import json
import os
import socket
import sys
import urllib.error
import urllib.request


TIMEOUT = 6


def fetch(url: str, headers: dict | None = None) -> dict | None:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "claude-ban-risk-check/1.0", **(headers or {})},
        )
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, socket.timeout, json.JSONDecodeError, ConnectionError, TimeoutError):
        return None


def query_ipapi_is() -> dict | None:
    return fetch("https://api.ipapi.is/")


def query_ipapi_co() -> dict | None:
    return fetch("https://ipapi.co/json/")


def query_abuseipdb(ip: str, key: str) -> dict | None:
    data = fetch(
        f"https://api.abuseipdb.com/api/v2/check?ipAddress={ip}&maxAgeInDays=90",
        headers={"Key": key, "Accept": "application/json"},
    )
    if isinstance(data, dict):
        return data.get("data")
    return None


def classify(info: dict, abuse: dict | None) -> tuple[str, list[str]]:
    """Return (status, reason_lines) based on combined signals."""
    reasons: list[str] = []
    signals_high: list[str] = []
    signals_warn: list[str] = []

    is_dc = info.get("is_datacenter")
    is_vpn = info.get("is_vpn")
    is_proxy = info.get("is_proxy")
    is_abuser = info.get("is_abuser")
    is_mobile = info.get("is_mobile")
    abuser_score = info.get("abuser_score")  # 0-1 from ipapi.is
    company_type = ((info.get("company") or {}).get("type") or "").lower()

    if is_vpn:
        signals_high.append("ipapi.is 识别为 VPN 出口（大量用户共用）")
    if is_proxy:
        signals_high.append("ipapi.is 识别为代理 IP")
    if is_dc or company_type == "hosting":
        signals_high.append("数据中心/机房 IP（非消费者网络，常被脚本/云服务共用）")
    if is_abuser:
        signals_high.append("ipapi.is 历史滥用标记 = true")
    if isinstance(abuser_score, (int, float)) and abuser_score >= 0.5:
        signals_high.append(f"ipapi.is abuser_score={abuser_score:.2f}（≥0.5 高风险）")
    elif isinstance(abuser_score, (int, float)) and abuser_score >= 0.15:
        signals_warn.append(f"ipapi.is abuser_score={abuser_score:.2f}（0.15-0.5 有历史滥用）")

    if is_mobile and not signals_high:
        signals_warn.append("移动运营商 NAT 出口（数百至数千人共用）")

    if abuse:
        conf = abuse.get("abuseConfidenceScore", 0)
        n_users = abuse.get("numDistinctUsers", 0)
        total_reports = abuse.get("totalReports", 0)
        if conf >= 50:
            signals_high.append(f"AbuseIPDB 置信度 {conf}/100，{n_users} 个独立用户举报过，共 {total_reports} 次")
        elif conf >= 15:
            signals_warn.append(f"AbuseIPDB 置信度 {conf}/100，{n_users} 个用户举报过")
        elif n_users >= 3:
            signals_warn.append(f"AbuseIPDB 共 {n_users} 个独立用户举报过（置信度低但被多人盯上）")

    if signals_high:
        return "high", signals_high + signals_warn
    if signals_warn:
        return "warn", signals_warn
    return "ok", ["住宅 ISP IP，无 VPN/代理/滥用标记"]


def main() -> int:
    ipapi_is = query_ipapi_is()
    info = ipapi_is
    source = "ipapi.is"

    if not info:
        info = query_ipapi_co()
        source = "ipapi.co"
        if info:
            # Normalize ipapi.co shape into our expected fields
            org = (info.get("org") or "").lower()
            info = {
                "ip": info.get("ip"),
                "location": {"country_code": info.get("country_code"), "city": info.get("city"), "state": info.get("region")},
                "company": {"name": info.get("org"), "type": "hosting" if any(k in org for k in ["amazon", "google", "azure", "digitalocean", "linode", "aliyun", "hosting"]) else "isp"},
                "asn": {"asn": info.get("asn"), "org": info.get("org")},
                "is_datacenter": any(k in org for k in ["amazon", "aws", "google", "microsoft", "azure", "digitalocean", "linode", "vultr", "ovh", "hetzner", "aliyun", "alibaba", "tencent", "oracle", "hosting", "datacenter"]),
            }

    if not info:
        print(json.dumps({
            "check": "env.ip_type",
            "status": "unknown",
            "evidence": "无法连接 IP 信息源（ipapi.is / ipapi.co 都不可达）",
            "fix": "检查网络或代理配置后重试",
            "meta": {},
        }, ensure_ascii=False))
        return 0

    ip = info.get("ip") or "?"
    loc = info.get("location") or {}
    country = loc.get("country_code") or loc.get("country") or info.get("country") or "?"
    city = loc.get("city") or ""
    state = loc.get("state") or ""
    company = info.get("company") or {}
    company_name = company.get("name") or (info.get("asn") or {}).get("org") or ""

    # Optional AbuseIPDB escalation
    abuse = None
    key = os.environ.get("ABUSEIPDB_KEY")
    if key and ip != "?":
        abuse = query_abuseipdb(ip, key)

    status, reasons = classify(info, abuse)

    abuse_summary = ""
    if abuse:
        abuse_summary = (
            f"  AbuseIPDB：置信度 {abuse.get('abuseConfidenceScore', 0)}/100、"
            f"独立举报人 {abuse.get('numDistinctUsers', 0)}、总举报 {abuse.get('totalReports', 0)} 次"
        )
    elif key:
        abuse_summary = "  AbuseIPDB 查询失败（key 错误或限流）"
    else:
        abuse_summary = "  AbuseIPDB 未启用（设 ABUSEIPDB_KEY 环境变量可获得独立举报人数）"

    evidence = (
        f"[{source}] IP={ip}  国家={country}  地区={state}/{city}  "
        f"运营商={company_name}\n判断：" + "；".join(reasons) + abuse_summary
    )

    fix_by_status = {
        "ok": "住宅 IP 是最稳选项。保持同一 IP 长期不换，风险最低。",
        "warn": "有中等风险信号。尽量切换到固定住宅 IP（静态住宅代理而非机场 VPN）。",
        "high": (
            "出口 IP 被大量用户共用 / 有滥用记录，是封号首因。换用静态住宅代理"
            "（BrightData / IPRoyal / Oxylabs 的 residential 套餐，选美/日/新长期不换）；"
            "不要用机场 VPN、公共 VPN 或云服务器出口。"
        ),
        "unknown": "检查网络或代理配置后重试。",
    }

    print(json.dumps({
        "check": "env.ip_type",
        "status": status,
        "evidence": evidence,
        "fix": fix_by_status[status],
        "meta": {
            "source": source,
            "ip": ip,
            "country": country,
            "state": state,
            "city": city,
            "company": company_name,
            "is_datacenter": info.get("is_datacenter"),
            "is_vpn": info.get("is_vpn"),
            "is_proxy": info.get("is_proxy"),
            "is_mobile": info.get("is_mobile"),
            "abuser_score": info.get("abuser_score"),
            "abuseipdb_confidence": (abuse or {}).get("abuseConfidenceScore"),
            "abuseipdb_num_users": (abuse or {}).get("numDistinctUsers"),
            "abuseipdb_total_reports": (abuse or {}).get("totalReports"),
        },
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
