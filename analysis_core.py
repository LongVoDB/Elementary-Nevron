"""Private reference calculation and four-part rubric for the OpenSSH trial."""

import re
from array import array
from collections import Counter
from fractions import Fraction
from pathlib import Path


MONTHS = {
    name.encode("ascii"): number
    for number, name in enumerate(
        "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), start=1
    )
}
TIMESTAMP = re.compile(
    rb"^([A-Z][a-z]{2})[ \t]+([0-9]{1,2})[ \t]+([0-9]{2}):[0-9]{2}:[0-9]{2}[ \t]+"
)
SSH_PREFIX = re.compile(rb"[^ \t]+[ \t]+sshd(?:\[[0-9]+\])?: ")
FAILURE = b"Failed password for "
FIELDS = {"total_failed_passwords", "failed_by_hour", "failed_by_ip", "leaders"}
RUBRIC_VERSION = 2


class OpenSSHInvestigation:
    """Count observed hours and retain compact physical line IDs for each source."""

    def read_records(self, records):
        """Read an iterable of binary lines without modifying or executing the log."""
        hourly = {}
        line_ids_by_ip = {}
        hour_keys = {}
        total = 0

        for line_number, line in enumerate(records, start=1):
            if not line.strip():
                continue
            stamp = TIMESTAMP.match(line)
            if not stamp or stamp[1] not in MONTHS:
                raise ValueError(f"Unrecognized syslog timestamp on line {line_number}.")
            timestamp = stamp.groups()
            if timestamp not in hour_keys:
                month, day, hour = timestamp
                if not 1 <= int(day) <= 31 or not 0 <= int(hour) < 24:
                    raise ValueError(f"Invalid syslog date or hour on line {line_number}.")
                hour_keys[timestamp] = f"{MONTHS[month]:02}-{int(day):02} {int(hour):02}:00"
            key = hour_keys[timestamp]
            hourly.setdefault(key, 0)

            service = SSH_PREFIX.match(line, stamp.end())
            if not service or not line.startswith(FAILURE, service.end()):
                continue
            message = line[service.end():]
            before_port, port_field, _ = message.rpartition(b" port ")
            _, source_field, address = before_port.rpartition(b" from ")
            if not port_field or not source_field or not address or len(address.split()) != 1:
                raise ValueError(f"Failed-password message with an unreadable source on line {line_number}.")
            ip = address.decode("ascii")
            if ip not in line_ids_by_ip:
                line_ids_by_ip[ip] = array("Q")
            line_ids_by_ip[ip].append(line_number)
            hourly[key] += 1
            total += 1

        by_ip = {ip: len(ids) for ip, ids in line_ids_by_ip.items()}
        peak = max(by_ip.values(), default=0)
        leaders = [
            {"ip": ip, "count": by_ip[ip], "line_ids": line_ids_by_ip[ip].tolist()}
            for ip in sorted(by_ip) if by_ip[ip] == peak
        ]
        return {
            "total_failed_passwords": total,
            "failed_by_hour": hourly,
            "failed_by_ip": by_ip,
            "leaders": leaders,
        }


def analyze(path):
    """Return the private answer key. Hours retain their first-seen log order."""
    with Path(path).open("rb") as source:
        return OpenSSHInvestigation().read_records(source)


def _is_count(value, minimum=0):
    return type(value) is int and value >= minimum


def _part(matches, denominator, explanation, *, empty_agrees=False):
    if denominator:
        points = Fraction(25 * matches, denominator)
    else:
        points = Fraction(25 if empty_agrees else 0)
    return points, {
        "points": float(points),
        "matched": matches,
        "denominator": denominator,
        "explanation": explanation,
    }


