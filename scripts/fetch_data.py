#!/usr/bin/env python3
"""Fetch featured-repo stats (GitHub API) into data/repos.json and, when SHOW_ACTIVITY is true,
scrape the public contributions calendar into data/contributions.json."""
import json, os, re, sys
from collections import defaultdict
from datetime import date
from pathlib import Path

import requests
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
sys.path.insert(0, str(ROOT / "scripts"))
from render_readme_cards import featured  # noqa: E402  (one definition of which repos are featured)


def gh(path):
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    r = requests.get(f"https://api.github.com{path}", headers=headers, timeout=30)
    r.raise_for_status()
    return r.json()


def fetch_repos(p):
    path = DATA / "repos.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    out = {}
    for r in featured(p):
        full = r["name"] if "/" in r["name"] else f"{p['github_username']}/{r['name']}"
        try:
            meta, langs = gh(f"/repos/{full}"), gh(f"/repos/{full}/languages")
        except requests.RequestException as e:   # keep yesterday's numbers rather than blank a card
            print(f"could not fetch {full}: {e}", file=sys.stderr)
            if r["name"] in old:
                out[r["name"]] = old[r["name"]]
            continue
        out[r["name"]] = {"html_url": meta["html_url"], "description": meta.get("description") or "",
                          "topics": meta.get("topics", []), "languages": langs,
                          "stars": meta["stargazers_count"], "pushed_at": meta["pushed_at"]}
    path.write_text(json.dumps(out, indent=2) + "\n")


def streaks(days):
    longest = run = 0
    for d in days:
        run = run + 1 if d["count"] else 0
        longest = max(longest, run)
    current, tail = 0, days[:-1] if days and not days[-1]["count"] else days   # today may not have started
    for d in reversed(tail):
        if not d["count"]:
            break
        current += 1
    return current, longest


def fetch_contributions(user):
    html = requests.get(f"https://github.com/users/{user}/contributions", timeout=30)
    html.raise_for_status()
    soup = BeautifulSoup(html.text, "html.parser")
    tips = {t.get("for"): t.get_text(" ", strip=True) for t in soup.select("tool-tip")}
    days = []
    for td in soup.select("td.ContributionCalendar-day[data-date]"):
        m = re.match(r"(\d+|No) contributions?", tips.get(td.get("id"), ""))
        days.append({"date": td["data-date"], "count": int(m[1]) if m and m[1] != "No" else 0,
                     "level": int(td.get("data-level", 0))})
    if not days:
        raise SystemExit("no contribution days found; GitHub's calendar markup may have changed")
    days = [d for d in sorted(days, key=lambda d: d["date"]) if d["date"] <= date.today().isoformat()]
    monthly = defaultdict(int)
    for d in days:
        monthly[d["date"][:7]] += d["count"]
    current, longest = streaks(days)
    best = max(days, key=lambda d: d["count"])
    out = {"days": days, "current_streak": current, "longest_streak": longest,
           "best_day": {"date": best["date"], "count": best["count"]}, "monthly": dict(monthly)}
    (DATA / "contributions.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    assert streaks([{"count": c} for c in (1, 1, 0, 2, 3, 0)]) == (2, 2)
    assert streaks([{"count": c} for c in (3, 0, 1, 1, 1)]) == (3, 3)
    profile = json.loads((DATA / "profile.json").read_text(encoding="utf-8"))
    fetch_repos(profile)
    if profile.get("SHOW_ACTIVITY"):
        fetch_contributions(profile["github_username"])
