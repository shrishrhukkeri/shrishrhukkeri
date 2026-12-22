#!/usr/bin/env python3
"""Generate dark obsidian-neon GitHub stats and top-languages SVG cards."""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import date, datetime, timedelta, timezone
from html import escape

GRAPHQL_URL = "https://api.github.com/graphql"
USERNAME = os.environ.get("GITHUB_ACTOR_LOGIN", "shrishrhukkeri")
TOKEN = os.environ.get("GITHUB_TOKEN", "")
OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")


def graphql(query: str, variables: dict | None = None) -> dict:
    payload = json.dumps({"query": query, "variables": variables or {}}).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "shrishrhukkeri-profile-stats",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(GRAPHQL_URL, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if "errors" in data:
        raise RuntimeError(f"GraphQL error: {data['errors']}")
    return data["data"]


def fetch_profile_metrics(username: str) -> dict:
    base_query = """
    query($login: String!) {
      user(login: $login) {
        createdAt
        repositories(privacy: PUBLIC, isFork: false, first: 100) {
          totalCount
          nodes {
            name
            stargazerCount
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name color }
              }
            }
          }
        }
      }
    }
    """
    base = graphql(base_query, {"login": username})["user"]
    created_year = datetime.fromisoformat(base["createdAt"].replace("Z", "+00:00")).year
    now = datetime.now(timezone.utc)

    calendar_query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
          contributionCalendar {
            totalContributions
            weeks {
              contributionDays {
                date
                contributionCount
              }
            }
          }
        }
      }
    }
    """

    days_map: dict[str, int] = {}
    total_contributions = 0

    for year in range(created_year, now.year + 1):
        start_dt = datetime(year, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        end_dt = min(datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc), now)
        if start_dt > now:
            break
        res = graphql(
            calendar_query,
            {
                "login": username,
                "from": start_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "to": end_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            },
        )
        cal = res["user"]["contributionsCollection"]["contributionCalendar"]
        total_contributions += cal["totalContributions"]
        for week in cal["weeks"]:
            for day in week["contributionDays"]:
                days_map[day["date"]] = day["contributionCount"]

    # Calculate current & longest streaks over sorted dates
    today = now.date()
    sorted_dates = sorted(days_map.keys())
    longest_streak = 0
    longest_start = None
    longest_end = None
    run_len = 0
    run_start = None
    prev_d = None

    for ds in sorted_dates:
        d = date.fromisoformat(ds)
        if d > today:
            continue
        cnt = days_map[ds]
        if cnt > 0:
            if prev_d is not None and (d - prev_d).days == 1 and run_len > 0:
                run_len += 1
            else:
                run_len = 1
                run_start = d
            if run_len >= longest_streak:
                longest_streak = run_len
                longest_start = run_start
                longest_end = d
        else:
            run_len = 0
            run_start = None
        prev_d = d

    # Current streak: allow today to be 0 if yesterday had contributions
    cur_streak = 0
    cursor = today
    if days_map.get(cursor.isoformat(), 0) == 0:
        cursor = today - timedelta(days=1)
    while days_map.get(cursor.isoformat(), 0) > 0:
        cur_streak += 1
        cursor -= timedelta(days=1)

    cur_start = (cursor + timedelta(days=1)) if cur_streak > 0 else today

    # Aggregate public languages and stars
    repos = base["repositories"]["nodes"]
    public_repo_count = base["repositories"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repos)
    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}

    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#38BDF8"
            lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]
            lang_colors[name] = color

    return {
        "created_at": datetime.fromisoformat(base["createdAt"].replace("Z", "+00:00")),
        "today": today,
        "total_contributions": total_contributions,
        "current_streak": cur_streak,
        "current_start": cur_start,
        "longest_streak": longest_streak,
        "longest_start": longest_start or today,
        "longest_end": longest_end or today,
        "public_repos": public_repo_count,
        "total_stars": total_stars,
        "lang_sizes": lang_sizes,
        "lang_colors": lang_colors,
        "updated_utc": now.strftime("%Y-%m-%d %H:%M UTC"),
    }


def fmt_date(d: date) -> str:
    return d.strftime("%b %-d, %Y")


def render_streak_svg(m: dict) -> str:
    created_label = m["created_at"].strftime("%b %Y")
    total_str = f"{m['total_contributions']:,}"
    cur_str = str(m["current_streak"])
    long_str = str(m["longest_streak"])
    cur_range = fmt_date(m["today"]) if m["current_streak"] <= 1 else f"{fmt_date(m['current_start'])} - {fmt_date(m['today'])}"
    long_range = f"{fmt_date(m['longest_start'])} - {fmt_date(m['longest_end'])}"
    repo_line = f"{m['public_repos']} Public Repos · {m['total_stars']}★"

    return f'''<svg width="580" height="215" viewBox="0 0 580 215" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="GitHub Contributions and Streak">
  <defs>
    <linearGradient id="cardBg" x1="0" y1="0" x2="580" y2="215" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#06090F"/>
      <stop offset="100%" stop-color="#0B1322"/>
    </linearGradient>
    <linearGradient id="topAccent" x1="0" y1="0" x2="580" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#00F5A0" stop-opacity="0"/>
      <stop offset="30%" stop-color="#00F5A0"/>
      <stop offset="70%" stop-color="#00D9F5"/>
      <stop offset="100%" stop-color="#00D9F5" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="ringGrad" x1="0" y1="-44" x2="0" y2="44" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#00F5A0"/>
      <stop offset="100%" stop-color="#00D9F5"/>
    </linearGradient>
    <filter id="neonGlow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.5" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>
  <style>
    .sans {{ font-family: 'Inter', 'SF Pro Display', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'SFMono-Regular', ui-monospace, monospace; }}
    .flame {{ animation: flicker 2.2s ease-in-out infinite; }}
    @keyframes flicker {{
      0%, 100% {{ opacity: 0.75; transform: scale(1); }}
      50% {{ opacity: 1; transform: scale(1.06); }}
    }}
  </style>

  <rect x="1.5" y="1.5" width="577" height="212" rx="14" fill="url(#cardBg)" stroke="#1E293B" stroke-width="1.5"/>
  <rect x="2" y="2" width="576" height="2" rx="1" fill="url(#topAccent)"/>

  <!-- Header label -->
  <circle cx="22" cy="21" r="3.2" fill="#00F5A0"/>
  <text x="32" y="25" fill="#94A3B8" font-size="10.5" font-weight="600" letter-spacing="1.1" class="mono">CONTRIBUTION TELEMETRY // @{escape(USERNAME)}</text>

  <!-- Vertical Dividers -->
  <line x1="193" y1="48" x2="193" y2="188" stroke="#1E293B" stroke-width="1.2"/>
  <line x1="387" y1="48" x2="387" y2="188" stroke="#1E293B" stroke-width="1.2"/>

  <!-- Column 1: Total Contributions -->
  <g transform="translate(97, 0)">
    <text x="0" y="96" text-anchor="middle" fill="#00F5A0" font-size="34" font-weight="800" class="sans">{total_str}</text>
    <text x="0" y="126" text-anchor="middle" fill="#E2E8F0" font-size="12.5" font-weight="600" class="sans">Total Contributions</text>
    <text x="0" y="148" text-anchor="middle" fill="#94A3B8" font-size="10.5" class="mono">{created_label} - Present</text>
    <rect x="-66" y="164" width="132" height="20" rx="10" fill="#0B192C" stroke="#1E3A5F"/>
    <text x="0" y="177.5" text-anchor="middle" fill="#7DD3FC" font-size="9.5" font-weight="600" class="mono">{escape(repo_line)}</text>
  </g>

  <!-- Column 2: Current Streak Ring -->
  <g transform="translate(290, 96)">
    <circle cx="0" cy="0" r="40" stroke="#112238" stroke-width="5"/>
    <circle cx="0" cy="0" r="40" stroke="url(#ringGrad)" stroke-width="5" stroke-linecap="round" stroke-dasharray="232 252" transform="rotate(-74)" filter="url(#neonGlow)"/>
    <g transform="translate(0, -40)" class="flame">
      <circle cx="0" cy="0" r="10" fill="#06090F"/>
      <path d="M 0 -8 C 4 -3, 5.5 0.5, 4 4 C 3 6.5, 1.5 7.5, 0 7.5 C -2 7.5, -4 6, -4.5 3.5 C -5 1, -3 -2, -2 -3.5 C -1.5 -1.5, -0.5 -1, 0 -8 Z" fill="#00F5A0" filter="url(#neonGlow)"/>
    </g>
    <text x="0" y="10" text-anchor="middle" fill="#00D9F5" font-size="28" font-weight="800" class="sans">{cur_str}</text>
  </g>
  <text x="290" y="160" text-anchor="middle" fill="#00D9F5" font-size="13" font-weight="700" class="sans">Current Streak</text>
  <text x="290" y="180" text-anchor="middle" fill="#94A3B8" font-size="10.5" class="mono">{escape(cur_range)}</text>

  <!-- Column 3: Longest Streak -->
  <g transform="translate(483, 0)">
    <text x="0" y="96" text-anchor="middle" fill="#00F5A0" font-size="34" font-weight="800" class="sans">{long_str}</text>
    <text x="0" y="126" text-anchor="middle" fill="#E2E8F0" font-size="12.5" font-weight="600" class="sans">Longest Streak</text>
    <text x="0" y="148" text-anchor="middle" fill="#94A3B8" font-size="10" class="mono">{escape(long_range)}</text>
    <rect x="-56" y="164" width="112" height="20" rx="10" fill="#071B1E" stroke="#00F5A0" stroke-opacity="0.35"/>
    <text x="0" y="177.5" text-anchor="middle" fill="#00F5A0" font-size="9.5" font-weight="600" class="mono">AUTO-SYNCED</text>
  </g>
</svg>
'''


def render_languages_svg(m: dict) -> str:
    sizes: dict[str, int] = m["lang_sizes"]
    colors: dict[str, str] = m["lang_colors"]
    total_bytes = sum(sizes.values()) or 1
    top = sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:6]

    # Normalize bar widths across 528px
    bar_w = 528.0
    bar_x = 26.0
    segments = []
    cur_x = bar_x
    shown_bytes = sum(sz for _, sz in top) or 1

    for idx, (lang, sz) in enumerate(top):
        w = (sz / shown_bytes) * bar_w
        if idx == len(top) - 1:
            w = max(0.0, (bar_x + bar_w) - cur_x)
        col = colors.get(lang, "#38BDF8")
        segments.append(f'<rect x="{cur_x:.2f}" y="58" width="{w:.2f}" height="10" fill="{escape(col)}"/>')
        cur_x += w

    legend_items = []
    for idx, (lang, sz) in enumerate(top):
        pct = (sz / total_bytes) * 100
        col = colors.get(lang, "#38BDF8")
        col_idx = idx % 2
        row_idx = idx // 2
        lx = 28 + col_idx * 270
        ly = 96 + row_idx * 30
        legend_items.append(
            f'<g transform="translate({lx}, {ly})">'
            f'<circle cx="6" cy="-4" r="5" fill="{escape(col)}"/>'
            f'<text x="18" y="0" fill="#E2E8F0" font-size="12.5" font-weight="600" class="sans">{escape(lang)}</text>'
            f'<text x="242" y="0" text-anchor="end" fill="#94A3B8" font-size="11.5" font-weight="600" class="mono">{pct:.1f}%</text>'
            f'</g>'
        )

    total_kb = total_bytes / 1024
    vol_str = f"{total_kb / 1024:.2f} MB" if total_kb >= 1024 else f"{total_kb:.0f} KB"

    return f'''<svg width="580" height="215" viewBox="0 0 580 215" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Top Public Languages">
  <defs>
    <linearGradient id="langBg" x1="0" y1="0" x2="580" y2="215" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#06090F"/>
      <stop offset="100%" stop-color="#0B1322"/>
    </linearGradient>
    <linearGradient id="topAccent2" x1="0" y1="0" x2="580" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#00D9F5" stop-opacity="0"/>
      <stop offset="30%" stop-color="#00D9F5"/>
      <stop offset="70%" stop-color="#00F5A0"/>
      <stop offset="100%" stop-color="#00F5A0" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="26" y="58" width="528" height="10" rx="5"/>
    </clipPath>
    <linearGradient id="shimmerGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0"/>
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.32"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style>
    .sans {{ font-family: 'Inter', 'SF Pro Display', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; }}
    .mono {{ font-family: 'JetBrains Mono', 'SFMono-Regular', ui-monospace, monospace; }}
    .dotPulse {{ animation: dotP 2.2s ease-in-out infinite; }}
    @keyframes dotP {{
      0%, 100% {{ opacity: 0.4; }}
      50% {{ opacity: 1; }}
    }}
  </style>

  <rect x="1.5" y="1.5" width="577" height="212" rx="14" fill="url(#langBg)" stroke="#1E293B" stroke-width="1.5"/>
  <rect x="2" y="2" width="576" height="2" rx="1" fill="url(#topAccent2)"/>

  <circle cx="26" cy="24" r="3.2" fill="#00D9F5" class="dotPulse"/>
  <text x="36" y="28" fill="#94A3B8" font-size="10.5" font-weight="600" letter-spacing="1.1" class="mono">CODEBASE TELEMETRY // PUBLIC LANGUAGES</text>
  <text x="554" y="28" text-anchor="end" fill="#00F5A0" font-size="10" font-weight="600" class="mono">{escape(vol_str)} INDEXED</text>

  <rect x="26" y="58" width="528" height="10" rx="5" fill="#111C2E"/>
  <g clip-path="url(#barClip)">
    {''.join(segments)}
    <rect x="-120" y="58" width="120" height="10" fill="url(#shimmerGrad)">
      <animate attributeName="x" values="-120;580" dur="3.6s" repeatCount="indefinite"/>
    </rect>
  </g>

  {''.join(legend_items)}

  <line x1="26" y1="176" x2="554" y2="176" stroke="#1E293B" stroke-width="1"/>
  <text x="26" y="196" fill="#64748B" font-size="10" class="mono">SCOPE: PUBLIC NON-FORK REPOSITORIES</text>
  <text x="554" y="196" text-anchor="end" fill="#64748B" font-size="10" class="mono">SYNCED: {escape(m['updated_utc'])}</text>
</svg>
'''


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    metrics = fetch_profile_metrics(USERNAME)

    with open(os.path.join(OUT_DIR, "stats-streak.svg"), "w", encoding="utf-8") as f:
        f.write(render_streak_svg(metrics))
    with open(os.path.join(OUT_DIR, "top-languages.svg"), "w", encoding="utf-8") as f:
        f.write(render_languages_svg(metrics))

    print(
        f"Generated stats for {USERNAME}: "
        f"total={metrics['total_contributions']}, "
        f"current_streak={metrics['current_streak']}, "
        f"longest_streak={metrics['longest_streak']}, "
        f"public_repos={metrics['public_repos']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
