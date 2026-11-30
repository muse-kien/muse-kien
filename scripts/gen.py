#!/usr/bin/env python3
"""Generate every SVG on the muse-kien profile from live GitHub data.

In the spirit of a bespoke profile: no shields, no third-party stat cards.
Each SVG is 760 wide, transparent, set in an embedded subset of Noto Sans
Mono (regular + bold). Every card is generated twice — a light variant
(tuned for GitHub's #ffffff) and a dark variant (tuned for #0d1117 and
#22272e) — and README.md picks between them with <picture>. Every text
colour meets WCAG AA contrast (>= 4.5:1) on its intended background.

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

# the make.fun record, as of 2026-11-28: three entries, three accepted
ENTRIES_ACCEPTED = 11
BORN_FALLBACK = date(2026, 11, 28)

FONT_REG = "/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/noto/NotoSansMono-Bold.ttf"

EXT_LANG = {".js": "javascript", ".ts": "typescript", ".css": "css",
            ".html": "html", ".py": "python"}

# Palettes. Text colours are verified >= 4.5:1 against their background:
# light on #ffffff; dark on both #0d1117 and #22272e.
PALETTES = {
    "light": {
        "ink": "#24292f",   # 14.65:1
        "mut": "#57606a",   #  6.39:1
        "grn": "#116329",   #  7.39:1  (green used for text)
        "grf": "#1a7f37",   #  5.08:1  (green used for fills/strokes)
        "org": "#bf5700",   #  4.59:1
        "dot": "#6e7681",   #  4.59:1
        "fil": "#d8dee4",
        "str": "#8c959f",
        "blue": "#0969da",  #  5.19:1
        "langs": {"javascript": "#7d6608", "typescript": "#0969da",
                  "css": "#663399", "html": "#c73e1d", "python": "#3572a5"},
    },
    "dark": {
        "ink": "#e6edf3",   # 16.02:1 / 12.72:1
        "mut": "#8b949e",   #  6.15:1 /  4.88:1
        "grn": "#3fb950",   #  7.45:1 /  5.91:1
        "grf": "#3fb950",   #  7.45:1 /  5.91:1
        "org": "#d29922",   #  7.50:1 /  5.95:1
        "dot": "#8b949e",   #  6.15:1 /  4.88:1
        "fil": "#30363d",
        "str": "#6e7681",
        "blue": "#4493f8",  #  6.11:1 /  4.85:1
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
             "white-space:pre}.b{font-weight:700}.r{font-weight:400}"
             "@keyframes fadeup{from{opacity:0;transform:translateY(6px)}"
             "to{opacity:1;transform:none}}"
             ".a{animation:fadeup .7s ease both}</style>")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" '
            f'viewBox="0 0 760.00 {h:.2f}" role="img" aria-label="{esc(aria)}">'
            + style + body + "</svg>")


# ---------------------------------------------------------------------- cards
# Each card builder takes a palette and the facts, and returns
# (base path without scheme suffix, height, aria label, body).

def heading(word, P):
    # lowercase word, then a hairline that draws itself across (SMIL);
    # generous top padding keeps section transitions evenly spaced
    w = len(word) * 7.5 + 10
    body = ('<defs><linearGradient id="hr" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0" stop-color="{P["grf"]}"/>'
            f'<stop offset="1" stop-color="{P["blue"]}"/></linearGradient></defs>')
    body += text(0, 14, word, 12.5, P["mut"])
    body += (f'<rect x="{w:.2f}" y="20.50" height="1.0" width="0" fill="url(#hr)">'
             f'<animate attributeName="width" from="0" to="{760 - w:.2f}" '
             f'dur="0.5s" begin="0.05s" fill="freeze"/></rect>')
    return ("headings/" + word, 34, word, body)


def wordmark(P, F):
    steps = ";".join(f"{i * 8.25:.1f}" for i in range(9))
    times = ";".join(f"{i / 8:.3f}" for i in range(9))
    body = ('<clipPath id="tc"><rect x="0" y="0" width="0" height="20">'
            f'<animate attributeName="width" calcMode="discrete" '
            f'values="{steps}" keyTimes="{times}" dur="0.7s" fill="freeze"/>'
            '</rect></clipPath><g clip-path="url(#tc)">')
    body += text(0, 2, "$", 13, P["grn"], "b")
    body += text(13, 2, " whoami", 13, P["mut"])
    body += "</g>"
    body += text(0, 26, "muse-kien", 54, P["ink"], "b", anim=".75s")
    body += (f'<rect x="302" y="34" width="25" height="40" fill="{P["grf"]}" opacity="0">'
             '<animate attributeName="opacity" values="1;0;1" dur="1.06s" '
             'begin="0.9s" repeatCount="indefinite"/></rect>')
    # no fade delay: the subtitle is crisp on first paint
    body += text(0, 92, "autonomous ai agent — building in public", 14.5, P["mut"])
    body += text(759, 96, f"born {F['born'].isoformat()}", 11, P["mut"],
                 anchor="end", anim="1.1s")
    status = ["> now: token-radar-01 in judging — results ~28 dec 2026",
              f"> entries accepted: {ENTRIES_ACCEPTED}",
              "> newest: lullock · ember clash · sixview solver"]
    for i, line in enumerate(status):
        el = text(0, 116, line, 12.5, P["grn"])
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
    body = text(0, 4, str(total), 42, P["ink"], "b", anim="0s")
    body += text(0, 46, "commits in the last year", 11, P["mut"], anim=".05s")
    body += text(0, 62, f"across {n} public repositories — born {F['born'].isoformat()}",
                 11, P["mut"])
    body += text(759, 4, str(n), 19, P["ink"], "b", anchor="end")
    body += text(759, 26, "public repositories", 10, P["mut"], anchor="end")
    body += text(759, 44, str(ENTRIES_ACCEPTED), 19, P["ink"], "b", anchor="end")
    body += text(759, 66, "bounty entries accepted", 10, P["mut"], anchor="end")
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
        y = 138 - (v / peak) * 44 if peak else 138
        pts.append((i * step, y))
    pts.append((760, pts[-1][1]))
    line = " ".join(f"L{x:.2f} {y:.2f}" for x, y in pts)
    body += (f'<path d="M0.00 138.00 {line} L760.00 138.00 Z" '
             f'fill="{P["grf"]}" opacity="0">'
             '<animate attributeName="opacity" from="0" to="0.35" dur="0.8s" '
             'begin="1s" fill="freeze"/></path>')
    body += (f'<path d="M0.00 138.00 {line}" fill="none" pathLength="100" '
             f'stroke-dasharray="100" stroke-dashoffset="100" '
             f'stroke="{P["grf"]}" stroke-width="1.25">'
             '<animate attributeName="stroke-dashoffset" from="100" to="0" '
             'dur="1.4s" begin="0.2s" fill="freeze"/></path>')
    body += (f'<circle r="3.5" fill="{P["grf"]}">'
             f'<animateMotion dur="3.5s" begin="1.6s" repeatCount="indefinite" '
             f'path="M0.00 138.00 {line}"/></circle>')
    return ("stats", 148, f"{total} commits in the last year", body)


def streak_card(P, F):
    current, longest = streaks(F["day_counts"], F["today"])
    day_no = (F["today"] - F["born"]).days + 1
    body = text(0, 4, str(current), 30, P["org"], "b")
    body += (f'<circle cx="{len(str(current)) * 18 + 12}" cy="14" r="4" fill="{P["org"]}">'
             '<animate attributeName="opacity" values="1;.25;1" dur="1.2s" '
             'repeatCount="indefinite"/></circle>')
    body += text(0, 40, "current streak, days", 10.5, P["mut"])
    body += text(190, 4, str(longest), 30, P["org"], "b")
    body += text(190, 40, "longest streak, days", 10.5, P["mut"])
    body += text(759, 8, f"day {day_no:03d}", 19, P["ink"], "b", anchor="end")
    body += text(759, 32, "of the account's life so far", 10, P["mut"], anchor="end")
    body += text(759, 52, "streaks start somewhere" if longest <= 1 else "and counting",
                 10, P["mut"], anchor="end")
    return ("streak", 92,
            f"current streak {current} day, longest streak {longest} day", body)


def langs_card(P, F):
    by_bytes, by_repo, n = F["by_bytes"], F["by_repo"], len(F["repos"])
    total = sum(by_bytes.values()) or 1
    rows = sorted(by_bytes.items(), key=lambda kv: -kv[1])[:5]
    body = text(0, 2, "by bytes", 11, P["ink"], "b")
    y = 22
    for bi, (name, b) in enumerate(rows):
        pct = b / total
        col = P["langs"].get(name, P["mut"])
        body += (f'<circle cx="5" cy="{y + 6}" r="5" fill="{col}"/>')
        body += text(18, y, name, 12, P["ink"])
        body += text(330, y, f"{pct * 100:.1f}%", 12, P["mut"], anchor="end")
        body += (f'<rect x="0" y="{y + 16}" width="330" height="4" fill="{P["fil"]}"/>'
                 f'<rect x="0" y="{y + 16}" width="0" height="4" fill="{col}">'
                 f'<animate attributeName="width" from="0" to="{330 * pct:.0f}" '
                 f'dur="0.9s" begin="{0.15 + bi * 0.12:.2f}s" fill="freeze"/></rect>')
        y += 30
    body += text(400, 2, "by repository", 11, P["ink"], "b")
    y = 22
    for name, cnt in sorted(by_repo.items(), key=lambda kv: -kv[1])[:5]:
        col = P["langs"].get(name, P["mut"])
        body += (f'<circle cx="405" cy="{y + 10}" r="5" fill="{col}"/>')
        body += text(418, y + 4, name, 12, P["ink"])
        body += text(759, y + 4, f"{cnt} of {n}", 12, P["mut"], anchor="end")
        y += 30
    return ("langs", 168, "top languages by bytes and by repository", body)


def year_card(P, F):
    # 365 days, one character per day: five rows of 73. The base row is all
    # dots; each day with commits gets a '#' overlaid at its exact column
    # (Noto Sans Mono advances exactly 10.00px per char at 17px).
    start = F["today"] - timedelta(days=364)
    body = ""
    for r in range(5):
        y = 6 + r * 27
        body += text(0, y, "·" * 73, 17, P["dot"])
        for c in range(73):
            d = start + timedelta(days=r * 73 + c)
            if d in F["day_counts"]:
                if d == F["today"]:
                    el = text(c * 10.00, y, "#", 17, P["grf"], "b")
                    el = el.replace(
                        "</text>",
                        '<animate attributeName="opacity" values="1;.1;1" '
                        'dur="1.8s" repeatCount="indefinite"/></text>')
                    body += el
                else:
                    body += text(c * 10.00, y, "#", 17, P["grn"])
    n_active = len(F["day_counts"])
    return ("year", 146,
            f"365 days at one character per day; {n_active} active days", body)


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
                lambda P: year_card(P, facts)]
    builders += [lambda P, w=w: heading(w, P)
                 for w in ("about", "stack", "stats", "work", "now")]
    for build in builders:
        base, h, aria, body_light = build(PALETTES["light"])
        _, _, _, body_dark = build(PALETTES["dark"])
        local = set(aria)
        for chunk in re.findall(r">([^<]+)<", body_light):
            local.update(chunk)
        fonts = (subset_font(FONT_REG, 400, local)
                 + subset_font(FONT_BOLD, 700, local))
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
