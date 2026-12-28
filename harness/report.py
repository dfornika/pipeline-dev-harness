"""report.html: how the pipelines did, in one file that needs nothing else."""
import csv
import html
import itertools
import math
import os
import statistics
from datetime import date

from . import changes, db
from .stats import mean_interval, samples_needed, share_interval, sign_test

e = lambda x: html.escape(str(x))
pct = lambda x: f"{100 * x:.0f}%" if x in (0, 1) or 0.01 <= x <= 0.99 else f"{100 * x:.1f}%"
SERIES = 8


def level_name(pairs):
    return "all" if pairs is None else f"{pairs:,}"


def level_key(pairs):
    return math.inf if pairs is None else pairs


def assessed(j):
    return j["status"] == "done" and not j["measures"].get("assessed", "yes").startswith("no")


def found_share(j):
    """Of the known answers, the share that the pipeline gave. None if there are none."""
    known = [o for o, _ in j["answers"].values() if o != "extra"]
    if not assessed(j):
        return 0.0
    return known.count("right") / len(known) if known else None


def errors(j):
    return [(i, o, d) for i, (o, d) in j["answers"].items() if o in ("wrong", "extra")]


def arms(jobs):
    """{(pipeline, settings): {version: [jobs]}}, the versions from old to new."""
    found = {}
    for j in jobs:
        key = j["pipeline"], tuple(sorted(j["settings"].items()))
        found.setdefault(key, {}).setdefault(j["version"], []).append(j)
    return {k: dict(sorted(v.items(), key=lambda x: max(j["finished_at"] for j in x[1]))) for k, v in sorted(found.items())}


def arm_names(keys):
    """A short name of each: the pipeline, with only the settings that vary."""
    vary = {}
    for pipeline, settings in keys:
        for k, v in settings:
            vary.setdefault((pipeline, k), set()).add(v)
    return {(p, s): p + "".join(f", {k} {v}" for k, v in s if len(vary[p, k]) > 1) for p, s in keys}


def summarize(jobs):
    """The numbers of one arm at one level."""
    ok = [j for j in jobs if assessed(j)]
    shares = [x for x in map(found_share, jobs) if x is not None]
    clean = sum(not errors(j) for j in ok)
    return {"n": len(jobs), "failed": sum(j["status"] == "failed" for j in jobs), "assessed": len(ok),
            "clean": clean, "clean_interval": share_interval(clean, len(ok)),
            "found": statistics.fmean(shares) if shares else None, "found_interval": mean_interval(shares),
            "no_call": sum(o == "no_call" for j in ok for o, _ in j["answers"].values()),
            "wrong": sum(o == "wrong" for j in ok for o, _ in j["answers"].values()),
            "extra": sum(o == "extra" for j in ok for o, _ in j["answers"].values())}


def compare(a, b):
    """Of the samples and levels that both have: how many came out the same, and the rest."""
    index = {(j["sample"], j["pairs"]): j for j in b}
    both = [(j, index[j["sample"], j["pairs"]]) for j in a if (j["sample"], j["pairs"]) in index]
    result = lambda j: (j["status"], assessed(j), {i: o for i, (o, _) in j["answers"].items()})
    return len(both), [(x, y) for x, y in both if result(x) != result(y)]


def within_samples(a, b):
    """Compare two sets of runs sample by sample. The samples differ from each other much
    more than two versions do on one sample, and this leaves that out (Fisher's blocking).
    One row per level, so that each sample counts once in it."""
    index = {(j["sample"], j["pairs"]): j for j in b}
    levels = {}
    for j in a:
        other = index.get((j["sample"], j["pairs"]))
        if other and assessed(j) and assessed(other):
            levels.setdefault(j["pairs"], []).append((j, other))
    rows = []
    for level in sorted(levels, key=level_key):
        pairs = levels[level]
        change = [len(errors(y)) - len(errors(x)) for x, y in pairs]
        fewer, more = sum(c < 0 for c in change), sum(c > 0 for c in change)
        found = [found_share(y) - found_share(x) for x, y in pairs if found_share(x) is not None and found_share(y) is not None]
        points = lambda x: f"{100 * x:+.1f}"
        interval = mean_interval(found)
        gain = "–" if not found else points(sum(found) / len(found)) + (f" ({points(interval[0])} to {points(interval[1])})" if interval else "")
        p = sign_test(fewer, more)
        rows.append([level_name(level), len(pairs), fewer, more, len(pairs) - fewer - more, ("&lt;0.001" if p < 0.001 else f"{p:.2g}") if fewer + more else "–", gain])
    return table(["Read pairs", "Samples", "Fewer errors", "More errors", "As many", "By chance (p)", "Found, points more (95%)"], rows, set(range(7))) if rows else ""


