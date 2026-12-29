"""report.html: how the pipelines did, in one file that needs nothing else."""
import csv
import html
import itertools
import math
import os
import statistics
from datetime import date

from . import changes, db, screen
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


def exploring(benchmark):
    """The pipelines that are run to find out which settings matter."""
    return {p.name for p in benchmark.pipelines.values() if p.perturb or p.screen}


def defaults(benchmark, pipeline):
    """The key in arms() of the pipeline with its usual settings."""
    return pipeline, tuple(sorted(benchmark.pipelines[pipeline].settings.items()))


def answer_changes(a, b):
    """[(item, outcome in a, outcome in b, is b better?)] of two runs of one sample. The
    answers of a run that failed or wasn't assessed count as not told."""
    rank = {"right": 2, "no_call": 1, "wrong": 0, "extra": 0}
    a, b = ({i: o for i, (o, _) in j["answers"].items()} if assessed(j) else {} for j in (a, b))
    found = []
    for i in {**a, **b}:
        missing = 2 if "extra" in (a.get(i), b.get(i)) else 1  # not giving an extra answer is right
        x, y = (rank.get(o.get(i), missing) for o in (a, b))
        if x != y:
            found.append((i, a.get(i), b.get(i), y > x))
    return found


def number(text):
    try:
        x = float(text)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def sensitivity(benchmark, pipeline, everything):
    """What changing one setting at a time did, compared with the usual settings on the
    same reads: [(setting, [row])], from the most answers changed to the fewest."""
    base = defaults(benchmark, pipeline)
    if base not in everything:
        return []
    version, usual = list(everything[base].items())[-1]
    usual = {(j["sample"], j["pairs"]): j for j in usual}
    found = {}
    for (p, settings), versions in everything.items():
        differ = [(k, v) for k, v in settings if dict(base[1]).get(k) != v]
        if p != pipeline or len(differ) != 1 or len(settings) != len(base[1]):
            continue
        levels = {}
        for j in versions.get(version, []):
            if (j["sample"], j["pairs"]) in usual:
                levels.setdefault(j["pairs"], []).append((usual[j["sample"], j["pairs"]], j))
        (setting, value), = differ
        for level, pairs in levels.items():
            changes = [(y["sample"], *c) for x, y in pairs for c in answer_changes(x, y)]
            measures = {}
            for x, y in pairs:
                for name in x["measures"]:
                    before, after = number(x["measures"][name]), number(y["measures"].get(name))
                    if before is not None and after is not None:
                        measures.setdefault(name, []).append(after - before)
            found.setdefault(setting, []).append({
                "value": value, "pairs": level, "n": len(pairs), "changes": changes,
                "samples": len({c[0] for c in changes}), "better": sum(c[4] for c in changes),
                "errors": sum(len(errors(y)) * assessed(y) - len(errors(x)) * assessed(x) for x, y in pairs),
                "lost": sum(assessed(x) - assessed(y) for x, y in pairs),
                "measures": {k: statistics.fmean(v) for k, v in measures.items() if any(v)}})
    for rows in found.values():
        rows.sort(key=lambda r: (isinstance(r["value"], str), r["value"], level_key(r["pairs"])))
    return sorted(found.items(), key=lambda x: (-max(len(r["changes"]) for r in x[1]), -max(r["samples"] for r in x[1]), x[0]))


