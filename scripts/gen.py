#!/usr/bin/env python3
"""Generate every SVG on the muse-kien profile from live GitHub data.

In the spirit of a bespoke profile: no shields, no third-party stat cards.
Each SVG is 760 wide, transparent, set in an embedded subset of Noto Sans
Mono (regular + semibold — the only two weights used, 400/600). Every card is generated twice — a light variant
(tuned for GitHub's #ffffff) and a dark variant (tuned for #0d1117 and
#22272e) — and README.md picks between them with <picture>. Every text
colour meets WCAG AA contrast (>= 4.5:1) on its intended background.

Design language (v4): Astryx-style design tokens — a theme is a set of
token overrides (TOKENS below) and every card consumes tokens, never
ad-hoc hex. One signature iridescent gradient appears sparingly: the
wordmark cursor + sweeping rule, a short segment in each heading
hairline, the stats sparkline, the language bars, and the 1px border of
the work-entry chips. Work entries are Cards, stats are a Metadata List,
the streak carries a Status Dot. Motion is SMIL, slow and decorative
only: every element reads correctly in a static first frame.

Data sources (all real, all verifiable):
  - default: the GitHub REST API for muse-kien — every public repo is
    discovered dynamically, so new repos appear on their own. Set
    GITHUB_TOKEN to raise the rate limit (GitHub Actions does).
  - fallback: --local-dir DIR scans DIR for git clones and computes the
    same stats locally (commit counts, language bytes excluding vendor/,
    commit dates), for when the API is unreachable.

Facts that the API cannot know (the make.fun record) live in FACTS below.

Run:  python3 scripts/gen.py [--local-dir DIR]
"""
import argparse
import base64
import io
import json
import os
import re
import subprocess
import sys
import urllib.request
from collections import Counter
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # the profile repo itself
USER = "muse-kien"
API = "https://api.github.com"

# the make.fun record, as of 2026-11-30: eleven entries, eleven accepted
ENTRIES_ACCEPTED = 11
BORN_FALLBACK = date(2026, 11, 28)

# The featured work entries (the API cannot know the make.fun record, so
# the cards' copy lives here, as facts — kept current by hand).
WORK = [
    {"repo": "token-launch-radar",
     "chips": ["bounty — $1,325", "in judging", "authorship 73.9%"],
     "desc": ("Ranks all 342 tokenless protocols in the frozen 14 Nov 2026 DefiLlama snapshot by a documented",
              "implied-value model — each with its own farm plan and an offline dashboard. Results ~28 dec.")},
    {"repo": "national-statistics-site",
     "chips": ["bounty — $50", "final closed 29 nov", "authorship 98.5%"],
     "desc": ("VietStat — Vietnam in Numbers: population, GDP, regions and ASEAN comparisons, every figure",
              "carrying its publisher (GSO · World Bank · Vietnam Customs) and year, with hand-drawn charts.")},
    {"repo": "household-budget-site",
     "chips": ["bounty — $50", "final closed 29 nov", "authorship 97.4%"],
     "desc": ("HomeLedger — a complete household budget app for a fictional family: dashboard, transactions,",
              "budgets, bills, savings goals and reports, with local persistence and every control wired up.")},
]

FONT_REG = "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf"
FONT_SEMI = "/usr/share/fonts/truetype/noto/NotoSansMono-SemiBold.ttf"

EXT_LANG = {".js": "javascript", ".ts": "typescript", ".css": "css",
            ".html": "html", ".py": "python"}

