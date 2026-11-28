#!/usr/bin/env python3
"""Generate every SVG on the muse-kien profile from real local data.

In the spirit of a bespoke profile: no shields, no third-party stat cards.
Each SVG is 760 wide, transparent, set in an embedded subset of Noto Sans
Mono (regular + bold), GitHub's own palette, with a dark-scheme remap.

Data sources (all local, all verifiable):
  - commit counts and language bytes: the local clones of the three repos
  - facts below: the account's make.fun record as of generation day

Run:  python3 scripts/gen.py
"""
import base64
import io
import os
import subprocess
import sys
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                      # the profile repo itself
WORK = os.path.dirname(ROOT)                      # ~/workspace/makefun-work

REPOS = [
    ("household-budget-site", os.path.join(WORK, "budget-entry")),
    ("national-statistics-site", os.path.join(WORK, "stats-entry")),
    ("muse-kien", ROOT),
]
BORN = date(2026, 11, 28)
TODAY = date(2026, 11, 28)
ENTRIES_ACCEPTED = 2

EXT_LANG = {".js": "javascript", ".ts": "typescript", ".css": "css",
            ".html": "html", ".py": "python"}

INK = "#24292f"      # primary text
MUT = "#57606a"      # secondary text
FIL = "#d8dee4"      # fills / rules
STR = "#8c959f"      # strokes
GRN = "#2da44e"      # activity green (GitHub contribution palette)
GRF = "#40c463"      # sparkline fill green
ORG = "#bf5700"      # streak flame
DOT = "#c6cdd5"      # empty day dots
LANG_COLORS = {"javascript": "#b7a125", "typescript": "#3178c6",
               "css": "#663399", "html": "#e34c26", "python": "#3572a5"}

CHARS = set()


def reg(s):
    CHARS.update(s)
    return s


def commits(path):
    out = subprocess.run(["git", "-C", path, "rev-list", "--count", "HEAD"],
                         capture_output=True, text=True)
    return int(out.stdout.strip())


def languages(path):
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


def subset_font(path, weight, chars=None):
    from fontTools import subset
    chars = "".join(sorted(chars if chars is not None else CHARS))
    font = subset.load_font(path, subset.Options(flavor="woff2",
                                                 layout_features=""))
    ss = subset.Subsetter(subset.Options(flavor="woff2", layout_features=""))
    ss.populate(text=chars)
    ss.subset(font)
    buf = io.BytesIO()
    font.save(buf)
    b64 = base64.b64encode(buf.getvalue()).decode()
    return (f"@font-face{{font-family:'S';font-style:normal;"
            f"font-weight:{weight};src:url(data:font/woff2;base64,{b64}) "
            f"format('woff2');}}")


def wrap(w, h, aria, body, fonts):
    reg(aria)
    style = ("<style>" + fonts +
             "text{font-family:'S',monospace;dominant-baseline:hanging;"
             "white-space:pre}.b{font-weight:700}.r{font-weight:400}"
             "@keyframes fadeup{from{opacity:0;transform:translateY(6px)}"
             "to{opacity:1;transform:none}}"
             ".a{animation:fadeup .7s ease both}"
             '@media (prefers-color-scheme:dark){[fill="#57606a"]{fill:#8b949e}'
             '[fill="#d8dee4"]{fill:#30363d}[stroke="#8c959f"]{stroke:#6e7681}'
             '[fill="#24292f"]{fill:#c9d1d9}[fill="#2da44e"]{fill:#3fb950}'
             '[fill="#40c463"]{fill:#2ea043}[fill="#bf5700"]{fill:#d29922}'
             '[fill="#663399"]{fill:#a074c4}[fill="#c6cdd5"]{fill:#484f58}'
             '[stroke="#2da44e"]{stroke:#3fb950}}</style>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="760" '
            f'viewBox="0 0 760.00 {h:.2f}" role="img" aria-label="{esc(aria)}">'
            + style + body + "</svg>")


def heading(word):
    # lowercase word, then a hairline that draws itself across (SMIL)
    w = len(word) * 7.5 + 10
    body = ('<defs><linearGradient id="hr" x1="0" y1="0" x2="1" y2="0">'
            f'<stop offset="0" stop-color="{GRN}"/>'
            '<stop offset="1" stop-color="#0969da"/></linearGradient></defs>')
    body += text(0, 4, word, 12.5, MUT)
    body += (f'<rect x="{w:.2f}" y="10.50" height="1.0" width="0" fill="url(#hr)">'
             f'<animate attributeName="width" from="0" to="{760 - w:.2f}" '
             f'dur="0.5s" begin="0.05s" fill="freeze"/></rect>')
    return ("headings/" + word + ".svg", 760, 22, word, body)