def _counts_part(expected, submitted, label, minimum):
    if not isinstance(submitted, dict):
        return _part(0, len(expected), f"Missing or invalid {label} mapping earns 0 points.")
    keys = expected.keys() | submitted.keys()
    exact = sum(
        _is_count(submitted[key], minimum) and expected[key] == submitted[key]
        for key in expected.keys() & submitted.keys()
    )
    if not keys:
        return _part(0, 0, f"Both {label} mappings are explicitly empty. Full credit.", empty_agrees=True)
    explanation = f"{exact} of {len(keys)} distinct {label} keys have exactly matching counts."
    return _part(exact, len(keys), explanation)


def _evidence_part(expected, submitted, ips, warnings):
    key_pairs = {(row["ip"], n) for row in expected for n in row["line_ids"]}
    if not isinstance(submitted, list):
        return _part(0, len(key_pairs), "Missing or invalid leaders list earns 0 evidence points.")
    if not submitted and not key_pairs:
        return _part(0, 0, "Both leaders lists are explicitly empty. Full credit.", empty_agrees=True)

    declared_ips = Counter(
        row["ip"] for row in submitted
        if isinstance(row, dict) and isinstance(row.get("ip"), str)
    )
    submitted_pairs = set()
    eligible_pairs = set()
    malformed_rows = 0
    for row in submitted:
        if not isinstance(row, dict) or not isinstance(row.get("ip"), str) or not isinstance(row.get("line_ids"), list):
            malformed_rows += 1
            continue
        ip, ids = row["ip"], row["line_ids"]
        readable = {value for value in ids if _is_count(value, 1)}
        pairs = {(ip, value) for value in readable}
        submitted_pairs.update(pairs)
        valid = (
            row.keys() == {"ip", "count", "line_ids"} and bool(ip)
            and declared_ips[ip] == 1 and _is_count(row["count"], 1)
            and isinstance(ips, dict) and _is_count(ips.get(ip), 1)
            and row["count"] == ips[ip] == len(ids) == len(readable)
        )
        if valid:
            eligible_pairs.update(pairs)
        else:
            malformed_rows += 1

    if malformed_rows:
        warnings.append(f"{malformed_rows} invalid leader entries. Each leader needs a unique IP, distinct positive line IDs, and consistent counts.")
    union_size = len(key_pairs | submitted_pairs)
    matches = len(key_pairs & eligible_pairs)
    return _part(matches, union_size, f"{matches} matching eligible IP/line pairs out of {union_size} distinct pairs on either side.")


def grade(reference, output):
    """Grade each component independently and round only in the display layer."""
    warnings = []
    if not isinstance(output, dict):
        warnings.append("The submission produced no usable JSON object.")
        output = {}
    extras = output.keys() - FIELDS
    if extras:
        warnings.append("Unexpected top-level fields were ignored when grading the four required outputs.")
    total = output.get("total_failed_passwords")
    hourly = output.get("failed_by_hour")
    ips = output.get("failed_by_ip")
    exact_total = int(_is_count(total) and total == reference["total_failed_passwords"])
    parts = {
        "total": _part(exact_total, 1, "The overall count matches exactly." if exact_total else "The overall count is missing, invalid, or different. Exact match required."),
        "hours": _counts_part(reference["failed_by_hour"], hourly, "hour", 0),
        "ips": _counts_part(reference["failed_by_ip"], ips, "IP", 1),
        "evidence": _evidence_part(reference["leaders"], output.get("leaders"), ips, warnings),
    }
    for label, mapping, minimum in (("hourly", hourly, 0), ("per-IP", ips, 1)):
        if not isinstance(mapping, dict):
            continue
        if any(not _is_count(value, minimum) for value in mapping.values()):
            warnings.append(f"The {label} mapping contains an invalid count.")
        elif _is_count(total) and sum(mapping.values()) != total:
            warnings.append(f"The {label} counts do not add up to the submitted total.")
    return {
        "score": float(sum(points for points, detail in parts.values())),
        "parts": {label: detail for label, (points, detail) in parts.items()},
        "warnings": warnings,
    }
