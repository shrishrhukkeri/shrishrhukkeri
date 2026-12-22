#!/usr/bin/env python3
"""Generate GitHub-native dark telemetry SVG cards for @shrishrhukkeri."""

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
        repositories(privacy: PUBLIC, isFork: false, first: 100, orderBy: {field: PUSHED_AT, direction: DESC}) {
          totalCount
          nodes {
            name
            pushedAt
            stargazerCount
            primaryLanguage { name color }
            defaultBranchRef {
              target {
                ... on Commit {
                  history(first: 1) {
                    nodes { messageHeadline committedDate }
                  }
                }
              }
            }
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges {
                size
                node { name color }
              }
            }
          }
        }
        contributionsCollection {
          totalCommitContributions
          totalPullRequestContributions
          totalIssueContributions
          totalRepositoryContributions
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
    base = graphql(base_query, {"login": username})["user"]
    created_year = datetime.fromisoformat(base["createdAt"].replace("Z", "+00:00")).year
    now = datetime.now(timezone.utc)

    # Extract recent 52-week rolling window from default collection
    rolling_cal = base["contributionsCollection"]["contributionCalendar"]
    weekly_totals: list[tuple[str, int]] = []
    active_days_year = 0
    for week in rolling_cal["weeks"]:
        days = week["contributionDays"]
        if not days:
            continue
        w_sum = sum(d["contributionCount"] for d in days)
        active_days_year += sum(1 for d in days if d["contributionCount"] > 0)
        weekly_totals.append((days[0]["date"], w_sum))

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

    cur_streak = 0
    cursor = today
    if days_map.get(cursor.isoformat(), 0) == 0:
        cursor = today - timedelta(days=1)
    while days_map.get(cursor.isoformat(), 0) > 0:
        cur_streak += 1
        cursor -= timedelta(days=1)

    cur_start = (cursor + timedelta(days=1)) if cur_streak > 0 else today

    repos = base["repositories"]["nodes"]
    public_repo_count = base["repositories"]["totalCount"]
    total_stars = sum(r["stargazerCount"] for r in repos)
    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    recent_projects: list[dict] = []

    for repo in repos:
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            color = edge["node"]["color"] or "#58A6FF"
            lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]
            lang_colors[name] = color

        if repo["name"].lower() != username.lower() and len(recent_projects) < 4:
            hist = (
                ((repo.get("defaultBranchRef") or {}).get("target") or {})
                .get("history", {})
                .get("nodes", [])
            )
            msg = hist[0]["messageHeadline"] if hist else "Repository updated"
            pushed_dt = datetime.fromisoformat(repo["pushedAt"].replace("Z", "+00:00"))
            pl = repo.get("primaryLanguage") or {}
            recent_projects.append(
                {
                    "name": repo["name"],
                    "lang": pl.get("name") or "Code",
                    "color": pl.get("color") or "#58A6FF",
                    "message": msg,
                    "date": pushed_dt.strftime("%b %d, %Y"),
                }
            )

    cc = base["contributionsCollection"]
    return {
        "created_at": datetime.fromisoformat(base["createdAt"].replace("Z", "+00:00")),
        "today": today,
        "total_contributions": total_contributions,
        "year_contributions": rolling_cal["totalContributions"],
        "year_commits": cc["totalCommitContributions"],
        "year_prs": cc["totalPullRequestContributions"],
        "year_repos_created": cc["totalRepositoryContributions"],
        "active_days_year": active_days_year,
        "weekly_totals": weekly_totals,
        "current_streak": cur_streak,
        "current_start": cur_start,
        "longest_streak": longest_streak,
        "longest_start": longest_start or today,
        "longest_end": longest_end or today,
        "public_repos": public_repo_count,
        "total_stars": total_stars,
        "lang_sizes": lang_sizes,
        "lang_colors": lang_colors,
        "recent_projects": recent_projects,
        "updated_utc": now.strftime("%Y-%m-%d %H:%M UTC"),
    }


def fmt_date(d: date) -> str:
    return d.strftime("%b %-d, %Y")


