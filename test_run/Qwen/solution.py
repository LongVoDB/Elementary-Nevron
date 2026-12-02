import sys
import json
import re
from collections import defaultdict

def solve(input_path):
    months = {
        "Jan": "01", "Feb": "02", "Mar": "03", "Apr": "04",
        "May": "05", "Jun": "06", "Jul": "07", "Aug": "08",
        "Sep": "09", "Oct": "10", "Nov": "11", "Dec": "12"
    }

    # Regex to extract date and hour from any valid syslog line
    hour_pattern = re.compile(r"^([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):\d{2}:\d{2}")

    # Regex to match failed password lines:
    # - Starts with syslog timestamp
    # - Followed by hostname and process info ending with ': '
    # - Message begins exactly with 'Failed password for '
    # - Address is between ' from ' and ' port '
    failed_pattern = re.compile(
        r"^([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):\d{2}:\d{2}\s+.*?:\s+"
        r"Failed password for .*? from ([^\s]+) port "
    )

    observed_hours = set()
    failed_by_hour = defaultdict(int)
    failed_by_ip = defaultdict(int)
    ip_line_ids = defaultdict(list)

    total_failed = 0

    try:
        with open(input_path, 'r', encoding='utf-8', errors='replace') as f:
            for line_num, line in enumerate(f, 1):
                # Strip trailing newline characters for consistent matching
                line = line.rstrip('\n\r')

                # Track all observed hours from any valid syslog record
                h_match = hour_pattern.match(line)
                if h_match:
                    month_str, day, hour = h_match.groups()
                    mm = months.get(month_str, "00")
                    dd = day.zfill(2)
                    hh = hour
                    hour_key = f"{mm}-{dd} {hh}:00"
                    observed_hours.add(hour_key)

                    # Check if this specific record is a failed password attempt
                    f_match = failed_pattern.match(line)
                    if f_match:
                        _, _, _, ip = f_match.groups()
                        total_failed += 1
                        failed_by_hour[hour_key] += 1
                        failed_by_ip[ip] += 1
                        ip_line_ids[ip].append(line_num)

    except FileNotFoundError:
        # Empty input yields total 0, empty mappings, empty leaders
        pass

    # Build failed_by_hour for all observed hours (even if 0 failures)
    final_failed_by_hour = {h: failed_by_hour.get(h, 0) for h in sorted(observed_hours)}

    # Find the largest positive count for leaders
    max_count = 0
    for count in failed_by_ip.values():
        if count > max_count:
            max_count = count

    leaders = []
    if max_count > 0:
        for ip, count in failed_by_ip.items():
            if count == max_count:
                leaders.append({
                    "ip": ip,
                    "count": count,
                    "line_ids": sorted(ip_line_ids[ip])
                })

    # Sort leaders by IP for deterministic output
    leaders.sort(key=lambda x: x["ip"])

    # Sort failed_by_ip by IP for deterministic output
    final_failed_by_ip = {ip: count for ip, count in sorted(failed_by_ip.items())}

    result = {
        "total_failed_passwords": total_failed,
        "failed_by_hour": final_failed_by_hour,
        "failed_by_ip": final_failed_by_ip,
        "leaders": leaders
    }

    print(json.dumps(result))

if __name__ == "__main__":
    if len(sys.argv) > 1:
        solve(sys.argv[1])
