#!/usr/bin/env python3
"""Check consistency between system timezone / language / IP geolocation.

Red flag: US IP + Asia/Shanghai timezone + zh_CN language = obvious proxy user.

Reads the IP result from stdin or env $IP_COUNTRY; otherwise probes IP itself.
"""
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request


COUNTRY_TO_TIMEZONES = {
    "US": {"America/"},
    "JP": {"Asia/Tokyo"},
    "SG": {"Asia/Singapore"},
    "KR": {"Asia/Seoul"},
    "GB": {"Europe/London"},
    "DE": {"Europe/Berlin"},
    "FR": {"Europe/Paris"},
    "AU": {"Australia/"},
    "CA": {"America/"},
    "HK": {"Asia/Hong_Kong"},
    "TW": {"Asia/Taipei"},
    "CN": {"Asia/Shanghai", "Asia/Urumqi", "Asia/Chongqing"},
}

COUNTRY_TO_LANGS = {
    "US": {"en"}, "GB": {"en"}, "AU": {"en"}, "CA": {"en", "fr"},
    "JP": {"ja"}, "KR": {"ko"}, "SG": {"en", "zh"},
    "DE": {"de"}, "FR": {"fr"}, "HK": {"zh", "en"}, "TW": {"zh"},
    "CN": {"zh"},
}


def get_system_tz() -> str:
    tz = os.environ.get("TZ")
    if tz:
        return tz
    try:
        link = os.readlink("/etc/localtime")
        idx = link.find("zoneinfo/")
        if idx >= 0:
            return link[idx + len("zoneinfo/"):]
    except OSError:
        pass
    try:
        out = subprocess.check_output(["date", "+%Z"], text=True, timeout=2).strip()
        return out
    except (subprocess.SubprocessError, FileNotFoundError):
        return "?"


def get_system_lang() -> str:
    for key in ("LANG", "LC_ALL", "LC_MESSAGES"):
        v = os.environ.get(key)
        if v:
            return v
    try:
        out = subprocess.check_output(
            ["defaults", "read", "-g", "AppleLanguages"], text=True, timeout=2
        )
        return out.strip().split("\n")[1].strip().strip(",").strip('"') if "\n" in out else out.strip()
    except (subprocess.SubprocessError, FileNotFoundError):
        return "?"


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
    tz = get_system_tz()
    lang = get_system_lang()
    country = get_ip_country()

    mismatches = []

    if country != "?" and country in COUNTRY_TO_TIMEZONES:
        expected_tzs = COUNTRY_TO_TIMEZONES[country]
        if not any(tz.startswith(p) or tz == p for p in expected_tzs):
            mismatches.append(f"时区 {tz} 与 IP 国家 {country} 不一致（期望 {'/'.join(sorted(expected_tzs))} 开头）")

    lang_prefix = lang.split("_")[0].split(".")[0].lower() if lang != "?" else "?"
    if country != "?" and country in COUNTRY_TO_LANGS and lang_prefix != "?":
        if lang_prefix not in COUNTRY_TO_LANGS[country]:
            mismatches.append(f"系统语言 {lang} 与 IP 国家 {country} 不一致（期望 {'/'.join(sorted(COUNTRY_TO_LANGS[country]))}）")

    if mismatches:
        status = "high"
        evidence = "；".join(mismatches) + f"  [tz={tz} lang={lang} ip_country={country}]"
        fix = (
            "三项需对齐到 IP 归属国：\n"
            "  • 临时改时区（macOS）：sudo systemsetup -settimezone America/Los_Angeles\n"
            "  • 系统设置 → 语言与地区 → 首选语言设为英语（美）\n"
            "  • 或反过来：把代理出口换回与系统时区/语言一致的地区（国内用户更建议）"
        )
    elif country == "?" or tz == "?" or lang == "?":
        status = "unknown"
        evidence = f"部分信息缺失：tz={tz} lang={lang} ip_country={country}"
        fix = "检查网络或 defaults/readlink 命令是否可用"
    else:
        status = "ok"
        evidence = f"时区/语言/IP 国家一致：tz={tz} lang={lang} ip_country={country}"
        fix = "保持当前一致性。"

    print(json.dumps({
        "check": "env.locale_consistency",
        "status": status,
        "evidence": evidence,
        "fix": fix,
        "meta": {"tz": tz, "lang": lang, "ip_country": country},
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