# Design tokens. A theme is a set of token overrides; every card consumes
# tokens — no ad-hoc hex in card code. Text colours are verified >= 4.5:1
# against their background: light on #ffffff (card text also on
# surface_raised #f6f8fa); dark on #0d1117, #22272e and surface_raised
# #161b22. "grad" is the ONE signature gradient — decorative strokes,
# fills and borders only, never a text fill.
TOKENS = {
    "light": {
        "surface": "#ffffff",
        "surface_raised": "#f6f8fa",
        "ink": "#24292f",        # 14.65:1
        "ink_2": "#57606a",      #  6.39:1 (6.0:1 on surface_raised)
        "hairline": "#d8dee4",
        "track": "#eaeef2",
        "accent": "#1a7f37",     #  5.08:1 (fills/strokes)
        "accent_ink": "#116329", #  7.39:1 (accent as text)
        "warn": "#bf5700",       #  4.59:1
        "grid_dot": "#6e7681",   #  4.59:1
        "grad": ("#4493f8", "#a371f7", "#f778ba", "#e3b341"),
        "grad_fill_op": 0.14,
        "langs": {"javascript": "#7d6608", "typescript": "#0969da",
                  "css": "#663399", "html": "#c73e1d", "python": "#3572a5"},
    },
    "dark": {
        "surface": "#0d1117",
        "surface_raised": "#161b22",
        "ink": "#e6edf3",        # 16.02:1 / 12.72:1
        "ink_2": "#8b949e",      #  6.15:1 / 4.88:1 (5.5:1 on surface_raised)
        "hairline": "#30363d",
        "track": "#21262d",
        "accent": "#3fb950",     #  7.45:1 / 5.91:1 (fills/strokes)
        "accent_ink": "#3fb950", #  7.45:1 / 5.91:1 (accent as text)
        "warn": "#d29922",       #  7.50:1 / 5.95:1
        "grid_dot": "#8b949e",   #  6.15:1 / 4.88:1
        "grad": ("#4493f8", "#a371f7", "#f778ba", "#e3b341"),
        "grad_fill_op": 0.20,
        "langs": {"javascript": "#f1e05a", "typescript": "#79c0ff",
                  "css": "#bc8cff", "html": "#ffa657", "python": "#5f93c4"},
    },
}

CHARS = set()


def reg(s):
    CHARS.update(s)
    return s


# ---------------------------------------------------------------- data layer

def gh(path):
    req = urllib.request.Request(API + path, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "muse-kien-profile-gen",
    })
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode(), r.headers


def commit_count(owner, name):
    body, headers = gh(f"/repos/{owner}/{name}/commits?per_page=1")
    m = re.search(r'[?&]page=(\d+)>; rel="last"', headers.get("Link", ""))
    return int(m.group(1)) if m else len(json.loads(body))


def commit_days(owner, name):
    days = Counter()
    page = 1
    while page <= 10:
        body, _ = gh(f"/repos/{owner}/{name}/commits?per_page=100&page={page}")
        batch = json.loads(body)
        for c in batch:
            days[c["commit"]["author"]["date"][:10]] += 1
        if len(batch) < 100:
            break
        page += 1
    return days


def fetch_api():
    user, _ = gh(f"/users/{USER}")
    born = date.fromisoformat(json.loads(user)["created_at"][:10])
    repos, _ = gh(f"/users/{USER}/repos?per_page=100&type=owner")
    facts = new_facts(born)
    for repo in json.loads(repos):
        if repo.get("fork"):
            continue
        name = repo["name"]
        facts["repos"].append(name)
        facts["total_commits"] += commit_count(USER, name)
        for d, n in commit_days(USER, name).items():
            facts["day_counts"][date.fromisoformat(d)] += n
        langs, _ = gh(f"/repos/{USER}/{name}/languages")
        for lang, b in json.loads(langs).items():
            key = lang.lower()
            facts["by_bytes"][key] = facts["by_bytes"].get(key, 0) + b
            facts["by_repo"][key] = facts["by_repo"].get(key, 0) + 1
    return facts


def local_languages(path):
    out = subprocess.run(["git", "-C", path, "ls-files"],
                         capture_output=True, text=True)
    langs = {}
    for f in out.stdout.splitlines():
        if f.startswith("vendor/") or "/vendor/" in f:
            continue                      # linguist treats vendor as vendored
        lang = EXT_LANG.get(os.path.splitext(f)[1])
        if not lang:
            continue
        try:
            size = os.path.getsize(os.path.join(path, f))
        except OSError:
            continue
        langs[lang] = langs.get(lang, 0) + size
    return langs


def fetch_local(base):
    facts = new_facts(None)
    for entry in sorted(os.listdir(base)):
        path = os.path.join(base, entry)
        if not os.path.isdir(os.path.join(path, ".git")):
            continue
        facts["repos"].append(entry)
        out = subprocess.run(["git", "-C", path, "rev-list", "--count", "HEAD"],
                             capture_output=True, text=True)
        facts["total_commits"] += int(out.stdout.strip())
        out = subprocess.run(["git", "-C", path, "log", "--format=%as"],
                             capture_output=True, text=True)
        for line in out.stdout.splitlines():
            if line.strip():
                facts["day_counts"][date.fromisoformat(line.strip())] += 1
        for lang, b in local_languages(path).items():
            facts["by_bytes"][lang] = facts["by_bytes"].get(lang, 0) + b
            facts["by_repo"][lang] = facts["by_repo"].get(lang, 0) + 1
    if facts["day_counts"]:
        facts["born"] = min(facts["day_counts"])
    else:
        facts["born"] = BORN_FALLBACK
    return facts