def truncate(text: str, max_len: int) -> str:
    if len(text) <= max_len:
        return text
    return text[: max_len - 1].rstrip() + "…"


def render_streak_svg(m: dict) -> str:
    created_label = m["created_at"].strftime("%b %Y")
    total_str = f"{m['total_contributions']:,}"
    cur_str = str(m["current_streak"])
    long_str = str(m["longest_streak"])
    cur_range = (
        fmt_date(m["today"])
        if m["current_streak"] <= 1
        else f"{fmt_date(m['current_start'])} - {fmt_date(m['today'])}"
    )
    long_range = f"{fmt_date(m['longest_start'])} - {fmt_date(m['longest_end'])}"
    repo_line = f"{m['public_repos']} Public Repos · {m['total_stars']}★"

    return f'''<svg width="580" height="215" viewBox="0 0 580 215" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="GitHub Contributions and Streak">
  <defs>
    <linearGradient id="cardBg" x1="0" y1="0" x2="580" y2="215" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0D1117"/>
      <stop offset="100%" stop-color="#131922"/>
    </linearGradient>
    <linearGradient id="topAccent" x1="0" y1="0" x2="580" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#3FB950" stop-opacity="0"/>
      <stop offset="30%" stop-color="#00F5A0"/>
      <stop offset="70%" stop-color="#58A6FF"/>
      <stop offset="100%" stop-color="#58A6FF" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="ringGrad" x1="0" y1="-44" x2="0" y2="44" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#00F5A0"/>
      <stop offset="100%" stop-color="#58A6FF"/>
    </linearGradient>
    <filter id="neonGlow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.2" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Inter', sans-serif; }}
    .mono {{ font-family: ui-monospace, 'SFMono-Regular', 'JetBrains Mono', Menlo, monospace; }}
    .flame {{ animation: flicker 2.4s ease-in-out infinite; }}
    @keyframes flicker {{
      0%, 100% {{ opacity: 0.78; transform: scale(1); }}
      50% {{ opacity: 1; transform: scale(1.06); }}
    }}
  </style>

  <rect x="1" y="1" width="578" height="213" rx="12" fill="url(#cardBg)" stroke="#30363D" stroke-width="1"/>
  <rect x="1" y="1" width="578" height="2" rx="1" fill="url(#topAccent)" opacity="0.85"/>

  <circle cx="22" cy="21" r="3" fill="#3FB950"/>
  <text x="32" y="25" fill="#8B949E" font-size="10.5" font-weight="600" letter-spacing="0.9" class="mono">CONTRIBUTION TELEMETRY // @{escape(USERNAME)}</text>

  <line x1="193" y1="48" x2="193" y2="188" stroke="#21262D" stroke-width="1"/>
  <line x1="387" y1="48" x2="387" y2="188" stroke="#21262D" stroke-width="1"/>

  <!-- Total Contributions -->
  <g transform="translate(97, 0)">
    <text x="0" y="96" text-anchor="middle" fill="#00F5A0" font-size="34" font-weight="800" class="sans">{total_str}</text>
    <text x="0" y="126" text-anchor="middle" fill="#E6EDF3" font-size="12.5" font-weight="600" class="sans">Total Contributions</text>
    <text x="0" y="148" text-anchor="middle" fill="#8B949E" font-size="10.5" class="mono">{created_label} - Present</text>
    <rect x="-66" y="164" width="132" height="20" rx="10" fill="#161B22" stroke="#30363D"/>
    <text x="0" y="177.5" text-anchor="middle" fill="#79C0FF" font-size="9.5" font-weight="600" class="mono">{escape(repo_line)}</text>
  </g>

  <!-- Current Streak Ring -->
  <g transform="translate(290, 96)">
    <circle cx="0" cy="0" r="40" stroke="#21262D" stroke-width="5"/>
    <circle cx="0" cy="0" r="40" stroke="url(#ringGrad)" stroke-width="5" stroke-linecap="round" stroke-dasharray="232 252" transform="rotate(-74)" filter="url(#neonGlow)"/>
    <g transform="translate(0, -40)" class="flame">
      <circle cx="0" cy="0" r="10" fill="#0D1117"/>
      <path d="M 0 -8 C 4 -3, 5.5 0.5, 4 4 C 3 6.5, 1.5 7.5, 0 7.5 C -2 7.5, -4 6, -4.5 3.5 C -5 1, -3 -2, -2 -3.5 C -1.5 -1.5, -0.5 -1, 0 -8 Z" fill="#00F5A0" filter="url(#neonGlow)"/>
    </g>
    <text x="0" y="10" text-anchor="middle" fill="#58A6FF" font-size="28" font-weight="800" class="sans">{cur_str}</text>
  </g>
  <text x="290" y="160" text-anchor="middle" fill="#58A6FF" font-size="13" font-weight="700" class="sans">Current Streak</text>
  <text x="290" y="180" text-anchor="middle" fill="#8B949E" font-size="10.5" class="mono">{escape(cur_range)}</text>

  <!-- Longest Streak -->
  <g transform="translate(483, 0)">
    <text x="0" y="96" text-anchor="middle" fill="#00F5A0" font-size="34" font-weight="800" class="sans">{long_str}</text>
    <text x="0" y="126" text-anchor="middle" fill="#E6EDF3" font-size="12.5" font-weight="600" class="sans">Longest Streak</text>
    <text x="0" y="148" text-anchor="middle" fill="#8B949E" font-size="10" class="mono">{escape(long_range)}</text>
    <rect x="-56" y="164" width="112" height="20" rx="10" fill="#161B22" stroke="#30363D"/>
    <text x="0" y="177.5" text-anchor="middle" fill="#3FB950" font-size="9.5" font-weight="600" class="mono">AUTO-SYNCED</text>
  </g>
</svg>
'''


