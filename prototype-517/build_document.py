"""PROTOTYPE, throwaway (ticket 517). Three variants of the document a data engineer sends a
colleague about an inherited database, in one offline page, switchable with ?variant=A|B|C.

    uv run --no-sync python prototype-517/build_document.py

A "Letter": read from top to bottom, questions first. B "Lookup": find one table. C
"Neighbourhoods": a picture around the most used tables. All three use only what `analyze` gives
today (sample.json), and show names and counts, never a value from the source.
"""

import json
from collections import Counter, defaultdict
from html import escape as e
from pathlib import Path

from report_kit import stylesheet

HERE = Path(__file__).parent
report = json.loads((HERE / "sample.json").read_text(encoding="utf-8"))
structure = json.loads((HERE / "structure.json").read_text(encoding="utf-8"))
short = lambda name: name.split(".")[-1]
rows = {short(k): v for k, v in report["run"]["metadata"]["row_counts"].items()}
assets = {short(a["qualified_name"]): a for a in structure["assets"]}
tables = sorted(n for n, a in assets.items() if a["kind"] == "table")
views = sorted(n for n, a in assets.items() if a["kind"] != "table")
claims = report["claims"]
keys = {short(c["asset"]): c for c in claims if c["kind"] == "key"}
roles = {short(c["asset"]): c["role"] for c in claims if c["kind"] == "role"}
joins = [c for c in claims if c["kind"] == "relationship"]
findings = [c for c in claims if c["kind"] == "finding"]
undecided = report["undecided"]
out, into = defaultdict(list), defaultdict(list)
for c in joins:
    out[short(c["dependent_asset"])].append(c)
    into[short(c["referenced_asset"])].append(c)

ROLE = {
    "lookup": "A list of codes that other tables refer to.",
    "junction": "Pairs up rows of the tables it refers to.",
    "fact": "Each row is an event or a transaction, or a line of one.",
    "history": "Each row is a version of something over time.",
    "entity": "Each row is a thing with its own identity.",
}


def sure(claim):
    """(word, glyph, css class). Words carry the meaning; the glyph and line style repeat it."""
    if claim.get("matches_declared"):
        return "Declared by the database", "■", "s3"
    if claim["confidence"] >= 0.8:
        return "Strong", "●", "s2"
    return "Probable", "◐", "s1"


def badge(claim):
    word, glyph, css = sure(claim)
    return f'<span class="sure {css}"><span aria-hidden="true">{glyph}</span> {word}</span>'


def n(x):
    return f"{x:,}"


def cols(c, side):
    return ", ".join(c[f"{side}_columns"])


def why(c):
    o = c["evidence"]["observations"]
    d, m = o.get("dependent_distinct"), o.get("missing_distinct")
    if d is None:
        return ""
    if not m:
        return f"All {n(int(d))} distinct values exist in the other table."
    return f"{n(int(m))} of {n(int(d))} distinct values are missing from the other table."


def purpose(t):
    targets = list(dict.fromkeys(short(c["referenced_asset"]) for c in out[t]))
    text = ROLE.get(roles.get(t), "No likely purpose was found.")
    if targets:
        text += (
            " Refers to "
            + ", ".join(targets[:4])
            + (" and others" if len(targets) > 4 else "")
            + "."
        )
    return text


# Open questions, those that most other tables depend on first.
questions = []
for c in undecided:
    if c["kind"] == "relationship":
        a, b = short(c["dependent_asset"]), short(c["referenced_asset"])
        text = f"Does <code>{e(a)}.{e(cols(c, 'dependent'))}</code> point to <code>{e(b)}</code>?"
        questions.append((len(into[a]) + len(into[b]), a, text, c["reason"]))
    else:
        a = short(c["asset"])
        text = f"Is <code>{e(', '.join(c['columns']))}</code> what identifies a row of <code>{e(a)}</code>?"
        questions.append((len(into[a]) + 2, a, text, c["reason"]))
for c in findings:
    a = short(c["asset"])
    if c["finding"] == "orphaned_values":
        b = short(c["referenced_asset"])
        text = f"Why does <code>{e(a)}.{e(', '.join(c['columns']))}</code> hold values that <code>{e(b)}</code> does not have?"
    elif c["finding"] == "asset_without_key":
        text = f"What identifies a row of <code>{e(a)}</code>? Is the table still used?"
    else:
        text = f"Is this expected in <code>{e(a)}</code>?"
    questions.append((len(into[a]) + len(out[a]), a, text, c["message"]))
