"""The HTML verification report: this run's checks by stage, and trends across past runs.

`scripts/verify.py` calls `render` with this run's record and the records of earlier runs in
verification-results/. The page is self-contained and static: SVG drawn here, no script, and a
Content-Security-Policy that forbids every fetch. Status always shows as a word beside its color.
"""

import re
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

# Status colors are reserved for status (docs: dataviz palette); text never wears them.
STYLE = """
:root { color-scheme: light; --page:#f1f3f5; --surface:#fcfcfb; --ink:#1d2733; --ink-2:#4f5b67;
  --hair:#dde1e5; --baseline:#c3c8cd; --bar:#2a78d6; --pass:#0ca30c; --fail:#d03b3b;
  --skip:#a9b0b7; --ui:"Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,sans-serif;
  --display:"Segoe UI Variable Display","Segoe UI",system-ui,sans-serif;
  --code:ui-monospace,"Cascadia Mono","SF Mono",Menlo,Consolas,monospace; }
@media (prefers-color-scheme: dark) { :root { color-scheme: dark; --page:#101214; --surface:#1a1a19;
  --ink:#f0efec; --ink-2:#c3c2b7; --hair:#2c2c2a; --baseline:#383835; --bar:#3987e5;
  --pass:#0ca30c; --fail:#d03b3b; --skip:#5d5c58; } }
* { box-sizing: border-box; }
body { margin:0; background:var(--page); color:var(--ink); font:15px/1.5 var(--ui); }
main { max-width:1180px; margin:0 auto; padding:40px clamp(16px,4vw,48px) 64px; }
h1 { font:650 clamp(32px,4.5vw,48px)/1.1 var(--display); letter-spacing:-0.02em; margin:0 0 12px; }
h2 { font:600 22px/1.25 var(--display); margin:44px 0 6px; }
.lede { color:var(--ink-2); margin:0 0 16px; max-width:72ch; }
.verdict { font-size:18px; margin:0; max-width:72ch; }
code { font-family:var(--code); font-size:0.92em; }
.card { background:var(--surface); border:1px solid var(--hair); border-radius:6px; padding:16px; }
svg { display:block; width:100%; height:auto; }
svg text { font:12px var(--ui); fill:var(--ink-2); }
svg .value { fill:var(--ink); font-variant-numeric:tabular-nums; }
svg .bar { fill:var(--bar); } svg .pass { fill:var(--pass); } svg .fail { fill:var(--fail); }
svg .skip { fill:var(--skip); } svg .axis { stroke:var(--baseline); }
svg .grid { stroke:var(--hair); }
svg g[tabindex]:focus { outline:2px solid var(--bar); }
.status { display:inline-flex; align-items:center; gap:6px; font-weight:600; white-space:nowrap; }
.status::before { content:""; width:10px; height:10px; border-radius:50%; background:var(--skip); }
.status.PASS::before { background:var(--pass); } .status.FAIL::before { background:var(--fail); }
.legend { display:flex; gap:16px; font-size:13px; color:var(--ink-2); margin:8px 0 0; }
.legend span { display:inline-flex; gap:6px; align-items:center; }
.legend i { width:12px; height:12px; border-radius:2px; display:inline-block; }
table { border-collapse:collapse; width:100%; font-size:14px; }
th, td { text-align:left; padding:7px 10px; border-top:1px solid var(--hair); vertical-align:top; }
thead th { border-top:0; color:var(--ink-2); font-size:13px; }
.num { text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }
.detail { color:var(--ink-2); overflow-wrap:anywhere; }
details { margin:0 0 10px; } summary { cursor:pointer; padding:10px 0; font-weight:600; }
summary .count { color:var(--ink-2); font-weight:400; margin-left:8px; }
.failures { border-left:4px solid var(--fail); }
.wrap { overflow-x:auto; }
"""

POLICY = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"


def _seconds(value: float) -> str:
    if value < 60:
        return f"{value:.1f} s"
    minutes, rest = divmod(round(value), 60)
    return f"{minutes} min {rest} s"


def _duration(value: float | None) -> str:
    return "not recorded" if value is None else _seconds(value)


def _bar(x0: float, x1: float, y: float, height: float, css: str) -> str:
    """A horizontal bar, square at the baseline, 4px rounded at its data end."""
    r = min(4.0, max(x1 - x0, 0) / 2)
    if x1 - x0 < 0.5:
        return ""
    top, bottom = y, y + height
    return (
        f'<path class="{css}" d="M{x0:.1f},{top:.1f}H{x1 - r:.1f}Q{x1:.1f},{top:.1f} '
        f"{x1:.1f},{top + r:.1f}V{bottom - r:.1f}Q{x1:.1f},{bottom:.1f} {x1 - r:.1f},"
        f'{bottom:.1f}H{x0:.1f}Z"/>'
    )