def sensitivity_section(benchmark, pipeline, found):
    usual = benchmark.pipelines[pipeline].settings
    touched = lambda r: r["changes"] or r["measures"] or r["lost"] or r["errors"]
    name = lambda o: (o or "not given").replace("_", " ")

    def what(r):
        found = {}  # {(before, after): {sample: [item]}}
        for s, i, a, b, _ in r["changes"]:
            found.setdefault((name(a), name(b)), {}).setdefault(s, []).append(e(i))
        return "; ".join(f"{a}, then {b}: " + ", ".join(f"{' and '.join(items) if len(items) < 3 else f'{len(items)} answers'} of {e(s)}" for s, items in by.items())
                         for (a, b), by in found.items())

    rows = [[e(k) if i == 0 else "", e(usual[k]) if i == 0 else "", e(r["value"]), level_name(r["pairs"]), len(r["changes"]) or "–", f"{r['samples']} of {r['n']}",
             r["better"] or "–", len(r["changes"]) - r["better"] or "–", f"{r['errors']:+d}" if r["errors"] else "–",
             "<br>".join([f"{e(m.replace('_', ' '))} {v:+.2g}".replace(" ", "&nbsp;") for m, v in r["measures"].items()] + [f"assessed {-r['lost']:+d}"] * bool(r["lost"])) or "–"]
            for k, rs in found if any(map(touched, rs)) for i, r in enumerate(rs)]
    same = [k for k, rs in found if not any(map(touched, rs))]
    return (f"<h2>Which settings matter? {e(pipeline)}</h2><p>Each run has one setting changed, and is compared with the usual settings on the same reads. "
            "The settings that changed the most answers are at the top. An answer is better if it is right where it wasn't, or no longer wrong; saying that something can't be told is in between.</p>"
            + (table(["Setting", "Usual", "Changed to", "Read pairs", "Answers changed", "In samples", "Better", "Worse", "Errors", "Measures, on average"], rows, set(range(1, 9))) if rows else "")
            + (f"<p>Changed no answers or measures: {e(', '.join(same))}.</p>" if same else "")
            + ("<h3>The answers that changed</h3><ul>" + "".join(f"<li>{e(k)} {e(r['value'])}, {level_name(r['pairs'])} read pairs: {what(r)}</li>"
                                                                 for k, rs in found for r in rs if r["changes"]) + "</ul>" if any(r["changes"] for _, rs in found for r in rs) else "")
            + "<p>How much a setting seems to matter depends on how far it was moved, and on the samples. Settings that only matter together don't show here, but do with <code>screen</code>. "
              "If the pipeline doesn't give the same results each time, some of this is chance.</p>")


def together(benchmark, pipeline, everything):
    """What the screening design found: {"settings": [row], "pairs": [row], "left_out": how many
    samples and levels that don't have all its runs yet}. Each row has the settings, or the pairs
    that can't be told apart, and a dict of numbers per level: from most answers changed to fewest."""
    p = benchmark.pipelines[pipeline]
    design, combinations = screen.runs(list(p.screen)), [tuple(sorted(s.items())) for s in p.combinations()]
    versions = {}  # {version: {(level, sample): {settings: job}}}
    for settings in combinations:
        for version, jobs in everything.get((pipeline, settings), {}).items():
            for j in jobs:
                versions.setdefault(version, {}).setdefault((j["pairs"], j["sample"]), {})[settings] = j
    if not versions:
        return None
    # The latest version, or the latest one that has a sample with all runs
    last = lambda v: max(j["finished_at"] for by in versions[v].values() for j in by.values())
    complete = lambda v: any(len(by) == len(design) for by in versions[v].values())
    version = max(versions, key=lambda v: (complete(v), last(v)))
    levels = {}
    for (level, _), by in sorted(versions[version].items(), key=lambda x: (level_key(x[0][0]), x[0][1])):
        if len(by) == len(design):
            levels.setdefault(level, []).append([by[s] for s in combinations])

    def numbers(settings, samples):
        what = lambda values: screen.effect(design, settings, values)
        r = {"n": len(samples), "samples": 0, "better": 0, "worse": 0, "errors": 0, "answers": [], "measures": {}}
        measures = {}
        for jobs in samples:
            ok = [assessed(j) for j in jobs]
            items = {i: o == "extra" for j in jobs for i, (o, _) in j["answers"].items()}
            changed = []
            for item, extra in items.items():
                given = [j["answers"].get(item, (None,))[0] if a else None for j, a in zip(jobs, ok)]
                x = what([o is None if extra else o == "right" for o in given])  # not giving an extra answer is right
                r["better"], r["worse"] = r["better"] + max(x, 0), r["worse"] + max(-x, 0)
                wrong = what([o in ("wrong", "extra") for o in given])
                r["errors"] += wrong
                if x or wrong:
                    changed.append((max(abs(x), abs(wrong)), item, jobs[0]["sample"]))
            r["answers"] += changed
            r["samples"] += bool(changed)
            for name in {**jobs[0]["measures"], "assessed": ""}:
                values = ok if name == "assessed" else [number(j["measures"].get(name)) for j in jobs]
                if None not in values:
                    measures.setdefault(name, []).append(what(values))
        r["answers"].sort(key=lambda a: -a[0])
        r["measures"] = {k: m for k, v in measures.items() if abs(m := statistics.fmean(v)) > 1e-9}
        return r

    size = lambda row: max((max(r["better"] + r["worse"], abs(r["errors"])) for r in row[1].values()), default=0)
    rows = lambda groups: sorted(((g, {l: numbers(g[0], samples) for l, samples in levels.items()}) for g in groups), key=size, reverse=True)
    settings = rows([[(k,)] for k in p.screen])
    # Of pairs that can't be told apart, first the likeliest: whose settings both matter by themselves for the same answers
    alone = {(g[0][0], l, i, s): x for g, by in settings for l, r in by.items() for x, i, s in r["answers"]}
    likely = lambda pair, by: -sum(min(alone.get((k, l, i, s), 0) for k in pair) for l, r in by.items() for _, i, s in r["answers"])
    pairs = [(sorted(g, key=lambda pair: likely(pair, by)), by) for g, by in rows(screen.pairs(list(p.screen)))]
    return {"settings": settings, "pairs": pairs, "levels": levels,
            "design": design, "left_out": sum(len(by) < len(design) for by in versions[version].values())}