def growth(benchmark, jobs, step=5):
    """The numbers after the first 5 samples, 10, and so on, in the order of samples.tsv:
    an order that was fixed before there were results."""
    order = {s: i for i, s in enumerate(benchmark.samples)}
    jobs = sorted(jobs, key=lambda j: order[j["sample"]])
    return {n: summarize(jobs[:n]) for n in sorted({*range(step, len(jobs), step), len(jobs)})}


def outlook(benchmark, s):
    """What more samples would do for the share without errors."""
    if not s["assessed"]:
        return "none could be assessed"
    share, (low, high) = s["clean"] / s["assessed"], s["clean_interval"]
    now, need = f"{s['clean']} of {s['assessed']} without errors ({interval_text((low, high))})", samples_needed(share, benchmark.margin)
    if high - low <= 2 * benchmark.margin:
        return f"{now}: within the margin of {pct(benchmark.margin)} to each side"
    return f"{now}. A margin of {pct(benchmark.margin)} to each side takes " + (f"about {need} samples, if the share stays the same" if need else "thousands of samples")


def table(head, rows, numbers=()):
    cell = lambda tag, i, x: f"<{tag}{' class=num' if i in numbers else ''}>{x}</{tag}>"
    return ("<div class=scroll><table><thead><tr>" + "".join(cell("th", i, h) for i, h in enumerate(head)) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(cell("td", i, x) for i, x in enumerate(r)) + "</tr>" for r in rows) + "</tbody></table></div>")