def _column(x: float, width: float, y0: float, y1: float, css: str, round_top: bool) -> str:
    """A vertical segment from y0 (lower) up to y1; only the top segment gets rounded."""
    if y0 - y1 < 0.5:
        return ""
    r = min(4.0, width / 2, y0 - y1) if round_top else 0
    return (
        f'<path class="{css}" d="M{x:.1f},{y0:.1f}V{y1 + r:.1f}Q{x:.1f},{y1:.1f} {x + r:.1f},'
        f"{y1:.1f}H{x + width - r:.1f}Q{x + width:.1f},{y1:.1f} {x + width:.1f},{y1 + r:.1f}"
        f'V{y0:.1f}Z"/>'
    )


def _stage_chart(stages: list[dict[str, Any]]) -> str:
    width, label, text, row = 760, 130, 70, 28
    height = len(stages) * row + 4
    longest = max((s["duration_s"] for s in stages), default=1) or 1
    parts = []
    for i, stage in enumerate(stages):
        y = 2 + i * row
        length = stage["duration_s"] / longest * (width - label - text)
        tip = f"{stage['name']}: {_seconds(stage['duration_s'])}, {stage['status']}"
        parts.append(
            f'<g tabindex="0"><title>{escape(tip)}</title>'
            f'<rect x="0" y="{y}" width="{width}" height="{row}" fill="transparent"/>'
            f'<text x="0" y="{y + 18}">{escape(stage["name"])}</text>'
            f"{_bar(label, label + length, y + 8, 12, 'bar')}"
            f'<text class="value" x="{label + length + 6:.1f}" y="{y + 18}">'
            f"{_seconds(stage['duration_s'])}</text></g>"
        )
    parts.append(f'<line class="axis" x1="{label}" x2="{label}" y1="0" y2="{height}"/>')
    return (
        f'<svg viewBox="0 0 {width} {height}" role="group" aria-label="Seconds per stage">'
        f"{''.join(parts)}</svg>"
    )