def together_section(benchmark, pipeline, found):
    values, design = benchmark.pipelines[pipeline].screen, found["design"]
    title = f"<h2>Which settings matter together? {e(pipeline)}</h2>"
    left_out = f"<p>Left out, as not all of their {len(design)} runs are done: {found['left_out']} of the samples, counted at each number of read pairs.</p>" if found["left_out"] else ""
    if not found["levels"]:
        return title + left_out
    size = lambda r: max(r["better"] + r["worse"], abs(r["errors"]))
    touched = lambda by: any(size(r) or r["measures"] for r in by.values())
    amount = lambda x, sign="": f"{x:{sign}.2f}".rstrip("0").rstrip(".") if abs(x) >= 0.005 else "–"
    cells = lambda level, r: [level_name(level), amount(r["better"]), amount(r["worse"]), amount(r["errors"], "+"), f"{r['samples']} of {r['n']}",
                              "<br>".join(f"{e(m.replace('_', ' '))} {v:+.2g}".replace(" ", "&nbsp;") for m, v in r["measures"].items()) or "–"]
    head = ["Read pairs", "Better", "Worse", "Errors", "In samples", "Measures, on average"]
    single = [[e(g[0][0]) if i == 0 else "", *([e(v) for v in values[g[0][0]]] if i == 0 else ["", ""]), *cells(l, r)]
              for g, by in found["settings"] if touched(by) for i, (l, r) in enumerate(by.items())]
    double = [[" or<br>".join(e(screen.names_of([pair])) for pair in g) if i == 0 else "", *cells(l, r)]
              for g, by in found["pairs"] if touched(by) for i, (l, r) in enumerate(by.items())]
    same = [e(screen.names_of(g) if len(g[0]) > 1 else g[0][0]) for g, by in found["settings"] + found["pairs"] if not touched(by)]

    def closer(group, by):
        """The averages behind the effect of a pair, at the level where it is largest."""
        level = max(by, key=lambda l: size(by[l]))
        samples, answers = found["levels"][level], by[level]["answers"]
        count = lambda j, *outcomes: sum(o in outcomes for o, _ in j["answers"].values()) if assessed(j) else 0
        def average(a, b, high):
            at = [i for i, run in enumerate(design) if (run[a], run[b]) == high]
            right, wrong = (sum(count(jobs[i], *o) for jobs in samples for i in at) / len(at) for o in (["right"], ["wrong", "extra"]))
            return f"{right:.4g} right, {wrong:.3g} error{'s' * (wrong != 1)}"
        return (f"<p><strong>{e(screen.names_of(group))}</strong>, {level_name(level)} read pairs</p>"
                + table(["Settings", "Both low", "Only the first high", "Only the second high", "Both high"],
                        [[e(screen.names_of([(a, b)]))] + [average(a, b, high) for high in [(False, False), (True, False), (False, True), (True, True)]] for a, b in group], {1, 2, 3, 4})
                + "<p>The answers behind it, from the most affected: " + ", ".join(f"{e(i)} of {e(s)}" for _, i, s in answers[:6]) + (f", and {len(answers) - 6} more" if len(answers) > 6 else "") + ".</p>")

    strongest = [(g, by) for g, by in found["pairs"] if any(size(r) for r in by.values())][:3]
    mixed = [g for g, _ in found["pairs"] if len(g) > 1]
    n = len(values)
    return (title + f"<p>Each sample was run {len(design)} times on the same reads, with every setting at its low value in half of the runs and at its high one in the others. "
            "The numbers are answers, of all the samples together: how many more there are, on average, with the setting high than with it low. "
            "Better are answers that became right, or extra ones that went away; worse is the opposite.</p>" + left_out
            + "<h3>Each setting by itself</h3>" + (table(["Setting", "Low", "High", *head], single, set(range(1, 8))) if single else "<p>None changed anything.</p>")
            + "<h3>Two settings together</h3><p>What two settings do together, beyond what each does by itself: half of how much more the first does when the second is high than when it is low.</p>"
            + (table(["Settings", *head], double, set(range(1, 6))) if double else "<p>No two settings changed anything together.</p>")
            + (f"<p>Changed no answers or measures: {'; '.join(same)}.</p>" if same else "")
            + ("<h3>What it can't tell apart</h3><p>With " + f"{n} settings in {len(design)} runs, these pairs always come out the same. An effect of one can be of any of them, or of several. "
               "Where one had an effect, the first is the likeliest, as its settings also matter the most by themselves for the same answers. That is a guess:</p><ul>"
               + "".join(f"<li>{e(screen.names_of(g))}</li>" for g in mixed) + "</ul><p>To find out which, run a <code>sweep</code> of the settings of one pair.</p>" if mixed
               else "<p>With this number of settings, every pair can be told from the others.</p>")
            + (f"<p>What three settings only do together can show up as an effect of {'two others together' if n == 5 else 'another setting by itself'}.</p>" if n > 4 else "")
            + ("<h3>The strongest pairs, closer</h3><p>Right answers and errors of all the samples together, on average over the runs with these values.</p>" + "".join(closer(*x) for x in strongest) if strongest else "")
            + "<p>How much a setting seems to matter depends on how far apart its values are, and on the samples. If the pipeline doesn't give the same results each time, some of this is chance.</p>")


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
    explored = exploring(benchmark)
    if not jobs:
        say("There are no results yet")
        return
    everything = arms(jobs)
    latest = {k: list(v.values())[-1] for k, v in everything.items()}
    levels = sorted({j["pairs"] for js in latest.values() for j in js}, key=level_key)
    numbers = {k: {l: summarize(js) for l in levels if (js := [j for j in latest[k] if j["pairs"] == l])} for k in latest}
    parts = []

    # Pipelines that were run with several settings get a section of their own, unless there are no others
    count = {}
    for p, _ in latest:
        count[p] = count.get(p, 0) + 1
    ordinary = [k for k in latest if k[0] not in explored]
    unscreened = [k for k in latest if k not in ordinary and not benchmark.pipelines[k[0]].screen]
    main = ([k for k in ordinary if count[k[0]] == 1] or ordinary
            or [k for k in unscreened if k == defaults(benchmark, k[0])] or unscreened)
    swept = [p for p in count if count[p] > 1 and p not in explored and len(main) < len(ordinary)]
    settings_found = {p: s for p in count if p in explored and benchmark.pipelines[p].perturb and (s := sensitivity(benchmark, p, everything))}
    screened = {p: s for p in count if p in explored and benchmark.pipelines[p].screen and (s := together(benchmark, p, everything))}
    samples = {j["sample"] for js in latest.values() for j in js}
    version_of = {p: ", ".join(sorted({j["version"] for k in latest if k[0] == p for j in latest[k]})) for p in count}
    # Its runs are there to show what settings do, not how good the pipeline is: only in that section
    for k in [k for k in latest if k[0] in explored and k not in main]:
        for d in (everything, latest, numbers):
            del d[k]
    names = arm_names(everything)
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

    if not main:  # only a screening design: it has a section of its own
        parts, levels = [], [None]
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

    parts += [sensitivity_section(benchmark, p, found) for p, found in settings_found.items()]
    parts += [together_section(benchmark, p, found) for p, found in screened.items()]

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
    if latest:
        parts.append("<h2>What to look into</h2><p>Every wrong or extra answer, and why, as far as somebody has written it down in <code>notes.tsv</code>.</p>"
                     + (table(["Sample", "Wrong or extra", "In", "Note"], [
                         [e(s) if i == 0 else "", what, "; ".join(where), "<br>".join(map(e, notes.get(s, ["–"]))) if i == 0 else ""]
                         for s, whats in by_sample.items() for i, (what, where) in enumerate(whats.items())]) if wrong else "<p>Nothing.</p>"))

    facts = [("Samples", f"{len(samples)}, {'held out' if held_out else 'for development'}"), ("Made on", date.today().isoformat())]
    facts += [(e(p), "version " + v) for p, v in version_of.items()]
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
    for p, found in settings_found.items():
        say(f"  {p}, most answers changed by one setting: " + ", ".join(f"{k} {max(len(r['changes']) for r in rows)}" for k, rows in found))
    for p, found in screened.items():
        strongest = [screen.names_of(g) for g, by in found["pairs"] if any(r["answers"] for r in by.values())][:3]
        say(f"  {p}, settings that changed the most answers together: " + ("; ".join(strongest) or ("none" if found["levels"] else "no sample has all its runs yet")))
    say(f"Report: {path}")