def chart(series, levels, label, names=level_name, title="read pairs per sample"):
    """Lines of a share by level. series: [(name, {level: (value, interval, text)})]"""
    w, h, left, right, top, bottom = 720, 300, 48, 16, 12, 44
    x = lambda i: left + (w - left - right) * (i + 0.5) / len(levels)
    y = lambda v: top + (h - top - bottom) * (1 - v)
    out = [f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{e(label)}">']
    for v in (0, 0.25, 0.5, 0.75, 1):
        out.append(f'<line class="{"axis" if v == 0 else "grid"}" x1="{left}" x2="{w - right}" y1="{y(v)}" y2="{y(v)}"/>'
                   f'<text class="tick" x="{left - 8}" y="{y(v) + 4}" text-anchor="end">{pct(v)}</text>')
    for i, l in enumerate(levels):
        out.append(f'<text class="tick" x="{x(i)}" y="{h - bottom + 18}" text-anchor="middle">{names(l)}</text>')
    out.append(f'<text class="tick" x="{(left + w - right) / 2}" y="{h - 6}" text-anchor="middle">{title}</text>')
    for n, (name, points) in enumerate(series):
        # Side by side, so that lines on top of each other can still be told apart
        shift = (n - (len(series) - 1) / 2) * 10
        at = [(x(i) + shift, points[l]) for i, l in enumerate(levels) if l in points]
        out.append(f'<g style="--s:var(--s{n + 1})">')
        for px, (v, interval, _) in at:
            if interval:
                out.append(f'<line class="whisker" x1="{px:.1f}" x2="{px:.1f}" y1="{y(interval[0]):.1f}" y2="{y(interval[1]):.1f}"/>')
        out.append('<path class="line" d="' + " ".join(f"{'L' if i else 'M'}{px:.1f} {y(v[0]):.1f}" for i, (px, v) in enumerate(at)) + '"/>')
        for px, (v, _, text) in at:
            out.append(f'<circle class="dot" cx="{px:.1f}" cy="{y(v):.1f}" r="5"/><circle class="hit" cx="{px:.1f}" cy="{y(v):.1f}" r="13" '
                       f'tabindex="0"><title>{e(name)}: {e(text)}</title></circle>')
        out.append("</g>")
    return "".join(out) + "</svg>"


def interval_text(i):
    return f"{pct(i[0])} to {pct(i[1])}" if i else "no interval"


def items_text(items, most=6):
    text = "; ".join(f"{e(i)} ({e(o.replace('_', ' '))}{': ' + e(d) if d else ''})" for i, o, d in items[:most])
    return text + (f"; and {len(items) - most} more" if len(items) > most else "")


def read_notes(benchmark):
    path, notes = benchmark.path("notes.tsv"), {}
    if os.path.exists(path):
        with open(path, newline="") as f:
            for r in csv.reader(f, delimiter="\t"):
                if len(r) > 1 and r[1].strip():
                    notes.setdefault(r[0], []).append(r[1])
    return notes


def outcome_text(j):
    if j["status"] == "failed":
        return "failed"
    if not assessed(j):
        return "not assessed"
    counts = [o for o, _ in j["answers"].values()]
    return ", ".join(f"{counts.count(o)} {o.replace('_', ' ')}" for o in db.OUTCOMES if counts.count(o)) or "nothing known or found"


def write(benchmark, path, held_out=False, say=print):
    jobs = [j for j in db.load(db.connect(benchmark.path("harness.db")), held_out) if j["sample"] in benchmark.samples]
    if not jobs:
        say("There are no results yet")
        return
    everything = arms(jobs)
    names = arm_names(everything)
    latest = {k: list(v.values())[-1] for k, v in everything.items()}
    levels = sorted({j["pairs"] for js in latest.values() for j in js}, key=level_key)
    numbers = {k: {l: summarize(js) for l in levels if (js := [j for j in latest[k] if j["pairs"] == l])} for k in latest}
    parts = []

    # Pipelines that were run with several settings get a section of their own, unless there are no others
    count = {}
    for p, _ in latest:
        count[p] = count.get(p, 0) + 1
    main = [k for k in latest if count[k[0]] == 1] or list(latest)
    swept = [p for p in count if count[p] > 1 and len(main) < len(latest)]
    levels = sorted({l for k in main for l in numbers[k]}, key=level_key)

    shown = main[:SERIES]
    legend = "" if len(shown) < 2 else "<p class=legend>" + "".join(
        f'<span><i style="background:var(--s{i + 1})"></i>{e(names[k])}</span>' for i, k in enumerate(shown)) + "</p>"
    if len(main) > SERIES:
        legend += f"<p class=caption>The charts show the first {SERIES} of {len(main)}; the table has them all.</p>"
    found = [(names[k], {l: (s["found"], s["found_interval"], f"{level_name(l)} read pairs, {pct(s['found'])} ({interval_text(s['found_interval'])}), "
                             f"{s['n']} samples") for l, s in numbers[k].items() if s["found"] is not None}) for k in shown]
    clean = [(names[k], {l: (s["clean"] / s["assessed"], s["clean_interval"], f"{level_name(l)} read pairs, {s['clean']} of {s['assessed']} "
                             f"({interval_text(s['clean_interval'])})") for l, s in numbers[k].items() if s["assessed"]}) for k in shown]
    parts.append("<h2>How much is found?</h2><p>The share of a sample's known answers that the pipeline gave, on average over the "
                 "samples. A sample that it failed or wouldn't assess counts as 0%.</p>" + legend + chart(found, levels, "Share of the known answers found, by read pairs"))
    parts.append("<h2>Is what it says right?</h2><p>The share of the assessed samples without a single wrong or extra answer. "
                 "Saying that something can't be told isn't an error.</p>" + legend + chart(clean, levels, "Share of samples without errors, by read pairs"))

    rows = lambda keys: [[e(names[k]), level_name(l), s["n"], s["failed"] or "–", s["n"] - s["failed"] - s["assessed"] or "–",
             pct(s["found"]) + (f" ({interval_text(s['found_interval'])})" if s["found_interval"] else "") if s["found"] is not None else "–",
             f"{s['clean']} of {s['assessed']} ({interval_text(s['clean_interval'])})" if s["assessed"] else "–", s["wrong"], s["extra"], s["no_call"]]
            for k in keys for l, s in numbers[k].items()]
    head = ["Pipeline", "Read pairs", "Samples", "Failed", "Not assessed", "Found", "Without errors", "Wrong", "Extra", "No call"]
    parts.append("<h2>The numbers</h2><p>In brackets, 95% intervals: over samples, not over answers. An average gets none with fewer than 5 samples, or if they are all the same.</p>" + table(
        head, rows(main), set(range(1, 10))))

    top = levels[-1]
    grown = {k: growth(benchmark, [j for j in latest[k] if j["pairs"] == top]) for k in shown if top in numbers[k]}
    steps = sorted({n for g in grown.values() for n in g})
    if len(steps) > 1:
        lines = lambda value, interval, text: [(names[k], {n: (value(s), s[interval], f"first {n} samples, {text(s)}") for n, s in g.items() if value(s) is not None})
                                               for k, g in grown.items()]
        draw = lambda series, label: chart(series, steps, label, str, "samples, in the order of samples.tsv")
        parts.append(f"<h2>How sure is it?</h2><p>What more samples do for the numbers with {level_name(top)} read pairs. As samples come in the intervals get narrower, "
                     "but ever more slowly: half the width takes about four times the samples.</p>" + legend
                     + "<h3>Known answers found</h3>" + draw(lines(lambda s: s["found"], "found_interval", lambda s: f"{pct(s['found'])} ({interval_text(s['found_interval'])})"), "Share found, by number of samples")
                     + "<h3>Samples without errors</h3>" + draw(lines(lambda s: s["clean"] / s["assessed"] if s["assessed"] else None, "clean_interval",
                                                                    lambda s: f"{s['clean']} of {s['assessed']} ({interval_text(s['clean_interval'])})"), "Share without errors, by number of samples")
                     + "<ul>" + "".join(f"<li>{e(names[k])}: {e(outlook(benchmark, numbers[k][top]))}.</li>" for k in grown) + "</ul>"
                     "<p>Decide how many samples to run, or how narrow is narrow enough, beforehand. Stopping when the numbers look good makes them look better than they are.</p>")

    def differences(pairs):
        return table(["Sample", "Read pairs", "First", "Second", "Answers that differ"], [
            [e(x["sample"]), level_name(x["pairs"]), outcome_text(x), outcome_text(y), items_text([
                (i, f"{x['answers'].get(i, ('–',))[0]} / {y['answers'].get(i, ('–',))[0]}", "") for i in {**x["answers"], **y["answers"]}
                if x["answers"].get(i, ("",))[0] != y["answers"].get(i, ("",))[0]])]
            for x, y in sorted(pairs, key=lambda p: (p[0]["sample"], level_key(p[0]["pairs"])))[:40]], {1})

    text = []
    for a, b in itertools.combinations(main, 2):
        n, differ = compare(latest[a], latest[b])
        if n:
            text.append(f"<h3>{e(names[a])}, and {e(names[b])}</h3><p>The same answers in {n - len(differ)} of {n} runs of the same reads. The second, compared with the first within each sample:</p>" + within_samples(latest[a], latest[b])
                        + (differences(differ) if differ else ""))
        if len(text) == 6:
            break
    if text:
        parts.append("<h2>Do they agree with each other?</h2>" + "".join(text))

    for p in swept:
        keys = sorted((k for k in latest if k[0] == p), key=lambda k: [(isinstance(v, str), v) for _, v in k[1]])
        text = "".join(f"<h3>{e(names[k])}, compared with {e(names[keys[0]])}</h3><p>The same answers in {n - len(differ)} of {n} runs.</p>" + within_samples(latest[keys[0]], latest[k])
                       for k in keys[1:] for n, differ in [compare(latest[keys[0]], latest[k])])
        parts.append(f"<h2>Other settings: {e(p)}</h2>" + table(head, rows(keys), set(range(1, 10))) + text +
                     "<p>The more settings are tried, the likelier it is that one looks best by chance.</p>")

    text, noted = [], {(c["pipeline"], c["version"]): c for c in changes.read(benchmark)}
    for k, versions in everything.items():
        for old, new in reversed(list(itertools.pairwise(versions))):
            n, differ = compare(versions[old], versions[new])
            c = noted.get((k[0], new))
            about = f"<p><strong>Changed:</strong> {e(c['change'])}</p><p><strong>Expected</strong> ({'before it was run' if c['runs_before'] == '0' else 'noted after ' + e(c['runs_before']) + ' runs'}, {e(c['date'])}): {e(c['expected'])}</p>" if c else ""
            same = {(j["sample"], j["pairs"]) for j in versions[old]} & {(j["sample"], j["pairs"]) for j in versions[new]}
            total = lambda v, o: sum(x == o for j in versions[v] if (j["sample"], j["pairs"]) in same for x, _ in j["answers"].values())
            totals = table(["Answers, in the runs that both have", "Before", "After"], [[o.replace("_", " ").capitalize(), total(old, o), total(new, o)] for o in db.OUTCOMES], {1, 2})
            better = sum((len(errors(y)), -(found_share(y) or 0)) < (len(errors(x)), -(found_share(x) or 0)) for x, y in differ)
            text.append(f"<h3>{e(names[k])}: version {e(old)}, then {e(new)}</h3>{about}{totals}<p>Of {n} runs of the same reads, {n - len(differ)} came out the same, "
                        f"{better} better and {len(differ) - better} otherwise different. Within each sample:</p>" + within_samples(versions[old], versions[new]) + (differences(differ) if differ else ""))
    if text:
        parts.append("<h2>What each change did</h2><p>Each version with the one before it, the latest first.</p>" + "".join(text))

    notes = read_notes(benchmark)
    wrong = sorted(((j, names[k]) for k in latest for j in latest[k] if j["status"] == "failed" or (assessed(j) and errors(j))),
                   key=lambda x: (x[0]["sample"], -level_key(x[0]["pairs"]), x[1]))
    by_sample = {}
    for j, name in wrong:
        what = e(j["error"]) if j["status"] == "failed" else items_text(errors(j))
        by_sample.setdefault(j["sample"], {}).setdefault(what, []).append(f"{e(name)} {level_name(j['pairs'])}")
    parts.append("<h2>What to look into</h2><p>Every wrong or extra answer, and why, as far as somebody has written it down in <code>notes.tsv</code>.</p>"
                 + (table(["Sample", "Wrong or extra", "In", "Note"], [
                     [e(s) if i == 0 else "", what, "; ".join(where), "<br>".join(map(e, notes.get(s, ["–"]))) if i == 0 else ""]
                     for s, whats in by_sample.items() for i, (what, where) in enumerate(whats.items())]) if wrong else "<p>Nothing.</p>"))

    samples = {j["sample"] for js in latest.values() for j in js}
    facts = [("Samples", f"{len(samples)}, {'held out' if held_out else 'for development'}"), ("Made on", date.today().isoformat())]
    facts += [(e(p), "version " + ", ".join(sorted({j["version"] for k in latest if k[0] == p for j in latest[k]}))) for p in dict.fromkeys(k[0] for k in latest)]
    with open(os.path.join(os.path.dirname(__file__), "report.html")) as f:
        page = f.read()
    for key, value in {"TITLE": e(benchmark.title), "FACTS": "".join(f"<div><dt>{k}</dt><dd>{e(v)}</dd></div>" for k, v in facts),
                       "BODY": "".join(f"<section>{p}</section>" for p in parts)}.items():
        page = page.replace("{{" + key + "}}", value)
    with open(path, "w") as f:
        f.write(page)
    for k in numbers:
        for l, s in numbers[k].items():
            say(f"  {names[k]}, {level_name(l)}: found {pct(s['found']) if s['found'] is not None else '–'}, without errors "
                f"{s['clean']} of {s['assessed']}" + (f", {s['n'] - s['assessed']} failed or not assessed" if s["n"] > s["assessed"] else ""))
    say(f"Report: {path}")