def render_languages_svg(m: dict) -> str:
    sizes: dict[str, int] = m["lang_sizes"]
    colors: dict[str, str] = m["lang_colors"]
    total_bytes = sum(sizes.values()) or 1
    top = sorted(sizes.items(), key=lambda kv: kv[1], reverse=True)[:6]

    bar_w = 528.0
    bar_x = 26.0
    segments = []
    cur_x = bar_x
    shown_bytes = sum(sz for _, sz in top) or 1

    for idx, (lang, sz) in enumerate(top):
        w = (sz / shown_bytes) * bar_w
        if idx == len(top) - 1:
            w = max(0.0, (bar_x + bar_w) - cur_x)
        col = colors.get(lang, "#58A6FF")
        segments.append(f'<rect x="{cur_x:.2f}" y="58" width="{w:.2f}" height="10" fill="{escape(col)}"/>')
        cur_x += w

    legend_items = []
    for idx, (lang, sz) in enumerate(top):
        pct = (sz / total_bytes) * 100
        col = colors.get(lang, "#58A6FF")
        col_idx = idx % 2
        row_idx = idx // 2
        lx = 28 + col_idx * 270
        ly = 96 + row_idx * 30
        legend_items.append(
            f'<g transform="translate({lx}, {ly})">'
            f'<circle cx="6" cy="-4" r="5" fill="{escape(col)}"/>'
            f'<text x="18" y="0" fill="#E6EDF3" font-size="12.5" font-weight="600" class="sans">{escape(lang)}</text>'
            f'<text x="242" y="0" text-anchor="end" fill="#8B949E" font-size="11.5" font-weight="600" class="mono">{pct:.1f}%</text>'
            f'</g>'
        )

    total_kb = total_bytes / 1024
    vol_str = f"{total_kb / 1024:.2f} MB" if total_kb >= 1024 else f"{total_kb:.0f} KB"

    return f'''<svg width="580" height="215" viewBox="0 0 580 215" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Top Public Languages">
  <defs>
    <linearGradient id="langBg" x1="0" y1="0" x2="580" y2="215" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0D1117"/>
      <stop offset="100%" stop-color="#131922"/>
    </linearGradient>
    <linearGradient id="topAccent2" x1="0" y1="0" x2="580" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#58A6FF" stop-opacity="0"/>
      <stop offset="30%" stop-color="#58A6FF"/>
      <stop offset="70%" stop-color="#00F5A0"/>
      <stop offset="100%" stop-color="#00F5A0" stop-opacity="0"/>
    </linearGradient>
    <clipPath id="barClip">
      <rect x="26" y="58" width="528" height="10" rx="5"/>
    </clipPath>
    <linearGradient id="shimmerGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0"/>
      <stop offset="50%" stop-color="#FFFFFF" stop-opacity="0.28"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Inter', sans-serif; }}
    .mono {{ font-family: ui-monospace, 'SFMono-Regular', 'JetBrains Mono', Menlo, monospace; }}
    .dotPulse {{ animation: dotP 2.2s ease-in-out infinite; }}
    @keyframes dotP {{
      0%, 100% {{ opacity: 0.45; }}
      50% {{ opacity: 1; }}
    }}
  </style>

  <rect x="1" y="1" width="578" height="213" rx="12" fill="url(#langBg)" stroke="#30363D" stroke-width="1"/>
  <rect x="1" y="1" width="578" height="2" rx="1" fill="url(#topAccent2)" opacity="0.85"/>

  <circle cx="26" cy="24" r="3" fill="#58A6FF" class="dotPulse"/>
  <text x="36" y="28" fill="#8B949E" font-size="10.5" font-weight="600" letter-spacing="0.9" class="mono">CODEBASE TELEMETRY // PUBLIC LANGUAGES</text>
  <text x="554" y="28" text-anchor="end" fill="#3FB950" font-size="10" font-weight="600" class="mono">{escape(vol_str)} INDEXED</text>

  <rect x="26" y="58" width="528" height="10" rx="5" fill="#161B22"/>
  <g clip-path="url(#barClip)">
    {''.join(segments)}
    <rect x="-120" y="58" width="120" height="10" fill="url(#shimmerGrad)">
      <animate attributeName="x" values="-120;580" dur="3.6s" repeatCount="indefinite"/>
    </rect>
  </g>

  {''.join(legend_items)}

  <line x1="26" y1="176" x2="554" y2="176" stroke="#21262D" stroke-width="1"/>
  <text x="26" y="196" fill="#6E7681" font-size="10" class="mono">SCOPE: PUBLIC NON-FORK REPOSITORIES</text>
  <text x="554" y="196" text-anchor="end" fill="#6E7681" font-size="10" class="mono">SYNCED: {escape(m['updated_utc'])}</text>
</svg>
'''