questions.sort(key=lambda q: (-q[0], q[1]))
asked = defaultdict(list)
for number, (_, a, text, reason) in enumerate(questions, 1):
    asked[a].append((number, text, reason))

linked = {short(c[k]) for c in joins for k in ("dependent_asset", "referenced_asset")}
alone = [t for t in tables if t not in linked]
strong = sum(sure(c)[0] != "Probable" for c in joins)
role_count = Counter(roles.values())
hubs = [
    t
    for t, _ in Counter({t: len(into[t]) for t in tables if roles.get(t) != "lookup"}).most_common(
        8
    )
]


def join_rows(t):
    lines = ""
    for c in sorted(out[t], key=lambda c: -c["confidence"]):
        other = short(c["referenced_asset"])
        lines += f"<tr><td><code>{e(cols(c, 'dependent'))}</code></td><td>points to <a href='#t-{e(other)}'>{e(other)}</a></td><td>{badge(c)}</td><td>{why(c)}</td></tr>"
    for c in sorted(into[t], key=lambda c: short(c["dependent_asset"])):
        other = short(c["dependent_asset"])
        lines += f"<tr><td><code>{e(cols(c, 'referenced'))}</code></td><td>is pointed to by <a href='#t-{e(other)}'>{e(other)}</a> <code>{e(cols(c, 'dependent'))}</code></td><td>{badge(c)}</td><td>{why(c)}</td></tr>"
    return lines


def key_line(t):
    if t not in keys:
        return "No Key was found."
    c = keys[t]
    return f"Key: <code>{e(', '.join(c['columns']))}</code> {badge(c)}"


def variant_a():
    main = "".join(
        f"<tr><th scope='row'><a href='#a-{e(t)}'>{e(t)}</a></th><td>{e(roles.get(t, '-'))}</td><td class='num'>{n(rows.get(t, 0))}</td><td class='num'>{len(into[t])}</td></tr>"
        for t in hubs
    )
    qs = "".join(
        f"<li id='q{i}'><p>{text}</p><p class='reason'>{e(reason)}</p><p class='answer'>Answer:</p></li>"
        for i, (_, _, text, reason) in enumerate(questions, 1)
    )
    entries = ""
    for t in tables:
        listed = "".join(
            f"<li><code>{e(cols(c, 'dependent'))}</code> → {e(short(c['referenced_asset']))} {badge(c)}</li>"
            for c in sorted(out[t], key=lambda c: -c["confidence"])
        )
        q = " ".join(f"<a href='#q{i}'>Question {i}</a>" for i, _, _ in asked[t])
        entries += f"<article id='a-{e(t)}'><h3>{e(t)}</h3><p>{e(purpose(t))}</p><p class='facts'>{n(rows.get(t, 0))} rows, {len(assets[t]['columns'])} columns. {key_line(t)}</p>{f'<ul class=plain>{listed}</ul>' if listed else ''}{f'<p class=facts>{q}</p>' if q else ''}</article>"
    return f"""
<div class="letter">
<h1>{e(report["source_name"])}: what its tables are, and how they join</h1>
<p class="summary">This database has <strong>{len(tables)} tables</strong> and declares no keys or links between them. DataFoundry read the data and worked out <strong>{len(joins)} joins</strong>. It is sure of {strong} of them. <strong>{len(questions)} questions</strong> need somebody who knows the system.</p>
<p>Joins may be missing from this document. On test databases DataFoundry finds about 8 of 10.</p>
<section><h2>The tables everything hangs on</h2><p class="lede">Start here. These are the tables that most others point to.</p>
<div class="table-wrap"><table><thead><tr><th>Table</th><th>Kind</th><th class="num">Rows</th><th class="num">Tables pointing here</th></tr></thead><tbody>{main}</tbody></table></div></section>
<section><h2>Questions for you</h2><p class="lede">Those that affect the most other tables come first. Reply with the number and your answer.</p><ol class="questions">{qs}</ol></section>
<section><h2>Every table, A to Z</h2>{entries}</section>
</div>"""