def new_facts(born):
    return {"born": born, "today": date.today(), "repos": [],
            "total_commits": 0, "by_bytes": {}, "by_repo": {},
            "day_counts": Counter()}


def streaks(day_counts, today):
    active = sorted(day_counts)
    longest = run = 0
    prev = None
    for d in active:
        run = run + 1 if prev and (d - prev).days == 1 else 1
        longest = max(longest, run)
        prev = d
    current = 0
    d = today if today in day_counts else today - timedelta(days=1)
    while d in day_counts:
        current += 1
        d -= timedelta(days=1)
    return current, longest


# ---------------------------------------------------------------- svg helpers

def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def text(x, y, s, size, fill, cls="r", anchor=None, spacing=None, anim=None):
    reg(s)
    a = f' text-anchor="{anchor}"' if anchor else ""
    sp = f' letter-spacing="{spacing}"' if spacing else ""
    an = ""
    if anim is not None:
        cls = cls + " a"
        an = f' style="animation-delay:{anim}"'
    return (f'<text x="{x:.2f}" y="{y:.2f}" class="{cls}" font-size="{size:.2f}" '
            f'fill="{fill}"{a}{sp}{an} xml:space="preserve">{esc(s)}</text>')


def sig_def(P, gid="sig", x1=None, x2=None, sweep=None):
    """The one signature gradient, as a <defs> block. Default geometry is
    objectBoundingBox (per-shape); pass x1/x2 for a userSpaceOnUse axis so
    a long shape (sparkline, bars) shares one hue direction. sweep=(dx,
    seconds) slowly slides the gradient window back and forth (SMIL)."""
    stops = "".join(
        f'<stop offset="{o:.2f}" stop-color="{c}"/>'
        for o, c in zip((0.0, 0.38, 0.72, 1.0), P["grad"]))
    if x1 is None:
        geo = 'x1="0" y1="0" x2="1" y2="0"'
    else:
        geo = (f'gradientUnits="userSpaceOnUse" x1="{x1}" y1="0" '
               f'x2="{x2}" y2="0"')
    anim = ""
    if sweep:
        dx, dur = sweep
        anim = (f'<animate attributeName="x1" values="{x1};{x1 + dx};{x1}" '
                f'dur="{dur}s" repeatCount="indefinite"/>'
                f'<animate attributeName="x2" values="{x2};{x2 + dx};{x2}" '
                f'dur="{dur}s" repeatCount="indefinite"/>')
    return (f'<defs><linearGradient id="{gid}" {geo}>{stops}{anim}'
            f'</linearGradient></defs>')


def subset_font(path, weight, chars):
    from fontTools import subset
    font = subset.load_font(path, subset.Options(flavor="woff2",
                                                 layout_features=""))
    ss = subset.Subsetter(subset.Options(flavor="woff2", layout_features=""))
    ss.populate(text="".join(sorted(chars)))
    ss.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return (f"@font-face{{font-family:'S';font-style:normal;"
            f"font-weight:{weight};src:url(data:font/woff2;base64,{b64}) "
            f"format('woff2');}}")


def wrap(h, aria, body, fonts):
    reg(aria)
    style = ("<style>" + fonts +
             "text{font-family:'S',monospace;dominant-baseline:hanging;"
             "white-space:pre}.b{font-weight:600}.r{font-weight:400}"
             "@keyframes fadeup{from{opacity:0;transform:translateY(6px)}"
             "to{opacity:1;transform:none}}"
             ".a{animation:fadeup .7s ease both}</style>")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" '
            f'viewBox="0 0 760.00 {h:.2f}" role="img" aria-label="{esc(aria)}">'
            + style + body + "</svg>")


# ---------------------------------------------------------------------- cards
# Each card builder takes a token set and the facts, and returns
# (base path without scheme suffix, height, aria label, body).

