#!/usr/bin/env python3
"""Analyze an OpenSSH syslog file for repeated password failures."""

import json
import re
import sys
from collections import defaultdict

MONTHS = {
    "Jan": 1,
    "Feb": 2,
    "Mar": 3,
    "Apr": 4,
    "May": 5,
    "Jun": 6,
    "Jul": 7,
    "Aug": 8,
    "Sep": 9,
    "Oct": 10,
    "Nov": 11,
    "Dec": 12,
}

# Match standard syslog prefix: "Mon DD HH:MM:SS host proc[pid]: message"
SYSLOG_RE = re.compile(
    r"^([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):\d{2}:\d{2}\s+\S+\s+\S+?:\s*(.*)$"
)

# Match the source address in " from <addr> port <port>"
FROM_PORT_RE = re.compile(r" from (\S+) port \d+(?=\s|$)")

TARGET_PREFIX = "Failed password for "


def analyze_log(path: str) -> dict:
    total_failed_passwords = 0
    failed_by_hour: dict[str, int] = {}
    failed_by_ip: dict[str, int] = defaultdict(int)
    ip_line_ids: dict[str, list[int]] = defaultdict(list)

    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line_num, raw_line in enumerate(fh, start=1):
            line = raw_line.rstrip("\r\n")
            if not line:
                continue

            match = SYSLOG_RE.match(line)
            if not match:
                continue

            month_str, day_str, hour_str, message = match.groups()
            month_num = MONTHS.get(month_str)
            if month_num is None:
                continue

            hour_key = f"{month_num:02d}-{int(day_str):02d} {hour_str}:00"
            if hour_key not in failed_by_hour:
                failed_by_hour[hour_key] = 0

            if message.startswith(TARGET_PREFIX):
                from_matches = list(FROM_PORT_RE.finditer(message))
                if not from_matches:
                    continue
                ip = from_matches[-1].group(1)
                total_failed_passwords += 1
                failed_by_hour[hour_key] += 1
                failed_by_ip[ip] += 1
                ip_line_ids[ip].append(line_num)

    leaders = []
    if failed_by_ip:
        max_count = max(failed_by_ip.values())
        if max_count > 0:
            for ip in sorted(failed_by_ip):
                if failed_by_ip[ip] == max_count:
                    leaders.append(
                        {
                            "ip": ip,
                            "count": max_count,
                            "line_ids": ip_line_ids[ip],
                        }
                    )

    return {
        "total_failed_passwords": total_failed_passwords,
        "failed_by_hour": dict(sorted(failed_by_hour.items())),
        "failed_by_ip": dict(sorted(failed_by_ip.items())),
        "leaders": leaders,
    }


def main() -> int:
    if len(sys.argv) < 2:
        sys.stderr.write("Usage: python3 solution.py <path-to-log>\n")
        return 1

    result = analyze_log(sys.argv[1])
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())