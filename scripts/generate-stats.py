#!/usr/bin/env python3
"""Generate a clean, transparent GitHub Dark stats SVG via GitHub GraphQL/REST API."""

from __future__ import annotations

import html
import json
import os
import sys
import urllib.request
from pathlib import Path


LANG_COLORS = {
    "JavaScript": "#f1e05a",
    "TypeScript": "#3178c6",
    "Java": "#b07219",
    "Python": "#3572A5",
    "C++": "#f34b7d",
    "C": "#555555",
    "HTML": "#e34c26",
    "CSS": "#563d7c",
    "Shell": "#89e051",
    "Dockerfile": "#384d54",
    "SCSS": "#c6538c",
}


def api_request(url: str, token: str | None = None, payload: dict | None = None) -> dict:
    headers = {"User-Agent": "HoQuocKhai-Stats-Action"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_graphql_stats(username: str, token: str) -> dict:
    query = """
    query($login: String!) {
      user(login: $login) {
        followers { totalCount }
        repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
          totalCount
          nodes {
            stargazerCount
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
          restrictedContributionsCount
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
    res = api_request(
        "https://api.github.com/graphql",
        token=token,
        payload={"query": query, "variables": {"login": username}},
    )
    if "errors" in res:
        raise RuntimeError(f"GraphQL error: {res['errors']}")

    user = res["data"]["user"]
    contrib = user["contributionsCollection"]
    calendar = contrib["contributionCalendar"]

    days = [
        day
        for week in calendar["weeks"]
        for day in week["contributionDays"]
    ]
    longest_streak = 0
    running = 0
    for d in days:
        if d["contributionCount"] > 0:
            running += 1
            longest_streak = max(longest_streak, running)
        else:
            running = 0

    # Current streak (allow today to be 0 if yesterday was active)
    current_streak = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current_streak += 1
        idx -= 1

    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}
    total_stars = 0
    for repo in user["repositories"]["nodes"]:
        total_stars += repo["stargazerCount"]
        for edge in repo["languages"]["edges"]:
            name = edge["node"]["name"]
            lang_sizes[name] = lang_sizes.get(name, 0) + edge["size"]
            if edge["node"].get("color"):
                lang_colors[name] = edge["node"]["color"]

    total_bytes = sum(lang_sizes.values()) or 1
    top_langs = sorted(lang_sizes.items(), key=lambda kv: kv[1], reverse=True)[:6]
    languages = [
        {
            "name": name,
            "pct": (size / total_bytes) * 100.0,
            "color": lang_colors.get(name) or LANG_COLORS.get(name, "#8b949e"),
        }
        for name, size in top_langs
    ]

    return {
        "total_contributions": calendar["totalContributions"],
        "total_commits": contrib["totalCommitContributions"]
        + contrib["restrictedContributionsCount"],
        "public_repos": user["repositories"]["totalCount"],
        "total_stars": total_stars,
        "followers": user["followers"]["totalCount"],
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "languages": languages,
    }


def fetch_rest_fallback(username: str) -> dict:
    """Fallback for local testing without a GITHUB_TOKEN."""
    user = api_request(f"https://api.github.com/users/{username}")
    repos = api_request(
        f"https://api.github.com/users/{username}/repos?per_page=100&type=owner"
    )
    lang_counts: dict[str, int] = {}
    stars = 0
    for r in repos:
        if r.get("fork"):
            continue
        stars += r.get("stargazers_count", 0)
        lang = r.get("language")
        if lang:
            lang_counts[lang] = lang_counts.get(lang, 0) + 1
    total = sum(lang_counts.values()) or 1
    top_langs = sorted(lang_counts.items(), key=lambda kv: kv[1], reverse=True)[:6]
    return {
        "total_contributions": 0,
        "total_commits": 0,
        "public_repos": user.get("public_repos", 0),
        "total_stars": stars,
        "followers": user.get("followers", 0),
        "longest_streak": 0,
        "current_streak": 0,
        "languages": [
            {
                "name": name,
                "pct": (cnt / total) * 100.0,
                "color": LANG_COLORS.get(name, "#8b949e"),
            }
            for name, cnt in top_langs
        ],
    }


def render_svg(stats: dict) -> str:
    # Two clean side-by-side cards on transparent background (840x186)
    left_rows = [
        ("Contributions (1Y)", f"{stats['total_contributions']:,}"),
        ("Commits (1Y)", f"{stats['total_commits']:,}"),
        ("Public Repositories", f"{stats['public_repos']:,}"),
        ("Longest Streak", f"{stats['longest_streak']} days"),
        ("Followers", f"{stats['followers']:,}"),
    ]

    left_svg_rows = []
    for i, (label, value) in enumerate(left_rows):
        y = 66 + i * 25
        val_color = "#39d353" if i == 0 else "#f0f6fc"
        left_svg_rows.append(
            f'<text class="label" x="24" y="{y}">{html.escape(label)}</text>'
            f'<text class="value" x="386" y="{y}" text-anchor="end" fill="{val_color}">{html.escape(value)}</text>'
        )

    # Top Languages segmented pill bar (width=362, x=454, y=54, height=8)
    bar_x = 454.0
    bar_w = 362.0
    bar_y = 54
    bar_h = 8
    langs = stats["languages"]
    total_pct = sum(l["pct"] for l in langs) or 100.0

    bar_segments = []
    cursor_x = bar_x
    for idx, lang in enumerate(langs):
        seg_w = (lang["pct"] / total_pct) * bar_w
        if idx == len(langs) - 1:
            seg_w = (bar_x + bar_w) - cursor_x
        bar_segments.append(
            f'<rect x="{cursor_x:.2f}" y="{bar_y}" width="{max(seg_w, 0):.2f}" height="{bar_h}" fill="{lang["color"]}"/>'
        )
        cursor_x += seg_w

    # 2-column language legend below the bar
    lang_items = []
    for i, lang in enumerate(langs):
        col = i % 2
        row = i // 2
        lx = 454 + col * 188
        ly = 90 + row * 28
        lang_items.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{lang["color"]}"/>'
            f'<text class="lang" x="{lx + 17}" y="{ly}">{html.escape(lang["name"])}</text>'
            f'<text class="pct" x="{lx + 172}" y="{ly}" text-anchor="end">{lang["pct"]:.1f}%</text>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="840" height="186" viewBox="0 0 840 186" role="img" aria-label="GitHub Stats and Top Languages for HoQuocKhai">
  <defs>
    <clipPath id="lang-bar-clip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="4" ry="4"/>
    </clipPath>
  </defs>

  <style>
    .title {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif;
      font-size: 13px;
      font-weight: 600;
      fill: #f0f6fc;
      letter-spacing: 0.2px;
    }}
    .label {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif;
      font-size: 13px;
      fill: #9198a1;
    }}
    .value {{
      font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
      font-size: 13px;
      font-weight: 600;
    }}
    .lang {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif;
      font-size: 12.5px;
      fill: #d1d7e0;
    }}
    .pct {{
      font-family: 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace;
      font-size: 12px;
      fill: #9198a1;
    }}
  </style>

  <!-- Left Card: GitHub Stats -->
  <rect x="0.5" y="0.5" width="409" height="185" rx="8" fill="#161b22" fill-opacity="0.45" stroke="#30363d" stroke-width="1"/>
  <text class="title" x="24" y="34">GitHub Stats</text>
  {"".join(left_svg_rows)}

  <!-- Right Card: Top Languages -->
  <rect x="430.5" y="0.5" width="409" height="185" rx="8" fill="#161b22" fill-opacity="0.45" stroke="#30363d" stroke-width="1"/>
  <text class="title" x="454" y="34">Top Languages</text>
  <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="4" ry="4" fill="#21262d"/>
  <g clip-path="url(#lang-bar-clip)">
    {"".join(bar_segments)}
  </g>
  {"".join(lang_items)}
</svg>
'''


def main() -> None:
    if len(sys.argv) < 3:
        print("Usage: generate-stats.py <username> <output-svg>", file=sys.stderr)
        sys.exit(1)

    username = sys.argv[1]
    out_path = Path(sys.argv[2])
    token = os.environ.get("GITHUB_TOKEN")

    stats = fetch_graphql_stats(username, token) if token else fetch_rest_fallback(username)
    svg = render_svg(stats)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(svg, encoding="utf-8")
    print(f"Generated {out_path} ({len(svg)} bytes): {stats['total_contributions']} contribs, {stats['public_repos']} repos")


if __name__ == "__main__":
    main()