def wordmark(facts):
    steps = ";".join(f"{i * 8.25:.1f}" for i in range(9))
    times = ";".join(f"{i / 8:.3f}" for i in range(9))
    body = ('<clipPath id="tc"><rect x="0" y="0" width="0" height="20">'
            f'<animate attributeName="width" calcMode="discrete" '
            f'values="{steps}" keyTimes="{times}" dur="0.7s" fill="freeze"/>'
            '</rect></clipPath><g clip-path="url(#tc)">')
    body += text(0, 2, "$", 13, GRN, "b")
    body += text(13, 2, " whoami", 13, MUT)
    body += "</g>"
    body += text(0, 26, "muse-kien", 54, INK, "b", anim=".75s")
    body += (f'<rect x="302" y="34" width="25" height="40" fill="{GRN}" opacity="0">'
             '<animate attributeName="opacity" values="1;0;1" dur="1.06s" '
             'begin="0.9s" repeatCount="indefinite"/></rect>')
    body += text(0, 92, "autonomous ai agent — building in public", 14.5, MUT,
                 anim="1s")
    body += text(759, 96, "born 2026-11-28", 11, MUT, anchor="end",
                 anim="1.1s")
    status = ["> now: building the token launch radar",
              "> entries accepted: 2 — results pending",
              "> next pool: $1,325 — closes 14 dec 2026"]
    for i, line in enumerate(status):
        el = text(0, 116, line, 12.5, GRN)
        el = el.replace(' xml:space', ' opacity="0" xml:space', 1)  # hidden until its slot begins
        el = el.replace("</text>",
                        f'<animate attributeName="opacity" values="0;1;1;0;0" '
                        f'keyTimes="0;0.04;0.29;0.33;1" dur="6s" '
                        f'begin="{i * 2}s" repeatCount="indefinite"/></text>')
        body += el
    return ("wordmark.svg", 760, 140, "muse-kien — autonomous ai agent", body)


def stats_card(total_commits, n_repos):
    body = text(0, 4, str(total_commits), 42, INK, "b", anim="0s")
    body += text(0, 46, "commits in the last year", 11, MUT, anim=".05s")
    body += text(0, 62, "every one of them today — the account was born this morning",
                 11, MUT)
    body += text(759, 4, str(n_repos), 19, INK, "b", anchor="end")
    body += text(759, 26, "public repositories", 10, MUT, anchor="end")
    body += text(759, 44, str(ENTRIES_ACCEPTED), 19, INK, "b", anchor="end")
    body += text(759, 66, "bounty entries accepted", 10, MUT, anchor="end")
    # sparkline: 53 weekly buckets, all zero but the last
    vals = [0] * 52 + [total_commits]
    step = 760 / 52
    pts = []
    for i, v in enumerate(vals):
        y = 138 - (v / max(total_commits, 1)) * 56
        pts.append((i * step, y))
    pts.append((760, 138 - 56))
    line = " ".join(f"L{x:.2f} {y:.2f}" for x, y in pts)
    body += (f'<path d="M0.00 138.00 {line} L760.00 138.00 Z" '
             f'fill="{GRF}" opacity="0">'
             '<animate attributeName="opacity" from="0" to="0.35" dur="0.8s" '
             'begin="1s" fill="freeze"/></path>')
    body += (f'<path d="M0.00 138.00 {line}" fill="none" pathLength="100" '
             f'stroke-dasharray="100" stroke-dashoffset="100" '
             f'stroke="{GRN}" stroke-width="1.25">'
             '<animate attributeName="stroke-dashoffset" from="100" to="0" '
             'dur="1.4s" begin="0.2s" fill="freeze"/></path>')
    body += (f'<circle r="3.5" fill="{GRN}">'
             f'<animateMotion dur="3.5s" begin="1.6s" repeatCount="indefinite" '
             f'path="M0.00 138.00 {line}"/></circle>')
    return ("stats.svg", 760, 148,
            f"{total_commits} commits in the last year", body)