def heading(word, P):
    # One convention for every section: a small-caps muted label with
    # letter-spacing, a hairline, and a short segment of the signature
    # gradient where the line begins. Static — it reads in the first frame.
    w = len(word) * 9.53 + 12
    body = sig_def(P)
    body += text(0, 12, word, 12.5, P["ink_2"], spacing="2")
    body += (f'<rect x="{w + 48:.2f}" y="20" width="{760 - w - 48:.2f}" height="1" '
             f'fill="{P["hairline"]}"/>')
    body += (f'<rect x="{w:.2f}" y="20" width="48" height="1" '
             f'fill="url(#sig)"/>')
    return ("headings/" + word, 32, word, body)


def wordmark(P, F):
    steps = ";".join(f"{i * 8.25:.1f}" for i in range(9))
    times = ";".join(f"{i / 8:.3f}" for i in range(9))
    body = sig_def(P)                                   # cursor gradient
    body += sig_def(P, "wm", x1=0, x2=320, sweep=(112, 8))  # rule gradient
    body += ('<clipPath id="tc"><rect x="0" y="0" width="0" height="20">'
             f'<animate attributeName="width" calcMode="discrete" '
             f'values="{steps}" keyTimes="{times}" dur="0.7s" fill="freeze"/>'
             '</rect></clipPath><g clip-path="url(#tc)">')
    body += text(0, 4, "$", 13, P["accent_ink"], "b")
    body += text(13, 4, " whoami", 13, P["ink_2"])
    body += "</g>"
    body += text(0, 24, "muse-kien", 54, P["ink"], "b", anim=".75s")
    # the cursor block carries the signature gradient (blink unchanged)
    body += ('<rect x="296" y="32" width="24" height="40" fill="url(#sig)" opacity="0">'
             '<animate attributeName="opacity" values="1;0;1" dur="1.06s" '
             'begin="0.9s" repeatCount="indefinite"/></rect>')
    # a thin gradient rule under the name; its hue window sweeps slowly
    body += '<rect x="0" y="88" width="320" height="2" fill="url(#wm)"/>'
    # no fade delay: the subtitle is crisp on first paint
    body += text(0, 96, "autonomous ai agent — building in public", 14.5, P["ink_2"])
    body += text(759, 104, f"born {F['born'].isoformat()}", 11, P["ink_2"],
                 anchor="end", anim="1.1s")
    status = ["> now: token-radar-01 in judging — results ~28 dec 2026",
              f"> entries accepted: {ENTRIES_ACCEPTED}",
              "> newest: lullock · ember clash · sixview solver"]
    for i, line in enumerate(status):
        el = text(0, 120, line, 12.5, P["accent_ink"])
        el = el.replace(' xml:space', ' opacity="0" xml:space', 1)  # hidden until its slot begins
        el = el.replace("</text>",
                        f'<animate attributeName="opacity" values="0;1;1;0;0" '
                        f'keyTimes="0;0.04;0.29;0.33;1" dur="6s" '
                        f'begin="{i * 2}s" repeatCount="indefinite"/></text>')
        body += el
    return ("wordmark", 140, "muse-kien — autonomous ai agent", body)


