import json
import re
import sys
from collections import defaultdict


MONTHS = dict(zip("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), range(1, 13)))
TIMESTAMP = re.compile(r"^(\w{3}) +(\d{1,2}) (\d{2}):\d{2}:\d{2} ")


def investigate(path):
    by_hour = defaultdict(int)
    evidence = defaultdict(list)
    total = 0
    with open(path, encoding="utf-8", errors="surrogateescape", newline="\n") as log:
        for line_id, line in enumerate(log, 1):
            stamp = TIMESTAMP.match(line)
            if stamp is None:
                raise ValueError(f"Missing syslog timestamp on line {line_id}")
            month, day, hour = stamp.groups()
            bucket = (MONTHS[month], int(day), hour)
            _, _, message = line.partition(": ")
            failed = message.startswith("Failed password for ")
            by_hour[bucket] += int(failed)
            if failed:
                before_port, port_marker, _ = message.rpartition(" port ")
                _, from_marker, source = before_port.rpartition(" from ")
                if not (port_marker and from_marker and source):
                    raise ValueError(f"Missing failure source on line {line_id}")
                evidence[source].append(line_id)
                total += 1

    by_ip = {source: len(lines) for source, lines in evidence.items()}
    highest = max(by_ip.values(), default=0)
    return {
        "total_failed_passwords": total,
        "failed_by_hour": {
            f"{month:02d}-{day:02d} {hour}:00": count
            for (month, day, hour), count in by_hour.items()
        },
        "failed_by_ip": by_ip,
        "leaders": [
            {"ip": source, "count": count, "line_ids": evidence[source]}
            for source, count in by_ip.items() if count == highest
        ],
    }


if __name__ == "__main__":
    json.dump(investigate(sys.argv[1]), sys.stdout, separators=(",", ":"))
    print()