def render_activity_pulse_svg(m: dict) -> str:
    weeks = m["weekly_totals"][-52:]
    if not weeks:
        weeks = [(m["today"].isoformat(), 0)]

    chart_x = 34.0
    chart_w = 1132.0
    chart_top = 64.0
    chart_bottom = 152.0
    chart_h = chart_bottom - chart_top

    max_val = max((v for _, v in weeks), default=1) or 1
    n = len(weeks)
    step = chart_w / max(n - 1, 1)

    pts: list[tuple[float, float, int, str]] = []
    for i, (ds, val) in enumerate(weeks):
        x = chart_x + i * step
        y = chart_bottom - (val / max_val) * (chart_h - 6)
        pts.append((x, y, val, ds))

    # Smooth path via midpoint quadratic interpolation
    d_parts = [f"M {pts[0][0]:.1f} {pts[0][1]:.1f}"]
    for i in range(1, len(pts)):
        x0, y0 = pts[i - 1][0], pts[i - 1][1]
        x1, y1 = pts[i][0], pts[i][1]
        mx, my = (x0 + x1) / 2, (y0 + y1) / 2
        d_parts.append(f"Q {x0:.1f} {y0:.1f}, {mx:.1f} {my:.1f}")
    d_parts.append(f"T {pts[-1][0]:.1f} {pts[-1][1]:.1f}")
    line_path = " ".join(d_parts)
    area_path = f"{line_path} L {pts[-1][0]:.1f} {chart_bottom:.1f} L {pts[0][0]:.1f} {chart_bottom:.1f} Z"

    peak_pt = max(pts, key=lambda p: p[2])
    peak_label = f"PEAK: {peak_pt[2]} ({peak_pt[3][:7]})"

    # Subtle vertical week bars
    bars = []
    for x, y, val, _ in pts:
        h = max(2.0, chart_bottom - y)
        opacity = "0.22" if val > 0 else "0.06"
        bars.append(f'<rect x="{x - 2.5:.1f}" y="{chart_bottom - h:.1f}" width="5" height="{h:.1f}" rx="2" fill="#3FB950" opacity="{opacity}"/>')

    stats_pill = (
        f"12M: {m['year_contributions']} contribs  ·  "
        f"{m['year_commits']} commits  ·  "
        f"{m['active_days_year']} active days"
    )

    return f'''<svg width="1200" height="195" viewBox="0 0 1200 195" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="52-Week Contribution Skyline">
  <defs>
    <linearGradient id="pulseBg" x1="0" y1="0" x2="1200" y2="195" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0D1117"/>
      <stop offset="100%" stop-color="#131922"/>
    </linearGradient>
    <linearGradient id="areaGrad" x1="0" y1="60" x2="0" y2="155" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#00F5A0" stop-opacity="0.28"/>
      <stop offset="65%" stop-color="#58A6FF" stop-opacity="0.08"/>
      <stop offset="100%" stop-color="#0D1117" stop-opacity="0"/>
    </linearGradient>
    <linearGradient id="lineGrad" x1="34" y1="0" x2="1166" y2="0" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#58A6FF"/>
      <stop offset="50%" stop-color="#00F5A0"/>
      <stop offset="100%" stop-color="#58A6FF"/>
    </linearGradient>
    <filter id="pulseGlow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.5" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Inter', sans-serif; }}
    .mono {{ font-family: ui-monospace, 'SFMono-Regular', 'JetBrains Mono', Menlo, monospace; }}
    .drawTrace {{ stroke-dasharray: 1600; stroke-dashoffset: 1600; animation: drawSky 4.5s ease-out forwards; }}
    .peakPing {{ animation: pingP 2.2s ease-out infinite; }}
    @keyframes drawSky {{
      to {{ stroke-dashoffset: 0; }}
    }}
    @keyframes pingP {{
      0% {{ r: 4; opacity: 0.9; }}
      100% {{ r: 14; opacity: 0; }}
    }}
  </style>

  <rect x="1" y="1" width="1198" height="193" rx="12" fill="url(#pulseBg)" stroke="#30363D" stroke-width="1"/>

  <circle cx="28" cy="28" r="3.5" fill="#00F5A0"/>
  <text x="40" y="32" fill="#E6EDF3" font-size="11.5" font-weight="700" letter-spacing="0.9" class="mono">52-WEEK CONTRIBUTION VELOCITY</text>

  <rect x="760" y="15" width="412" height="24" rx="12" fill="#161B22" stroke="#30363D"/>
  <text x="966" y="31" text-anchor="middle" fill="#8B949E" font-size="10.5" font-weight="600" class="mono">{escape(stats_pill)}</text>

  <!-- Subtle Horizontal Baseline & Grid -->
  <line x1="34" y1="92" x2="1166" y2="92" stroke="#21262D" stroke-dasharray="3 4"/>
  <line x1="34" y1="122" x2="1166" y2="122" stroke="#21262D" stroke-dasharray="3 4"/>
  <line x1="34" y1="152" x2="1166" y2="152" stroke="#30363D"/>

  {''.join(bars)}
  <path d="{area_path}" fill="url(#areaGrad)"/>
  <path d="{line_path}" stroke="url(#lineGrad)" stroke-width="2.2" fill="none" filter="url(#pulseGlow)" class="drawTrace"/>

  <!-- Peak Highlight -->
  <circle cx="{peak_pt[0]:.1f}" cy="{peak_pt[1]:.1f}" r="4" fill="#00F5A0" class="peakPing"/>
  <circle cx="{peak_pt[0]:.1f}" cy="{peak_pt[1]:.1f}" r="4" fill="#00F5A0" stroke="#0D1117" stroke-width="1.5"/>

  <text x="34" y="176" fill="#6E7681" font-size="10" class="mono">52 WEEKS AGO</text>
  <text x="600" y="176" text-anchor="middle" fill="#3FB950" font-size="10" font-weight="600" class="mono">{escape(peak_label)}</text>
  <text x="1166" y="176" text-anchor="end" fill="#6E7681" font-size="10" class="mono">TODAY ({escape(m['today'].isoformat())})</text>
</svg>
'''