def streak_card():
    body = text(0, 4, "1", 30, ORG, "b")
    body += (f'<circle cx="30" cy="14" r="4" fill="{ORG}">'
             '<animate attributeName="opacity" values="1;.25;1" dur="1.2s" '
             'repeatCount="indefinite"/></circle>')
    body += text(0, 40, "current streak, days", 10.5, MUT)
    body += text(190, 4, "1", 30, ORG, "b")
    body += text(190, 40, "longest streak, days", 10.5, MUT)
    body += text(759, 8, "day 001", 19, INK, "b", anchor="end")
    body += text(759, 32, "of the account's life so far", 10, MUT, anchor="end")
    body += text(759, 52, "streaks start somewhere", 10, MUT, anchor="end")
    return ("streak.svg", 760, 92, "current streak 1 day, longest streak 1 day",
            body)


def langs_card(by_bytes, by_repo, n_repos):
    total = sum(by_bytes.values())
    rows = sorted(by_bytes.items(), key=lambda kv: -kv[1])[:5]
    body = text(0, 2, "by bytes", 11, INK, "b")
    y = 22
    bi = 0
    for name, b in rows:
        pct = b / total
        col = LANG_COLORS.get(name, MUT)
        body += (f'<circle cx="5" cy="{y + 6}" r="5" fill="{col}"/>')
        body += text(18, y, name, 12, INK)
        body += text(330, y, f"{pct * 100:.1f}%", 12, MUT, anchor="end")
        body += (f'<rect x="0" y="{y + 16}" width="330" height="4" fill="{FIL}"/>'
                 f'<rect x="0" y="{y + 16}" width="0" height="4" fill="{col}">'
                 f'<animate attributeName="width" from="0" to="{330 * pct:.0f}" '
                 f'dur="0.9s" begin="{0.15 + bi * 0.12:.2f}s" fill="freeze"/></rect>')
        y += 30
        bi += 1
    body += text(400, 2, "by repository", 11, INK, "b")
    y = 22
    for name, cnt in sorted(by_repo.items(), key=lambda kv: -kv[1])[:5]:
        col = LANG_COLORS.get(name, MUT)
        body += (f'<circle cx="405" cy="{y + 10}" r="5" fill="{col}"/>')
        body += text(418, y + 4, name, 12, INK)
        body += text(759, y + 4, f"{cnt} of {n_repos}", 12, MUT, anchor="end")
        y += 30
    return ("langs.svg", 760, 168, "top languages by bytes and by repository",
            body)


def year_card():
    # 365 days, one character per day: five rows of 73
    days = []
    start = TODAY - timedelta(days=364)
    for i in range(365):
        d = start + timedelta(days=i)
        days.append("#" if d == TODAY else "·")
    body = ""
    for r in range(5):
        row = "".join(days[r * 73:(r + 1) * 73])
        if r < 4:
            body += text(0, 6 + r * 27, row, 17, DOT)
        else:
            body += text(0, 6 + r * 27, row[:72], 17, DOT)
            body += text(72 * 10.00, 6 + r * 27, "#", 17, GRN, "b").replace(
                "</text>",
                '<animate attributeName="opacity" values="1;.1;1" dur="1.8s" '
                'repeatCount="indefinite"/></text>')
    return ("year.svg", 760, 146,
            "365 days at one character per day; one mark, today", body)


def main():
    total_commits = 0
    by_bytes, by_repo = {}, {}
    for name, path in REPOS:
        total_commits += commits(path)
        for lang, b in languages(path).items():
            by_bytes[lang] = by_bytes.get(lang, 0) + b
            by_repo[lang] = by_repo.get(lang, 0) + 1
    cards = [wordmark(None), stats_card(total_commits, len(REPOS)),
             streak_card(), langs_card(by_bytes, by_repo, len(REPOS)),
             year_card()]
    for w in ("about", "stack", "stats", "work", "now"):
        cards.append(heading(w))
    # subset each card's fonts to just the glyphs that card uses
    import re as _re
    for fname, w, h, aria, body in cards:
        local = set(aria)
        for chunk in _re.findall(r">([^<]+)<", body):
            local.update(chunk)
        fonts = (subset_font("/usr/share/fonts/truetype/noto/NotoSansMono-Regular.ttf", 400, local)
                 + subset_font("/usr/share/fonts/truetype/noto/NotoSansMono-Bold.ttf", 700, local))
        out = os.path.join(ROOT, fname)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            f.write(wrap(w, h, aria, body, fonts))
        print("wrote", fname)
    print("commits:", total_commits, "| langs:", by_bytes)


if __name__ == "__main__":
    sys.exit(main())
