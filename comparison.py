"""Prepare the public results and the operator's optional reference charts."""

import calendar
from collections import defaultdict
from datetime import datetime, timedelta
from functools import lru_cache
from html import escape
from statistics import fmean

import dependencies  # Load the verified offline wheels before importing Plotly.
import plotly.graph_objects as go
from plotly.offline import get_plotlyjs


METRICS = {
    "score": ("Rubric score", "%"),
    "work": ("Time spent solving", "s"),
    "failures": ("Reported failed logins", ""),
    "hours": ("Reported hours", ""),
    "sources": ("Reported source IPs", ""),
    "top1": ("Share from top source", "%"),
    "top5": ("Share from top five sources", "%"),
    "evidence": ("Distinct leading-IP evidence pairs", ""),
}
CATEGORIES = {
    "total": "Total failures", "hours": "Hourly counts",
    "ips": "Source IP counts", "evidence": "Leading-IP evidence",
}
AVERAGE = "@ai-average"
REFERENCE = "@private-reference"
HOUR = timedelta(hours=1)


def count(value):
    return type(value) is int and 0 <= value <= 2**53 - 1


def measurement(value):
    """A cell contains its observed value and its number of contributors."""
    if type(value) in (int, float) and 0 <= value <= 2**53 - 1:
        return [value, 1]
    return [None, 0]


def mean_cell(cells):
    values = [value for value, contributors in cells if contributors]
    return [fmean(values), len(values)] if values else [None, 0]


def counts(output, key, minimum=0):
    field = output.get(key) if isinstance(output, dict) else None
    if not isinstance(field, dict):
        return None
    return {k: [v, 1] for k, v in field.items()
            if isinstance(k, str) and k.strip() and count(v) and v >= minimum}


def output_profile(output):
    output = output if isinstance(output, dict) else {}
    total = output.get("total_failed_passwords")
    hours = counts(output, "failed_by_hour")
    ips = counts(output, "failed_by_ip", minimum=1)
    leaders = output.get("leaders")
    metrics = {
        "failures": measurement(total if count(total) else None),
        "hours": measurement(len(hours) if hours is not None else None),
        "sources": measurement(len(ips) if ips is not None else None),
    }
    shares = (None, None)
    if count(total) and total and ips:
        ranked = sorted((number for number, _ in ips.values()), reverse=True)
        shares = (100 * sum(ranked[:1]) / total, 100 * sum(ranked[:5]) / total)
    metrics["top1"], metrics["top5"] = map(measurement, shares)
    evidence = None
    if isinstance(leaders, list):
        evidence = set()
        for leader in leaders:
            if not isinstance(leader, dict):
                continue
            ip, lines = leader.get("ip"), leader.get("line_ids")
            if isinstance(ip, str) and isinstance(lines, list):
                evidence.update((ip, line) for line in lines if count(line) and line > 0)
    metrics["evidence"] = measurement(len(evidence) if evidence is not None else None)
    return metrics, hours or {}, ips or {}


def entity(participant):
    stats, hours, ips = output_profile(participant.get("output"))
    grade = participant.get("grade") or {}
    stats["score"] = measurement(grade.get("score"))
    stats["work"] = measurement(participant.get("work_seconds"))
    marks = grade.get("parts") or {}
    parts = {key: measurement((marks.get(key) or {}).get("points")) for key in CATEGORIES}
    return {
        "id": participant["id"], "label": participant["label"], "kind": participant["kind"],
        "stats": stats, "parts": parts, "hours": hours, "ips": ips, "runs": 1,
    }


def averaged_entities(agents):
    def average_map(key):
        cells = defaultdict(list)
        for agent in agents:
            for name, cell in agent[key].items():
                cells[name].append(cell)
        return {name: mean_cell(values) for name, values in cells.items()}

    return {
        "id": AVERAGE, "label": "AI average", "kind": "average", "runs": len(agents),
        **{key: average_map(key) for key in ("stats", "parts", "hours", "ips")},
    }


