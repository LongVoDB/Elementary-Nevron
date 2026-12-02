#!/usr/bin/env python3
"""Count exact OpenSSH failed-password log records and their supporting lines."""
import collections
import json
import re
import sys

MONTHS = {name: i for i, name in enumerate(
    ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
     'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'), 1)}
# Capture the recorded syslog date/hour and the SSH daemon's message separately.
LOG = re.compile(
    r'^([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{2}):\d{2}:\d{2}\s+'
    r'\S+\s+sshd(?:\[\d+\])?:\s(.*)$'
)
# Match the IP/source exactly as it occurs between the message's from/port tokens.
SOURCE = re.compile(r' from (\S+) port (\d+)(?:\s|$)')
PREFIX = 'Failed password for '


def investigate(path):
    hourly = collections.defaultdict(int)
    by_ip = collections.Counter()
    evidence = collections.defaultdict(list)
    total = 0
    with open(path, 'r', encoding='utf-8', errors='replace', newline='') as log:
        for line_id, line in enumerate(log, 1):
            match = LOG.match(line.rstrip('\r\n'))
            if match is None:
                continue
            month, day, hour, message = match.groups()
            if month not in MONTHS:
                continue
            hour_key = f'{MONTHS[month]:02d}-{int(day):02d} {hour}:00'
            hourly[hour_key] += 0  # Ensure observed hours without failures exist.
            if not message.startswith(PREFIX):
                continue
            source = SOURCE.search(message)
            if source is None:
                raise ValueError(f'Failed-password record missing from/port at line {line_id}')
            ip = source.group(1)
            hourly[hour_key] += 1
            by_ip[ip] += 1
            evidence[ip].append(line_id)
            total += 1

    assert sum(hourly.values()) == total
    assert sum(by_ip.values()) == total
    greatest = max(by_ip.values(), default=0)
    leaders = [
        {'ip': ip, 'count': by_ip[ip], 'line_ids': evidence[ip]}
        for ip in sorted(by_ip) if by_ip[ip] == greatest and greatest > 0
    ]
    assert all(len(x['line_ids']) == x['count'] == by_ip[x['ip']]
               and len(x['line_ids']) == len(set(x['line_ids'])) for x in leaders)
    return {
        'total_failed_passwords': total,
        'failed_by_hour': dict(sorted(hourly.items())),
        'failed_by_ip': dict(sorted(by_ip.items())),
        'leaders': leaders,
    }


def main():
    if len(sys.argv) != 2:
        print(f'Usage: {sys.argv[0]} <path-to-extracted-log>', file=sys.stderr)
        return 2
    json.dump(investigate(sys.argv[1]), sys.stdout, separators=(',', ':'))
    sys.stdout.write('\n')
    return 0


if __name__ == '__main__':
    sys.exit(main())