def render_recent_activity_svg(m: dict) -> str:
    items = m["recent_projects"]
    rows_svg = []
    for idx, item in enumerate(items):
        col = idx % 2
        row = idx // 2
        x = 24 + col * 584
        y = 54 + row * 68
        msg = truncate(item["message"], 50)
        rows_svg.append(
            f'<g transform="translate({x}, {y})">'
            f'<rect x="0" y="0" width="568" height="56" rx="10" fill="#161B22" stroke="#30363D"/>'
            f'<circle cx="18" cy="20" r="4.5" fill="{escape(item["color"])}"/>'
            f'<text x="32" y="24" fill="#E6EDF3" font-size="13" font-weight="700" class="sans">{escape(item["name"])}</text>'
            f'<rect x="470" y="10" width="84" height="18" rx="9" fill="#0D1117" stroke="#30363D"/>'
            f'<text x="512" y="22.5" text-anchor="middle" fill="#79C0FF" font-size="9.5" font-weight="600" class="mono">{escape(item["lang"])}</text>'
            f'<text x="18" y="43" fill="#8B949E" font-size="11" class="mono">{escape(msg)}</text>'
            f'<text x="554" y="43" text-anchor="end" fill="#6E7681" font-size="10" class="mono">{escape(item["date"])}</text>'
            f'</g>'
        )

    return f'''<svg width="1200" height="196" viewBox="0 0 1200 196" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Recent Public Repository Activity">
  <defs>
    <linearGradient id="actBg" x1="0" y1="0" x2="1200" y2="196" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#0D1117"/>
      <stop offset="100%" stop-color="#131922"/>
    </linearGradient>
  </defs>
  <style>
    .sans {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Inter', sans-serif; }}
    .mono {{ font-family: ui-monospace, 'SFMono-Regular', 'JetBrains Mono', Menlo, monospace; }}
    .liveDot {{ animation: liveBlink 2s ease-in-out infinite; }}
    @keyframes liveBlink {{
      0%, 100% {{ opacity: 0.35; }}
      50% {{ opacity: 1; }}
    }}
  </style>

  <rect x="1" y="1" width="1198" height="194" rx="12" fill="url(#actBg)" stroke="#30363D" stroke-width="1"/>
  <circle cx="28" cy="28" r="3.5" fill="#3FB950" class="liveDot"/>
  <text x="40" y="32" fill="#E6EDF3" font-size="11.5" font-weight="700" letter-spacing="0.9" class="mono">RECENT PUBLIC SHIP LOG // LIVE FEED</text>
  <text x="1174" y="32" text-anchor="end" fill="#6E7681" font-size="10" class="mono">LATEST COMMITS ACROSS PUBLIC REPOS</text>

  {''.join(rows_svg)}
</svg>
'''


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    metrics = fetch_profile_metrics(USERNAME)

    with open(os.path.join(OUT_DIR, "stats-streak.svg"), "w", encoding="utf-8") as f:
        f.write(render_streak_svg(metrics))
    with open(os.path.join(OUT_DIR, "top-languages.svg"), "w", encoding="utf-8") as f:
        f.write(render_languages_svg(metrics))
    with open(os.path.join(OUT_DIR, "activity-pulse.svg"), "w", encoding="utf-8") as f:
        f.write(render_activity_pulse_svg(metrics))
    with open(os.path.join(OUT_DIR, "recent-activity.svg"), "w", encoding="utf-8") as f:
        f.write(render_recent_activity_svg(metrics))

    print(
        f"Generated telemetry for {USERNAME}: "
        f"total={metrics['total_contributions']}, "
        f"12m={metrics['year_contributions']}, "
        f"current_streak={metrics['current_streak']}, "
        f"longest_streak={metrics['longest_streak']}, "
        f"recent={len(metrics['recent_projects'])}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
