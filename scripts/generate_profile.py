#!/usr/bin/env python3
"""Generate dark and light animated Neofetch-style GitHub profile SVGs."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import urllib.error
import urllib.request
from xml.sax.saxutils import escape

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    createdAt
    repositories(first: 100, privacy: PUBLIC, ownerAffiliations: OWNER) {
      totalCount
    }
    sourceRepos: repositories(
      first: 100
      privacy: PUBLIC
      isFork: false
      ownerAffiliations: OWNER
    ) {
      totalCount
      nodes {
        stargazerCount
      }
    }
    contributionsCollection {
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

THEMES = {
    "dark": {
        "bg": "#0d1117",
        "header": "#161b22",
        "panel": "#131922",
        "border": "#30363d",
        "divider": "#21262d",
        "text": "#e6edf3",
        "muted": "#8b949e",
        "cyan": "#38bdf8",
        "green": "#3fb950",
        "amber": "#f0883e",
        "purple": "#bc8cff",
        "red": "#f85149",
        "bar_empty": "#21262d",
        "swatches": [
            "#21262d",
            "#f85149",
            "#3fb950",
            "#d29922",
            "#38bdf8",
            "#bc8cff",
            "#39c5cf",
            "#e6edf3",
        ],
    },
    "light": {
        "bg": "#ffffff",
        "header": "#f6f8fa",
        "panel": "#f6f8fa",
        "border": "#d0d7de",
        "divider": "#e5e9ee",
        "text": "#1f2328",
        "muted": "#656d76",
        "cyan": "#0969da",
        "green": "#1a7f37",
        "amber": "#bc4c00",
        "purple": "#8250df",
        "red": "#cf222e",
        "bar_empty": "#eaeef2",
        "swatches": [
            "#24292f",
            "#cf222e",
            "#1a7f37",
            "#9a6700",
            "#0969da",
            "#8250df",
            "#1b7c83",
            "#d0d7de",
        ],
    },
}


def resolve_token() -> str:
    """Resolve a GitHub token from environment or local gh CLI."""
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        return token.strip()
    try:
        out = subprocess.check_output(
            ["gh", "auth", "token"],
            text=True,
            stderr=subprocess.DEVNULL,
        )
        if out.strip():
            return out.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    raise RuntimeError("Missing GITHUB_TOKEN environment variable and gh auth token")


def fetch_github_stats(login: str, token: str) -> dict:
    """Fetch user statistics and contribution calendar via GitHub GraphQL API."""
    payload = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": login}}).encode("utf-8")
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "focusonyoursite-profile-generator",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc

    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL errors: {body['errors']}")
    user = body.get("data", {}).get("user")
    if not user:
        raise RuntimeError(f"GitHub user '{login}' not found in GraphQL response")
    return user


def compute_uptime(created_at: str, now: datetime) -> str:
    """Compute human-readable years and months since account creation."""
    created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    months = (now.year - created.year) * 12 + (now.month - created.month)
    if now.day < created.day:
        months -= 1
    months = max(months, 0)
    years, rem_months = divmod(months, 12)
    return f"{years}y {rem_months}m"


def compute_streaks(days: list[dict]) -> tuple[int, int, int]:
    """Return (active_days, longest_streak, current_streak) from ordered days."""
    active_days = sum(1 for d in days if d["contributionCount"] > 0)
    longest = 0
    run = 0
    for day in days:
        if day["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0

    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1

    return active_days, longest, current


def build_metrics(user: dict) -> dict:
    """Transform raw GraphQL payload into display-ready profile metrics."""
    now = datetime.now(timezone.utc)
    calendar = user["contributionsCollection"]["contributionCalendar"]
    weeks = calendar["weeks"]
    days = [day for week in weeks for day in week["contributionDays"]]
    days.sort(key=lambda d: d["date"])

    active_days, longest_streak, current_streak = compute_streaks(days)
    recent_weeks = weeks[-16:]
    weekly_totals = [
        sum(day["contributionCount"] for day in week["contributionDays"])
        for week in recent_weeks
    ]
    while len(weekly_totals) < 16:
        weekly_totals.insert(0, 0)

    source_nodes = user["sourceRepos"]["nodes"] or []
    total_stars = sum(node.get("stargazerCount", 0) for node in source_nodes)

    return {
        "uptime": compute_uptime(user["createdAt"], now),
        "total_contributions": calendar["totalContributions"],
        "active_days": active_days,
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "weekly_totals": weekly_totals,
        "public_total": user["repositories"]["totalCount"],
        "public_original": user["sourceRepos"]["totalCount"],
        "total_stars": total_stars,
        "updated_str": now.strftime("%Y-%m-%d"),
    }


def render_svg(theme_name: str, metrics: dict) -> str:
    """Render an 880x430 self-contained animated Neofetch SVG for the given theme."""
    t = THEMES[theme_name]
    weekly = metrics["weekly_totals"]
    max_week = max(weekly) if weekly else 0
    bar_scale = max(max_week, 1)

    bars_svg = []
    baseline_y = 334
    max_bar_h = 72
    for idx, count in enumerate(weekly):
        x = 34 + idx * 17.2
        if count == 0:
            h = 4.0
            fill = t["bar_empty"]
        else:
            h = max(6.0, round((count / bar_scale) * max_bar_h, 1))
            ratio = count / bar_scale
            if ratio >= 0.75:
                fill = t["green"]
            elif ratio >= 0.4:
                fill = t["cyan"]
            else:
                fill = t["purple"]
        y = round(baseline_y - h, 1)
        delay = round(0.15 + idx * 0.035, 3)
        bars_svg.append(
            f'<rect class="bar" x="{x:.1f}" y="{y:.1f}" width="12" height="{h:.1f}" '
            f'rx="3" fill="{fill}" style="animation-delay:{delay}s" />'
        )

    swatches_svg = []
    for idx, color in enumerate(t["swatches"]):
        sx = 34 + idx * 34
        swatches_svg.append(
            f'<rect x="{sx}" y="368" width="28" height="12" rx="3" fill="{color}" />'
        )

    rows = [
        ("Role", "Solo Developer · AI Hoort Erbij", t["text"]),
        ("Location", "Drachten, The Netherlands", t["text"]),
        ("Ethos", "Local-First · Zero-Bloat · Native Web", t["cyan"]),
        ("Stack", "C11 · Rust · Python · JS/TS · SQLite", t["text"]),
        ("Focus", "Tiny LLM Engines · Agents · Fast Web", t["text"]),
        ("Hardware", "WSL2 · AVX2/FMA · RTX 3050 Ti (4 GB)", t["muted"]),
    ]
    repos_val = f"{metrics['public_total']} public · {metrics['public_original']} original"
    if metrics["total_stars"] > 0:
        repos_val += f" · {metrics['total_stars']} ★"

    live_rows = [
        ("Uptime", f"{metrics['uptime']} on GitHub", t["text"]),
        (
            "Activity (12m)",
            f"{metrics['total_contributions']} contributions · {metrics['active_days']} active days",
            t["green"],
        ),
        (
            "Best Streak",
            f"{metrics['longest_streak']} days (current: {metrics['current_streak']}d)",
            t["amber"],
        ),
        (
            "Public Repos",
            repos_val,
            t["text"],
        ),
        ("Synced", f"{metrics['updated_str']} UTC (GitHub Actions)", t["muted"]),
    ]

    rows_svg = []
    y_pos = 108
    for idx, (label, val, val_color) in enumerate(rows):
        delay = round(0.12 + idx * 0.07, 2)
        rows_svg.append(
            f'<g class="row" style="animation-delay:{delay}s">'
            f'<text x="350" y="{y_pos}" class="key">{escape(label)}</text>'
            f'<text x="478" y="{y_pos}" class="val" fill="{val_color}">{escape(val)}</text>'
            f"</g>"
        )
        y_pos += 22

    divider_y = y_pos - 4
    y_pos += 18

    for idx, (label, val, val_color) in enumerate(live_rows):
        delay = round(0.56 + idx * 0.07, 2)
        rows_svg.append(
            f'<g class="row" style="animation-delay:{delay}s">'
            f'<text x="350" y="{y_pos}" class="key">{escape(label)}</text>'
            f'<text x="478" y="{y_pos}" class="val" fill="{val_color}">{escape(val)}</text>'
            f"</g>"
        )
        y_pos += 22

    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 880 430" width="880" height="430" role="img" aria-label="foys GitHub profile terminal summary">
  <defs>
    <linearGradient id="accentGrad-{theme_name}" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="{t['cyan']}" />
      <stop offset="100%" stop-color="{t['green']}" />
    </linearGradient>
    <clipPath id="frameClip-{theme_name}">
      <rect x="1" y="1" width="878" height="428" rx="12" />
    </clipPath>
  </defs>
  <style>
    .mono {{
      font-family: 'JetBrains Mono', 'Fira Code', ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
    }}
    .title {{
      font-size: 12px;
      font-weight: 600;
      fill: {t['muted']};
    }}
    .prompt {{
      font-size: 13px;
      font-weight: 600;
    }}
    .key {{
      font-size: 13px;
      font-weight: 700;
      fill: {t['cyan']};
    }}
    .val {{
      font-size: 13px;
      font-weight: 500;
    }}
    .caption {{
      font-size: 11px;
      font-weight: 600;
      fill: {t['muted']};
      letter-spacing: 0.4px;
    }}
    .brand {{
      font-size: 32px;
      font-weight: 800;
      letter-spacing: 5px;
    }}
    .subbrand {{
      font-size: 11px;
      font-weight: 600;
      letter-spacing: 1.5px;
      fill: {t['muted']};
    }}
    .row {{
      opacity: 0;
      animation: fadeSlide 0.45s ease-out forwards;
    }}
    .bar {{
      opacity: 0;
      transform-box: fill-box;
      transform-origin: center bottom;
      animation: growBar 0.55s cubic-bezier(0.22, 1, 0.36, 1) forwards;
    }}
    .cursor {{
      animation: blink 1.1s steps(2, start) infinite;
    }}
    .glow {{
      animation: pulseGlow 4s ease-in-out infinite;
    }}
    @keyframes fadeSlide {{
      from {{ opacity: 0; transform: translateX(6px); }}
      to {{ opacity: 1; transform: translateX(0); }}
    }}
    @keyframes growBar {{
      from {{ opacity: 0.15; transform: scaleY(0.08); }}
      to {{ opacity: 1; transform: scaleY(1); }}
    }}
    @keyframes blink {{
      0%, 49% {{ opacity: 1; }}
      50%, 100% {{ opacity: 0; }}
    }}
    @keyframes pulseGlow {{
      0%, 100% {{ opacity: 0.75; }}
      50% {{ opacity: 1; }}
    }}
  </style>

  <g clip-path="url(#frameClip-{theme_name})">
    <rect x="1" y="1" width="878" height="428" rx="12" fill="{t['bg']}" />
    <rect x="1" y="1" width="878" height="36" fill="{t['header']}" />
    <line x1="1" y1="37" x2="879" y2="37" stroke="{t['border']}" stroke-width="1" />

    <!-- Window Controls -->
    <circle cx="22" cy="19" r="5.5" fill="#ff5f56" />
    <circle cx="40" cy="19" r="5.5" fill="#ffbd2e" />
    <circle cx="58" cy="19" r="5.5" fill="#27c93f" />
    <text x="440" y="23" text-anchor="middle" class="mono title">foys@drachten — zsh — neofetch --github</text>

    <!-- Left Pane: Emblem + 16-Week Pulse + Color Swatches -->
    <rect x="34" y="58" width="270" height="142" rx="10" fill="{t['panel']}" stroke="{t['border']}" stroke-width="1" />
    <g class="glow">
      <text x="169" y="102" text-anchor="middle" class="mono" font-size="14" font-weight="700" fill="{t['green']}">[ &gt;_ LOCAL-FIRST ]</text>
      <text x="169" y="144" text-anchor="middle" class="mono brand" fill="url(#accentGrad-{theme_name})">FOYS</text>
    </g>
    <text x="169" y="170" text-anchor="middle" class="mono subbrand">AI HOORT ERBIJ · NL</text>
    <line x1="66" y1="184" x2="272" y2="184" stroke="{t['border']}" stroke-width="1" />

    <!-- 16-Week Sparkline -->
    <text x="34" y="230" class="mono caption">16-WEEK PULSE</text>
    <text x="304" y="230" text-anchor="end" class="mono caption">peak {max_week}/wk</text>
    <line x1="34" y1="336" x2="304" y2="336" stroke="{t['divider']}" stroke-width="1" />
    {''.join(bars_svg)}

    <!-- Neofetch Swatches -->
    {''.join(swatches_svg)}

    <!-- Vertical Divider -->
    <line x1="326" y1="54" x2="326" y2="404" stroke="{t['divider']}" stroke-width="1" />

    <!-- Right Pane: Terminal Prompt + Specs -->
    <text x="350" y="74" class="mono prompt"><tspan fill="{t['green']}">foys@ai-hoort-erbij</tspan><tspan fill="{t['muted']}"> ~ $ </tspan><tspan fill="{t['text']}">neofetch --profile</tspan></text>
    <rect x="686" y="61" width="8" height="15" rx="1.5" fill="{t['cyan']}" class="cursor" />

    {''.join(rows_svg)}

    <line x1="350" y1="{divider_y}" x2="852" y2="{divider_y}" stroke="{t['divider']}" stroke-width="1" />

    <!-- Footer Status -->
    <circle cx="355" cy="394" r="4" fill="{t['green']}" />
    <text x="367" y="398" class="mono caption">ONLINE · shipping tiny engines, fast web &amp; agent tools</text>
  </g>

  <rect x="1" y="1" width="878" height="428" rx="12" fill="none" stroke="{t['border']}" stroke-width="1.5" />
</svg>
"""


def main() -> None:
    login = os.environ.get("GITHUB_USER", "focusonyoursite").strip()
    token = resolve_token()
    user = fetch_github_stats(login, token)
    metrics = build_metrics(user)

    root = Path(__file__).resolve().parent.parent
    assets_dir = root / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)

    for theme_name in ("dark", "light"):
        out_path = assets_dir / f"terminal-{theme_name}.svg"
        out_path.write_text(render_svg(theme_name, metrics), encoding="utf-8")
        print(f"Wrote {out_path}")


if __name__ == "__main__":
    main()
