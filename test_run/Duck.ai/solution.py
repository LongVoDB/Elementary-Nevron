#!/usr/bin/env python3
import json
import re
import sys
from collections import Counter, defaultdict

SYSLOG_RE = re.compile(
    r"^([A-Z][a-z]{2})\s+(\d{1,2})\s+"
    r"(\d{2}):\d{2}:\d{2}\s+\S+\s+[^:]+:\s?(.*)$"
)
FAILURE_PREFIX = "Failed password for "
ADDRESS_RE = re.compile(r" from (\S+) port ")

MONTHS = {
    "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
    "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
    "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12",
}


def main():
    if len(sys.argv) != 2:
        raise SystemExit(f"Usage: {sys.argv[0]} <input_path>")

    hour_records = Counter()
    failed_by_hour = Counter()
    failed_by_ip = Counter()
    line_ids_by_ip = defaultdict(list)
    total_failed_passwords = 0

    with open(sys.argv[1], "r", encoding="utf-8", errors="replace") as source:
        for line_number, physical_line in enumerate(source, start=1):
            line = physical_line.rstrip("\r\n")
            match = SYSLOG_RE.match(line)
            if not match:
                continue

            month, day, hour, message = match.groups()
            month_number = MONTHS.get(month)
            if month_number is None:
                continue

            hour_key = f"{month_number}-{int(day):02d} {hour}:00"
            hour_records[hour_key] += 1

            if not message.startswith(FAILURE_PREFIX):
                continue

            address_match = ADDRESS_RE.search(message)
            if address_match is None:
                continue

            address = address_match.group(1)
            total_failed_passwords += 1
            failed_by_hour[hour_key] += 1
            failed_by_ip[address] += 1
            line_ids_by_ip[address].append(line_number)

    if failed_by_ip:
        largest_count = max(failed_by_ip.values())
        leaders = [
            {
                "ip": address,
                "count": count,
                "line_ids": line_ids_by_ip[address],
            }
            for address, count in sorted(failed_by_ip.items())
            if count == largest_count
        ]
    else:
        leaders = []

    result = {
        "total_failed_passwords": total_failed_passwords,
        "failed_by_hour": {
            hour: failed_by_hour.get(hour, 0)
            for hour in sorted(hour_records)
        },
        "failed_by_ip": dict(sorted(failed_by_ip.items())),
        "leaders": leaders,
    }
    print(json.dumps(result))


if __name__ == "__main__":
    main()