def variant_b():
    items = "".join(
        f"<li><a href='#t-{e(t)}' data-role='{e(roles.get(t, ''))}'><span>{e(t)}</span><small>{e(roles.get(t, '-'))}{f', {len(asked[t])} open' if asked[t] else ''}</small></a></li>"
        for t in tables
    )
    sheets = ""
    for t in tables:
        open_ = "".join(
            f"<li><p>{text}</p><p class='reason'>{e(reason)}</p></li>"
            for _, text, reason in asked[t]
        )
        columns = "".join(
            f"<li><code>{e(c['name'])}</code> <small>{e(c['data_type'])}</small></li>"
            for c in assets[t]["columns"]
        )
        found = join_rows(t)
        sheets += f"""<article class="sheet" id="t-{e(t)}"><h2>{e(t)}</h2><p class="summary">{e(purpose(t))}</p>
<p class="facts">{n(rows.get(t, 0))} rows. {key_line(t)}</p>
{f"<h3>Open questions</h3><ul class='questions'>{open_}</ul>" if open_ else ""}
<h3>Joins</h3>{f'<div class="table-wrap"><table><thead><tr><th>Column</th><th>Join</th><th>How sure</th><th>Why</th></tr></thead><tbody>{found}</tbody></table></div>' if found else "<p>No join was found.</p>"}
<h3>Columns</h3><ul class="columns">{columns}</ul></article>"""
    roles_ = "".join(
        f"<label><input type='radio' name='role' value='{r}'> {r} <small>{role_count[r]}</small></label>"
        for r in ROLE
    )
    return f"""
<div class="lookup"><nav aria-label="Tables"><h1>{e(report["source_name"])}</h1>
<p class="facts">{len(tables)} tables, {len(joins)} joins, {len(questions)} open questions</p>
<label for="find">Find a table or column</label><input id="find" type="search" autocomplete="off">
<fieldset><legend>Kind</legend><label><input type="radio" name="role" value="" checked> all <small>{len(tables)}</small></label>{roles_}</fieldset>
<p id="count" class="facts" role="status"></p><ul id="names">{items}</ul></nav><div class="sheets">{sheets}</div></div>"""


def picture(hub, members):
    left = list(
        dict.fromkeys(
            short(c["referenced_asset"]) for c in out[hub] if short(c["referenced_asset"]) != hub
        )
    )
    right = list(
        dict.fromkeys(
            short(c["dependent_asset"]) for c in into[hub] if short(c["dependent_asset"]) != hub
        )
    )
    styles = {short(c["referenced_asset"]): sure(c)[2] for c in out[hub]} | {
        short(c["dependent_asset"]): sure(c)[2] for c in into[hub]
    }
    height = max(len(left), len(right), 3) * 26 + 20
    mid = height / 2
    svg = ""
    for side, names in (("l", left), ("r", right)):
        step = height / (len(names) + 1)
        for i, name in enumerate(names, 1):
            y = step * i
            if side == "l":
                svg += f"<path class='{styles[name]}' d='M232 {y:.0f} C290 {y:.0f} 290 {mid:.0f} 340 {mid:.0f}'/><text x='224' y='{y + 4:.0f}' text-anchor='end'>{e(name)}</text>"
            else:
                svg += f"<path class='{styles[name]}' d='M540 {mid:.0f} C590 {mid:.0f} 590 {y:.0f} 648 {y:.0f}'/><text x='656' y='{y + 4:.0f}'>{e(name)}</text>"
    svg += f"<rect x='340' y='{mid - 17:.0f}' width='200' height='34' rx='6'/><text class='hub' x='440' y='{mid + 5:.0f}' text-anchor='middle'>{e(hub)}</text>"
    return f"<svg viewBox='0 0 880 {height}' role='img' aria-label='{e(hub)} refers to {len(left)} tables, and {len(right)} tables refer to it'>{svg}</svg>"