def hour_axis(keys):
    """Rotate a yearless calendar across its longest empty span (e.g. Dec -> Jan)."""
    by_slot = {}
    year_hours = (365 + calendar.isleap(2000)) * 24
    start = datetime(2000, 1, 1)
    for key in keys:
        try:
            stamp = datetime.strptime("2000-" + key, "%Y-%m-%d %H:%M")
        except (TypeError, ValueError):
            continue
        if stamp.strftime("%m-%d %H:%M") == key and stamp.minute == 0:
            by_slot[(stamp - start) // HOUR] = key
    if not by_slot:
        return []
    slots = sorted(by_slot)
    gaps = [(slot - slots[i - 1]) % year_hours for i, slot in enumerate(slots)]
    pivot = gaps.index(max(gaps))
    ordered = slots[pivot:] + slots[:pivot]
    return [[by_slot[slot], (slot - ordered[0]) % year_hours] for slot in ordered]


def display_number(value):
    if isinstance(value, int):
        return f"{value:,}"
    if 0 < value < 0.01:
        return f"{value:.2g}"
    if value != 100 and round(value, 2) == 100:
        for precision in range(3, 16):
            rendered = f"{value:.{precision}f}"
            if float(rendered) != 100:
                return rendered.rstrip("0")
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def peak_finding(title, cells, noun):
    """Rank only supplied, usable counts. Retain every key that shares first place."""
    if not cells:
        return None, {"title": title, "value": "Unavailable",
                      "detail": f"No usable {noun} counts were reported.", "ties": []}
    peak = max(cell[0] for cell in cells.values())
    winners = sorted(key for key, cell in cells.items() if cell[0] == peak)
    if len(winners) == 1:
        detail = winners[0]
    elif peak == 0:
        detail = f"All {len(winners):,} reported hours had zero failures."
    else:
        preview = ", ".join(winners[:3])
        more = f" and {len(winners) - 3:,} more" if len(winners) > 3 else ""
        detail = f"{len(winners):,} {noun}s tied for first place ({preview}{more})."
    return peak, {"title": title, "value": f"{peak:,} {'failure' if peak == 1 else 'failures'}",
                  "detail": detail, "ties": winners if len(winners) > 1 else []}


def add_dataset_findings(people, recorded_hours):
    """Compare individual observations and average each AI's own peak and share."""
    ai_peaks = [[], [], []]
    for person in people:
        if person["kind"] == "average":
            continue
        hours = {k: cell for k, cell in person["hours"].items() if k in recorded_hours}
        peak_hour, hourly = peak_finding("Peak reported hour", hours, "hour")
        peak_source, source = peak_finding("Leading reported source", person["ips"], "source")
        total = person["stats"]["failures"][0]
        share = person["stats"]["top1"][0]
        if total == 0 and person["stats"]["sources"][0] == 0:
            source.update(value="No leading source", detail="This result reports zero failures and no usable source counts.")
        if share is None:
            share_value = "Unavailable"
            share_detail = "Requires a positive reported total and a source with at least one failure."
        else:
            share_value = display_number(share) + "%"
            share_detail = f"{peak_source:,} failures from one leading source divided by {total:,} reported failures."
            if source["ties"]:
                share_detail += " Each tied source has this share."
            source_total = sum(cell[0] for cell in person["ips"].values())
            if source_total != total:
                share_detail += f" The listed sources add up to {source_total:,} failures."
        person["findings"] = [hourly, source, {"title": "Leading source’s share", "value": share_value,
                                              "detail": share_detail, "ties": []}]
        if person["kind"] == "ai":
            for observed, value in zip(ai_peaks, (peak_hour, peak_source, share)):
                if value is not None:
                    observed.append(value)

    for person in people:
        if person["kind"] != "average":
            continue
        definitions = (
            ("Mean peak hourly count", " failures", "Each run contributes its highest reported hourly count. Peak hours may differ."),
            ("Mean leading-source count", " failures", "Each run contributes its highest reported source count. Leading sources may differ."),
            ("Mean leading-source share", "%", "Each run divides its leading source count by its own reported total before averaging."),
        )
        person["findings"] = []
        for values, (title, suffix, method) in zip(ai_peaks, definitions):
            value = "Unavailable"
            if values:
                mean = fmean(values)
                unit = " failure" if suffix == " failures" and mean == 1 else suffix
                value = display_number(mean) + unit
            detail = f"{len(values)} of {person['runs']} AI runs contributed. {method}"
            person["findings"].append({"title": title, "value": value, "detail": detail, "ties": []})


def chart_shell(chart):
    figure = go.Figure()
    figure.update_layout(
        template="none", paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="#ffffff",
        font=dict(family="Segoe UI, Arial, sans-serif", size=12, color="#273b43"),
        margin=dict(l=58, r=24, t=18, b=60), height=305,
        legend=dict(orientation="h", x=0, y=-0.28), hoverlabel=dict(namelength=-1),
        xaxis=dict(automargin=True, gridcolor="#e4e9e7"),
        yaxis=dict(automargin=True, gridcolor="#e4e9e7", rangemode="tozero"),
    )
    if chart == "hours":
        figure.update_layout(xaxis_title="Recorded month, day and hour",
                             yaxis_title="Failed logins", hovermode="closest")
    elif chart == "ips":
        figure.update_layout(barmode="group", xaxis_title="Source IP",
                             yaxis_title="Failed logins", xaxis_type="category")
    elif chart == "parts":
        figure.update_layout(barmode="group", yaxis_title="Points out of 25",
                             yaxis_range=[0, 26], xaxis_type="category")
    elif chart == "shares":
        figure.update_layout(barmode="group", yaxis_title="Share of reported failures (%)",
                             xaxis_type="category")
    return figure.to_plotly_json()["layout"]


@lru_cache(maxsize=1)
def chart_shells():
    return {key: chart_shell(key) for key in ("hours", "ips", "parts", "shares", "relationship")}


def overview_plot(people):
    """Python/Plotly draws the complete roster. All data ships with the local app."""
    figure = go.Figure()
    labeled = [p for p in people if p["kind"] in ("ai", "simulated", "human", "average")]
    # Numeric positions keep duplicate display names distinct on the x axis.
    colors = {"ai": "#1b776b", "human": "#275787", "simulated": "#275787", "average": "#976223"}
    figure.add_trace(go.Bar(
        x=list(range(len(labeled))), y=[p["stats"]["score"][0] for p in labeled],
        marker_color=[colors[p["kind"]] for p in labeled],
        customdata=[[p["stats"]["score"][1], p["runs"]] for p in labeled],
        hovertemplate="%{y:.2f}% · %{customdata[0]} of %{customdata[1]} contributing<extra></extra>",
    ))
    figure.update_layout(chart_shell("base"))
    figure.update_layout(
        showlegend=False, yaxis_title="Rubric score (%)", yaxis_range=[0, 105],
        xaxis=dict(tickmode="array", tickvals=list(range(len(labeled))),
                   ticktext=[escape(p["label"]) for p in labeled]),
    )
    return figure.to_plotly_json()


def prepare_dashboard(bundle):
    """Return an enriched bundle; a reference is included only when supplied."""
    people = [entity(p) for p in bundle.get("participants", [])]
    agents = [p for p in people if p["kind"] == "ai"]
    if agents:
        people.append(averaged_entities(agents))
    if isinstance(bundle.get("reference"), dict):
        people.append(entity({
            "id": REFERENCE, "label": "Answer key", "kind": "reference",
            "output": bundle["reference"],
        }))
    all_hours = hour_axis({key for person in people for key in person["hours"]})
    add_dataset_findings(people, {key for key, _ in all_hours})
    return {**bundle, "dashboard": {
        "entities": people, "hours": all_hours, "layouts": chart_shells(),
        "metrics": METRICS, "categories": CATEGORIES, "overview": overview_plot(people),
    }}


@lru_cache(maxsize=1)
def plotly_javascript():
    """Serve this UTF-8 string from the local /plotly.js route."""
    return get_plotlyjs()
