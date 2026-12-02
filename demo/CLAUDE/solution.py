#!/usr/bin/env python3
import sys, re, json

MONTHS = {m: i + 1 for i, m in enumerate(
    "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}
PREFIX = re.compile(r"^([A-Z][a-z]{2}) +(\d{1,2}) (\d{2}):\d{2}:\d{2} \S+ [^:\s]*?: ?(.*)$", re.S)
FROM = re.compile(r" from (\S+) port ")
KEY = "Failed password for "


def main():
    path = sys.argv[1]
    with open(path, "rb") as f:
        data = f.read().decode("utf-8", errors="replace")
    lines = data.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    by_hour, by_ip, ip_lines = {}, {}, {}
    total = 0
    for n, raw in enumerate(lines, 1):
        line = raw.rstrip("\r")
        m = PREFIX.match(line)
        if not m or m.group(1) not in MONTHS:
            continue
        key = "%02d-%02d %s:00" % (MONTHS[m.group(1)], int(m.group(2)), m.group(3))
        by_hour.setdefault(key, 0)
        msg = m.group(4)
        if msg.startswith(KEY):
            fm = FROM.search(msg)
            if not fm:
                continue
            ip = fm.group(1)
            total += 1
            by_hour[key] += 1
            by_ip[ip] = by_ip.get(ip, 0) + 1
            ip_lines.setdefault(ip, []).append(n)
    leaders = []
    if by_ip:
        top = max(by_ip.values())
        for ip in sorted(by_ip):
            if by_ip[ip] == top:
                leaders.append({"ip": ip, "count": top, "line_ids": ip_lines[ip]})
    print(json.dumps({
        "total_failed_passwords": total,
        "failed_by_hour": by_hour,
        "failed_by_ip": by_ip,
        "leaders": leaders,
    }))


if __name__ == "__main__":
    main()