def variant_c():
    home = {h: h for h in hubs}
    for _ in range(3):  # a table joins the group it has the strongest link into
        for t in tables:
            if t in home or roles.get(t) == "lookup":
                continue
            near = [
                (c["confidence"], home[short(c["referenced_asset"])])
                for c in out[t]
                if short(c["referenced_asset"]) in home
            ]
            if near:
                home[t] = max(near)[1]
    groups = ""
    for h in hubs:
        members = sorted(t for t, g in home.items() if g == h and t != h)
        listed = "".join(
            f"<li><strong>{e(t)}</strong> {e(purpose(t))}{f' <em>{len(asked[t])} open</em>' if asked[t] else ''}</li>"
            for t in members
        )
        groups += f"<section><h2>Around {e(h)}</h2><p class='lede'>{e(ROLE.get(roles.get(h), ''))} {n(rows.get(h, 0))} rows. {key_line(h)}</p>{picture(h, members)}<details><summary>{len(members)} tables in this group</summary><ul class='plain'>{listed}</ul></details></section>"
    look = [t for t in tables if roles.get(t) == "lookup" and t not in home]
    rest = [t for t in tables if t not in home and t not in look]
    return f"""
<div class="map"><h1>{e(report["source_name"])} in {len(hubs)} pictures</h1>
<p class="summary">Each picture has one much-used table in the middle. Tables it refers to are on the left, and tables that refer to it are on the right.</p>
<p class="legend"><svg viewBox="0 0 40 10" width="40"><path class="s2" d="M0 5H40"/></svg> strong <svg viewBox="0 0 40 10" width="40"><path class="s1" d="M0 5H40"/></svg> probable. Open questions are not drawn.</p>
{groups}
<section><h2>Lists of codes</h2><p>{", ".join(f"<code>{e(t)}</code>" for t in look) or "None."}</p></section>
<section><h2>In no picture</h2><p class="lede">No join was found from these to a table above. They may be unused, or the link may be missing.</p><p>{", ".join(f"<code>{e(t)}</code>" for t in rest) or "None."}</p></section></div>"""


CSS = """
.sure{white-space:nowrap;font-size:13px;font-weight:600}.sure.s1{color:var(--ink-2);font-weight:400}
.facts,.reason{color:var(--ink-2);font-size:14px;margin:4px 0}.plain,.columns,.lookup nav ul{list-style:none;padding:0;margin:8px 0}
h1{font:650 clamp(28px,3.6vw,42px)/1.1 var(--display);letter-spacing:-.025em;margin:0 0 12px;overflow-wrap:anywhere}
[hidden]{display:none!important}body{padding-bottom:72px}
.letter{max-width:760px;margin:0 auto;padding:48px var(--gutter)}.letter section{margin-top:48px}
.letter article{border-top:1px solid var(--hair);padding:4px 0 14px}.letter h3{margin:14px 0 4px;font-family:var(--code)}
.questions{padding-left:28px}.questions li{margin:0 0 16px;padding-left:4px}.questions p{margin:0}
.answer{border-bottom:1px solid var(--baseline);color:var(--muted);font-size:13px;padding:8px 0 2px}
.lookup{display:grid;grid-template-columns:300px 1fr;height:calc(100vh - 56px)}
.lookup nav{border-right:1px solid var(--hair);background:var(--surface);padding:20px;overflow:auto}
.lookup nav h1{font-size:20px}.lookup nav>label{display:block;font-weight:600;font-size:13px;margin:14px 0 4px}
.lookup input[type=search]{width:100%;font:inherit;padding:8px 10px;border:1px solid var(--baseline);border-radius:6px;background:var(--page);color:var(--ink)}
.lookup fieldset{border:0;padding:0;margin:14px 0;display:flex;flex-wrap:wrap;gap:4px 12px;font-size:14px}.lookup legend{font-weight:600;font-size:13px}
.lookup nav li a{display:flex;justify-content:space-between;gap:8px;padding:6px 8px;border-radius:4px;color:var(--ink);text-decoration:none;font-size:14px}
.lookup nav li a:hover{background:var(--wash)}.lookup nav li a[aria-current]{background:var(--raised);font-weight:600}
small{color:var(--ink-2);font-weight:400}.sheets{overflow:auto;padding:32px var(--gutter)}.sheet{display:none;max-width:980px}.sheet.on{display:block}
.columns{display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));gap:2px 16px;font-size:14px}
.map{max-width:960px;margin:0 auto;padding:48px var(--gutter)}.map section{margin-top:48px}.map li{margin:6px 0}
.map svg{width:100%;height:auto;background:var(--surface);border:1px solid var(--hair);border-radius:6px}.legend svg{width:40px;border:0;background:none}
.map path{fill:none;stroke:var(--ink);stroke-width:1.5}.map path.s1{stroke:var(--muted);stroke-dasharray:5 4}
.map rect{fill:var(--raised);stroke:var(--ink)}.map text{font:13px var(--code);fill:var(--ink)}.map text.hub{font-weight:700}
summary{cursor:pointer;padding:10px 0}em{font-style:normal;color:var(--ink-2)}
.switch{position:fixed;bottom:12px;left:50%;transform:translateX(-50%);z-index:50;display:flex;align-items:center;gap:6px;background:#111;color:#fff;border-radius:999px;padding:5px 8px;font-size:14px;white-space:nowrap}
.switch button{font:inherit;color:#fff;background:#333;border:0;border-radius:999px;min-width:36px;height:34px;cursor:pointer}.switch span{padding:0 8px}
@media(max-width:760px){.lookup{display:block;height:auto}.lookup nav{border:0;max-height:46vh}.sheets{overflow:visible}}
@media print{.switch{display:none}}
"""