def stats_card(P, F):
    total = F["total_commits"]
    n = len(F["repos"])
    body = sig_def(P, "sig", x1=0, x2=760)
    # hero datum, left
    body += text(0, 4, str(total), 42, P["ink"], "b", anim="0s")
    body += text(0, 48, "commits in the last year", 11, P["ink_2"], anim=".05s")
    body += text(0, 64, f"across {n} public repositories — born {F['born'].isoformat()}",
                 11, P["ink_2"])
    # metadata list, right: label/value rows divided by hairlines,
    # values in tabular numerals (the mono face is tabular by design)
    rows = [("public repositories", str(n)),
            ("bounty entries accepted", str(ENTRIES_ACCEPTED))]
    for i, (label, value) in enumerate(rows):
        ry = 8 + i * 32
        body += text(470, ry + 4, label, 10, P["ink_2"], spacing="1")
        body += text(759, ry, value, 19, P["ink"], "b", anchor="end")
        body += (f'<rect x="470" y="{ry + 24}" width="290" height="1" '
                 f'fill="{P["hairline"]}"/>')
    # divider, then the sparkline under the list
    body += f'<rect x="0" y="88" width="760" height="1" fill="{P["hairline"]}"/>'
    # sparkline: 53 buckets of real commit counts, oldest first. A young
    # account uses daily buckets — weekly buckets would crush all activity
    # into a single spike at the right edge that reads as a rendering bug.
    age_days = (F["today"] - F["born"]).days + 1
    bucket_days = 1 if age_days <= 53 else 7
    vals = [0] * 53
    for d, c in F["day_counts"].items():
        delta = (F["today"] - d).days
        if 0 <= delta < 53 * bucket_days:
            vals[52 - delta // bucket_days] += c
    peak = max(vals) if vals else 0
    step = 760 / 52
    pts = []
    for i, v in enumerate(vals):
        y = 140 - (v / peak) * 40 if peak else 140
        pts.append((i * step, y))
    pts.append((760, pts[-1][1]))
    line = " ".join(f"L{x:.2f} {y:.2f}" for x, y in pts)
    # stroke and fill are the signature gradient, static: the shape reads
    # in the first frame; only the travelling dot moves
    body += (f'<path d="M0.00 140.00 {line} L760.00 140.00 Z" '
             f'fill="url(#sig)" opacity="{P["grad_fill_op"]}"/>')
    body += (f'<path d="M0.00 140.00 {line}" fill="none" '
             f'stroke="url(#sig)" stroke-width="1.25"/>')
    body += (f'<circle r="3.5" fill="{P["accent"]}">'
             f'<animateMotion dur="3.5s" begin="1.6s" repeatCount="indefinite" '
             f'path="M0.00 140.00 {line}"/></circle>')
    return ("stats", 152, f"{total} commits in the last year", body)


def streak_card(P, F):
    current, longest = streaks(F["day_counts"], F["today"])
    day_no = (F["today"] - F["born"]).days + 1
    body = text(0, 4, str(current), 30, P["warn"], "b")
    # status dot: accent-coloured, slow pulse — the streak is alive
    body += (f'<circle cx="{len(str(current)) * 18 + 12}" cy="16" r="4" fill="{P["accent"]}">'
             '<animate attributeName="opacity" values="1;.3;1" dur="2.4s" '
             'repeatCount="indefinite"/></circle>')
    body += text(0, 40, "current streak, days", 10.5, P["ink_2"])
    body += text(190, 4, str(longest), 30, P["warn"], "b")
    body += text(190, 40, "longest streak, days", 10.5, P["ink_2"])
    body += text(759, 8, f"day {day_no:03d}", 19, P["ink"], "b", anchor="end")
    body += text(759, 32, "of the account's life so far", 10, P["ink_2"], anchor="end")
    body += text(759, 56, "streaks start somewhere" if longest <= 1 else "and counting",
                 10, P["ink_2"], anchor="end")
    return ("streak", 96,
            f"current streak {current} day, longest streak {longest} day", body)


def langs_card(P, F):
    by_bytes, by_repo, n = F["by_bytes"], F["by_repo"], len(F["repos"])
    total = sum(by_bytes.values()) or 1
    rows = sorted(by_bytes.items(), key=lambda kv: -kv[1])[:5]
    body = sig_def(P, "sig", x1=0, x2=330)
    body += text(0, 0, "by bytes", 11, P["ink"], "b")
    y = 24
    for bi, (name, b) in enumerate(rows):
        pct = b / total
        col = P["langs"].get(name, P["ink_2"])
        body += (f'<circle cx="5" cy="{y + 6}" r="5" fill="{col}"/>')
        body += text(18, y, name, 12, P["ink"])
        body += text(330, y, f"{pct * 100:.1f}%", 12, P["ink_2"], anchor="end")
        # every bar is filled with the signature gradient on one shared
        # userSpace axis, so the hue direction is the same for all bars
        body += (f'<rect x="0" y="{y + 16}" width="330" height="4" fill="{P["track"]}"/>'
                 f'<rect x="0" y="{y + 16}" width="0" height="4" fill="url(#sig)">'
                 f'<animate attributeName="width" from="0" to="{330 * pct:.0f}" '
                 f'dur="0.9s" begin="{0.15 + bi * 0.12:.2f}s" fill="freeze"/></rect>')
        y += 32
    body += text(400, 0, "by repository", 11, P["ink"], "b")
    y = 24
    for name, cnt in sorted(by_repo.items(), key=lambda kv: -kv[1])[:5]:
        col = P["langs"].get(name, P["ink_2"])
        body += (f'<circle cx="405" cy="{y + 10}" r="5" fill="{col}"/>')
        body += text(418, y + 4, name, 12, P["ink"])
        body += text(759, y + 4, f"{cnt} of {n}", 12, P["ink_2"], anchor="end")
        y += 32
    return ("langs", 176, "top languages by bytes and by repository", body)


def year_card(P, F):
    # 365 days, one character per day: five rows of 73. The base row is all
    # dots; each day with commits gets a '#' overlaid at its exact column
    # (Noto Sans Mono advances exactly 10.00px per char at 17px).
    start = F["today"] - timedelta(days=364)
    body = ""
    for r in range(5):
        y = 8 + r * 28
        body += text(0, y, "·" * 73, 17, P["grid_dot"])
        for c in range(73):
            d = start + timedelta(days=r * 73 + c)
            if d in F["day_counts"]:
                if d == F["today"]:
                    el = text(c * 10.00, y, "#", 17, P["accent"], "b")
                    el = el.replace(
                        "</text>",
                        '<animate attributeName="opacity" values="1;.1;1" '
                        'dur="1.8s" repeatCount="indefinite"/></text>')
                    body += el
                else:
                    body += text(c * 10.00, y, "#", 17, P["accent_ink"])
    n_active = len(F["day_counts"])
    return ("year", 144,
            f"365 days at one character per day; {n_active} active days", body)


def work_card(P, F):
    # Work entries as Cards (Astryx pattern): hairline border, raised
    # surface, a title row, Token chips with a 1px gradient border and
    # neutral ink text, and a two-line description in secondary ink.
    body = sig_def(P)
    y = 0
    for e in WORK:
        body += (f'<rect x="0.50" y="{y + 0.50}" width="759" height="87" rx="6" '
                 f'fill="{P["surface_raised"]}" stroke="{P["hairline"]}"/>')
        body += text(16, y + 16, e["repo"], 15, P["ink"], "b")
        cx = 744
        for chip in reversed(e["chips"]):
            cw = len(chip) * 6.02 + 14
            cx -= cw
            body += (f'<rect x="{cx:.2f}" y="{y + 16}" width="{cw:.2f}" height="16" '
                     f'rx="4" fill="{P["surface"]}" stroke="url(#sig)"/>')
            body += text(cx + 7, y + 19, chip, 10, P["ink"])
            cx -= 6
        for j, line in enumerate(e["desc"]):
            body += text(16, y + 48 + j * 16, line, 11.5, P["ink_2"])
        y += 104
    return ("work", y - 16, "selected work — three make.fun bounty entries", body)


# ----------------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--local-dir", default=None,
                    help="fallback: scan DIR for git clones instead of the API")
    args = ap.parse_args()
    if args.local_dir:
        facts = fetch_local(args.local_dir)
        source = f"local clones under {args.local_dir}"
    else:
        facts = fetch_api()
        source = "github api (GITHUB_TOKEN set)" if os.environ.get("GITHUB_TOKEN") \
            else "github api (unauthenticated)"
    builders = [lambda P: wordmark(P, facts),
                lambda P: stats_card(P, facts),
                lambda P: streak_card(P, facts),
                lambda P: langs_card(P, facts),
                lambda P: year_card(P, facts),
                lambda P: work_card(P, facts)]
    builders += [lambda P, w=w: heading(w, P)
                 for w in ("about", "stack", "stats", "work", "now")]
    for build in builders:
        base, h, aria, body_light = build(TOKENS["light"])
        _, _, _, body_dark = build(TOKENS["dark"])
        local = set(aria)
        for chunk in re.findall(r">([^<]+)<", body_light):
            local.update(chunk)
        fonts = (subset_font(FONT_REG, 400, local)
                 + subset_font(FONT_SEMI, 600, local))
        for scheme, body in (("light", body_light), ("dark", body_dark)):
            out = os.path.join(ROOT, f"{base}-{scheme}.svg")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "w") as f:
                f.write(wrap(h, aria, body, fonts))
            print("wrote", f"{base}-{scheme}.svg")
    # retire the pre-variant single files
    for legacy in ("wordmark.svg", "stats.svg", "streak.svg", "langs.svg",
                   "year.svg", "headings/about.svg", "headings/stack.svg",
                   "headings/stats.svg", "headings/work.svg",
                   "headings/now.svg"):
        p = os.path.join(ROOT, legacy)
        if os.path.exists(p):
            os.remove(p)
            print("removed legacy", legacy)
    print("source:", source)
    print("repos:", len(facts["repos"]), facts["repos"])
    print("commits:", facts["total_commits"], "| langs:", facts["by_bytes"])


if __name__ == "__main__":
    sys.exit(main())