def _trend_chart(runs: list[dict[str, Any]]) -> str:
    """Checks per run, stacked passed, failed, skipped, oldest on the left."""
    width, height, left, bottom, top = 760, 170, 40, 30, 10
    plot = height - bottom - top
    most = max(
        (r["counts"]["PASS"] + r["counts"]["FAIL"] + r["counts"]["SKIP"] for r in runs), default=1
    )
    step = (width - left) / max(len(runs), 1)
    bar = min(24.0, step * 0.6)
    parts = []
    for tick in (0, most // 2, most):
        y = top + plot - tick / most * plot
        parts.append(f'<line class="grid" x1="{left}" x2="{width}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text x="{left - 6}" y="{y + 4:.1f}" text-anchor="end">{tick}</text>')
    for i, run in enumerate(runs):
        x = left + i * step + (step - bar) / 2
        counts = run["counts"]
        base = top + plot
        stacked = [(s, counts[s]) for s in ("PASS", "FAIL", "SKIP") if counts[s]]
        segments = []
        for j, (status, count) in enumerate(stacked):
            # A 2px surface gap between stacked segments.
            seg = count / most * plot
            upper = base - seg
            gap = 2 if j else 0
            segments.append(
                _column(x, bar, base - gap, upper, status.lower(), j == len(stacked) - 1)
            )
            base = upper
        tip = (
            f"{run['label']}: {counts['PASS']} passed, {counts['FAIL']} failed, "
            f"{counts['SKIP']} skipped"
            + (f", {_seconds(run['duration_s'])}" if run.get("duration_s") is not None else "")
        )
        parts.append(
            f'<g tabindex="0"><title>{escape(tip)}</title>'
            f'<rect x="{left + i * step:.1f}" y="{top}" width="{step:.1f}" height="{plot}" '
            'fill="transparent"/>'
            f"{''.join(segments)}</g>"
        )
        if len(runs) <= 12 or i in (0, len(runs) - 1):
            parts.append(
                f'<text x="{x + bar / 2:.1f}" y="{height - 12}" text-anchor="middle">'
                f"{escape(run['short'])}</text>"
            )
    parts.append(
        f'<line class="axis" x1="{left}" x2="{width}" y1="{top + plot}" y2="{top + plot}"/>'
    )
    return (
        f'<svg viewBox="0 0 {width} {height}" role="group" '
        f'aria-label="Checks per verification run">{"".join(parts)}</svg>'
    )


_MD_COUNTS = re.compile(r"(\d+) passed, (\d+) failed, (\d+) skipped")


def past_runs(directory: Path, records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every run in `directory`: JSON records, plus the counts of older Markdown-only runs."""
    runs = []
    seen = set()
    for record in records:
        seen.add(record["id"])
        runs.append(
            {
                "id": record["id"],
                "counts": {
                    s: sum(r["status"] == s for r in record["results"])
                    for s in ("PASS", "FAIL", "SKIP")
                },
                "duration_s": record["duration_s"],
            }
        )
    for path in directory.glob("*.md"):
        if path.stem in seen:
            continue
        match = _MD_COUNTS.search(path.read_text(encoding="utf-8"))
        if match:
            passed, failed, skipped = (int(g) for g in match.groups())
            runs.append(
                {
                    "id": path.stem,
                    "counts": {"PASS": passed, "FAIL": failed, "SKIP": skipped},
                    "duration_s": None,
                }
            )
    runs.sort(key=lambda r: r["id"])
    for run in runs:
        when = datetime.strptime(run["id"], "%Y%m%dT%H%M%SZ")
        run["label"] = f"{when:%d %b %Y %H:%M} UTC"
        run["short"] = f"{when:%d %b %H:%M}"
    return runs


def render(record: dict[str, Any], runs: list[dict[str, Any]]) -> str:
    results = record["results"]
    counts = {s: sum(r["status"] == s for r in results) for s in ("PASS", "FAIL", "SKIP")}
    started = datetime.fromisoformat(record["started"])
    failures = [r for r in results if r["status"] == "FAIL"]
    verdict = (
        f"{len(failures)} of {len(results)} checks failed."
        if failures
        else f"All {counts['PASS']} checks that ran passed"
        + (f"; {counts['SKIP']} were skipped." if counts["SKIP"] else ".")
    )
    failure_rows = "".join(
        f"<tr><td>{escape(r['stage'])}</td><td>{escape(r['name'])}</td>"
        f'<td class="detail">{escape(r["detail"])}</td></tr>'
        for r in failures
    )
    failure_block = (
        f'<h2>What failed</h2><div class="card failures wrap"><table><thead><tr><th>Stage</th>'
        f"<th>Check</th><th>Detail</th></tr></thead><tbody>{failure_rows}</tbody></table></div>"
        if failures
        else ""
    )
    stage_rows = "".join(
        f'<tr><td>{escape(s["name"])}</td><td><span class="status {s["status"]}">'
        f'{s["status"].lower()}</span></td><td class="num">{s["checks"]}</td>'
        f'<td class="num">{_seconds(s["duration_s"])}</td></tr>'
        for s in record["stages"]
    )
    sections = []
    for stage in record["stages"]:
        rows = "".join(
            f'<tr><td><span class="status {r["status"]}">{r["status"].lower()}</span></td>'
            f'<td>{escape(r["name"])}</td><td class="detail">{escape(r["detail"])}</td></tr>'
            for r in results
            if r["stage"] == stage["name"]
        )
        sections.append(
            f"<details{' open' if stage['status'] == 'FAIL' else ''}><summary>"
            f'{escape(stage["name"])}<span class="count">{stage["checks"]} checks, '
            f'{stage["status"].lower()}</span></summary><div class="card wrap"><table><thead><tr>'
            f"<th>Status</th><th>Check</th><th>Detail</th></tr></thead><tbody>{rows}"
            "</tbody></table></div></details>"
        )
    run_rows = "".join(
        f'<tr><td>{escape(r["label"])}</td><td class="num">{r["counts"]["PASS"]}</td>'
        f'<td class="num">{r["counts"]["FAIL"]}</td><td class="num">{r["counts"]["SKIP"]}</td>'
        f'<td class="num">{_duration(r["duration_s"])}</td></tr>'
        for r in reversed(runs)
    )
    legend = (
        '<p class="legend"><span><i style="background:var(--pass)"></i>Passed</span>'
        '<span><i style="background:var(--fail)"></i>Failed</span>'
        '<span><i style="background:var(--skip)"></i>Skipped</span></p>'
    )
    postgres = "against PostgreSQL" if record["postgres"] else "without PostgreSQL"
    changes = " with local changes" if record["dirty"] else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{POLICY}">
<title>DataFoundry verification {started:%Y-%m-%d %H:%M} UTC</title>
<style>{STYLE}</style></head>
<body><main>
<h1>Verification of {escape(record["commit"][:10])}{changes}</h1>
<p class="verdict">{verdict} The run started {started:%d %b %Y at %H:%M} UTC, ran {postgres}
and took {_seconds(record["duration_s"])}.</p>
{failure_block}
<h2>Stages</h2>
<p class="lede">Each stage's time, in the order they ran.</p>
<div class="card">{_stage_chart(record["stages"])}</div>
<div class="card wrap" style="margin-top:12px"><table><thead><tr><th>Stage</th><th>Status</th>
<th class="num">Checks</th><th class="num">Time</th></tr></thead><tbody>{stage_rows}</tbody>
</table></div>
<h2>Across runs</h2>
<p class="lede">Checks in every verification run kept in <code>verification-results/</code>, oldest
first. Hover or focus a column for its numbers; the table lists them all.</p>
<div class="card">{_trend_chart(runs)}{legend}</div>
<div class="card wrap" style="margin-top:12px"><table><thead><tr><th>Run</th>
<th class="num">Passed</th><th class="num">Failed</th><th class="num">Skipped</th>
<th class="num">Time</th></tr></thead><tbody>{run_rows}</tbody></table></div>
<h2>Every check</h2>
{"".join(sections)}
</main></body></html>
"""