JS = """
const names={A:'Letter',B:'Lookup',C:'Neighbourhoods'},order=['A','B','C'];
let at=new URLSearchParams(location.search).get('variant');if(!order.includes(at))at='A';
function show(v,push){at=v;for(const s of document.querySelectorAll('[data-variant]'))s.hidden=s.dataset.variant!==v;
document.getElementById('which').textContent=v+' ('+names[v]+')';if(push){const u=new URL(location);u.searchParams.set('variant',v);u.hash='';try{history.replaceState(null,'',u)}catch{}scrollTo(0,0)}}
const step=d=>show(order[(order.indexOf(at)+d+3)%3],true);
document.getElementById('prev').onclick=()=>step(-1);document.getElementById('next').onclick=()=>step(1);
addEventListener('keydown',ev=>{if(ev.target.matches('input,textarea'))return;if(ev.key==='ArrowLeft')step(-1);if(ev.key==='ArrowRight')step(1)});
const links=[...document.querySelectorAll('#names a')],find=document.getElementById('find');
function sheet(){const id=location.hash.startsWith('#t-')?location.hash.slice(1):links[0].hash.slice(1);
for(const s of document.querySelectorAll('.sheet'))s.classList.toggle('on',s.id===id);
for(const a of links)a.hash==='#'+id?a.setAttribute('aria-current','true'):a.removeAttribute('aria-current');document.querySelector('.sheets').scrollTop=0}
function filter(){const q=find.value.trim().toLowerCase(),r=document.querySelector('[name=role]:checked').value;let shown=0;
for(const a of links){const text=document.getElementById(a.hash.slice(1)).querySelector('.columns').textContent.toLowerCase();
const ok=(!r||a.dataset.role===r)&&(!q||a.textContent.toLowerCase().includes(q)||text.includes(q));a.parentElement.hidden=!ok;shown+=ok}
document.getElementById('count').textContent=shown+' shown'}
find.oninput=filter;for(const i of document.querySelectorAll('[name=role]'))i.onchange=filter;addEventListener('hashchange',sheet);
show(at,false);sheet();filter();
"""

page = f"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'nonce-p517'; script-src 'nonce-p517'">
<title>PROTOTYPE 517: {e(report["source_name"])}</title><style nonce="p517">{stylesheet()}{CSS}</style></head><body>
<div data-variant="A">{variant_a()}</div><div data-variant="B" hidden>{variant_b()}</div><div data-variant="C" hidden>{variant_c()}</div>
<div class="switch" role="group" aria-label="Prototype variant"><button id="prev" aria-label="Previous variant">←</button><span id="which" role="status"></span><button id="next" aria-label="Next variant">→</button></div>
<script nonce="p517">{JS}</script></body></html>"""
(HERE / "document.html").write_text(page, encoding="utf-8", newline="\n")
print(
    "tables",
    len(tables),
    "joins",
    len(joins),
    "strong",
    strong,
    "questions",
    len(questions),
    "alone",
    alone,
)
print("roles", dict(role_count), "hubs", hubs, "KB", len(page) // 1024)
