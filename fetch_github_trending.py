#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub 热门项目每日抓取

1) 爬 https://github.com/trending  → 当日 Trending 榜（含 stars today）
2) GitHub Search API → 近 7 天新建、按 star 排序的高关注仓库（"新爆款"）

产物：
  github_trending/YYYY-MM-DD.json  当日快照
  github_trending/registry.json    跨天累计（first_seen / last_seen / days_seen / 星数轨迹）

用法：
  python fetch_github_trending.py [--date YYYY-MM-DD] [--out-dir github_trending]
环境变量：
  GITHUB_TOKEN  可选，Actions 里自动提供，用于 Search API 认证
"""
import argparse
import datetime
import html as html_lib
import json
import os
import re
import sys
import time

import requests

try:  # Windows 控制台默认 GBK，emoji 会崩；强制 UTF-8 输出
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

UA ="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
BJ = datetime.timezone(datetime.timedelta(hours=8))


def beijing_today():
    return datetime.datetime.now(BJ).date()


def parse_int(s):
    digits = re.sub(r"[^\d]", "", s or "")
    return int(digits) if digits else None


def clean_text(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    return html_lib.unescape(re.sub(r"\s+", " ", s)).strip()


def get_with_retry(session, url, tries=3, **kw):
    last = None
    for i in range(tries):
        try:
            r = session.get(url, timeout=30, **kw)
            r.raise_for_status()
            return r
        except Exception as e:
            last = e
            if i < tries - 1:
                time.sleep(2 * (i + 1))
    raise last


def fetch_trending(session):
    """爬 GitHub Trending 页面，解析当日趋势榜"""
    r = get_with_retry(session, "https://github.com/trending")
    html = r.text
    out = []
    for block in html.split('<article class="Box-row">')[1:]:
        art = block.split("</article>")[0]

        hm = re.search(r"<h2[^>]*>(.*?)</h2>", art, re.S)
        if not hm:
            continue
        rm = re.search(r'href="/([^"/?#]+/[^"/?#]+)"', hm.group(1))
        if not rm:
            continue
        repo = rm.group(1).strip("/")

        dm = re.search(r'<p[^>]*class="col-9[^"]*"[^>]*>(.*?)</p>', art, re.S)
        desc = clean_text(dm.group(1)) if dm else ""

        lm = re.search(r'itemprop="programmingLanguage">([^<]+)<', art)
        lang = lm.group(1).strip() if lm else ""

        sm = re.search(
            r'href="/' + re.escape(repo) + r'/stargazers"[^>]*>(.*?)</a>', art, re.S
        )
        stars = parse_int(clean_text(sm.group(1))) if sm else None

        fm = re.search(
            r'href="/' + re.escape(repo) + r'/forks"[^>]*>(.*?)</a>', art, re.S
        )
        forks = parse_int(clean_text(fm.group(1))) if fm else None

        txt = clean_text(art)
        tm = re.search(r"([\d,]+)\s+stars?\s+today", txt)
        stars_today = parse_int(tm.group(1)) if tm else None

        out.append(
            {
                "repo": repo,
                "url": "https://github.com/" + repo,
                "desc": desc,
                "lang": lang,
                "stars": stars,
                "forks": forks,
                "stars_today": stars_today,
            }
        )
    return out


def fetch_rising(session, date_str, days=7, min_stars=50, per_page=30):
    """Search API：近 N 天新建、星数 ≥ min_stars 的仓库，按 star 降序"""
    since = (datetime.date.fromisoformat(date_str) - datetime.timedelta(days=days)).isoformat()
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    params = {
        "q": f"created:>{since} stars:>={min_stars}",
        "sort": "stars",
        "order": "desc",
        "per_page": per_page,
    }
    r = get_with_retry(
        session, "https://api.github.com/search/repositories", headers=headers, params=params
    )
    items = r.json().get("items", [])
    out = []
    for it in items:
        out.append(
            {
                "repo": it.get("full_name", ""),
                "url": it.get("html_url", ""),
                "desc": (it.get("description") or "").strip(),
                "lang": it.get("language") or "",
                "stars": it.get("stargazers_count"),
                "forks": it.get("forks_count"),
                "created": (it.get("created_at") or "")[:10],
                "topics": (it.get("topics") or [])[:5],
            }
        )
    return out


def update_registry(reg_path, date_str, trending, rising):
    reg = {"updated": "", "repos": {}}
    if os.path.exists(reg_path):
        try:
            with open(reg_path, encoding="utf-8") as f:
                reg = json.load(f)
        except Exception as e:
            print(f"⚠️ registry 读取失败，重建: {e}")
    repos = reg.setdefault("repos", {})

    def touch(item, src):
        name = item["repo"]
        if not name:
            return
        rec = repos.setdefault(
            name,
            {
                "url": item.get("url", "https://github.com/" + name),
                "first_seen": date_str,
                "days_seen": 0,
                "src": [],
                "stars_history": {},
            },
        )
        if item.get("desc"):
            rec["desc"] = item["desc"]
        if item.get("lang"):
            rec["lang"] = item["lang"]
        if item.get("url"):
            rec["url"] = item["url"]
        hist = rec.setdefault("stars_history", {})
        if date_str not in hist:
            rec["days_seen"] = rec.get("days_seen", 0) + 1
        if item.get("stars") is not None:
            hist[date_str] = item["stars"]
        if src not in rec.setdefault("src", []):
            rec["src"].append(src)
        if src == "trending" and item.get("stars_today") is not None:
            rec["stars_today_max"] = max(rec.get("stars_today_max") or 0, item["stars_today"])
        if date_str > rec.get("last_seen", ""):
            rec["last_seen"] = date_str

    for it in trending:
        touch(it, "trending")
    for it in rising:
        touch(it, "rising")

    # 星数轨迹只保留最近 120 天，防文件无限膨胀
    cutoff = (
        datetime.date.fromisoformat(date_str) - datetime.timedelta(days=120)
    ).isoformat()
    for rec in repos.values():
        hist = rec.get("stars_history", {})
        rec["stars_history"] = {k: v for k, v in hist.items() if k >= cutoff}

    reg["updated"] = date_str
    with open(reg_path, "w", encoding="utf-8") as f:
        json.dump(reg, f, ensure_ascii=False, indent=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="日期 YYYY-MM-DD，默认北京时间今天")
    ap.add_argument("--out-dir", default="github_trending")
    args = ap.parse_args()

    date_str = args.date or beijing_today().isoformat()
    os.makedirs(args.out_dir, exist_ok=True)

    session = requests.Session()
    session.headers.update({"User-Agent": UA})

    trending, rising = [], []
    try:
        trending = fetch_trending(session)
        print(f"✅ Trending: {len(trending)} 条")
    except Exception as e:
        print(f"⚠️ Trending 抓取失败: {e}")
    try:
        rising = fetch_rising(session, date_str, days=7, min_stars=50, per_page=30)
        print(f"✅ Rising(近7天新星): {len(rising)} 条")
    except Exception as e:
        print(f"⚠️ Rising 抓取失败: {e}")

    if not trending and not rising:
        print("❌ 两类抓取全部失败")
        return 1

    day_path = os.path.join(args.out_dir, f"{date_str}.json")
    payload = {
        "date": date_str,
        "generated_at": datetime.datetime.now(BJ).strftime("%Y-%m-%d %H:%M:%S"),
        "trending": trending,
        "rising": rising,
    }
    with open(day_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    update_registry(os.path.join(args.out_dir, "registry.json"), date_str, trending, rising)
    print(f"✅ 已写入 {day_path}")
    if trending:
        t0 = trending[0]
        print(f"   榜首: {t0['repo']} ★{t0['stars']} (+{t0['stars_today']} today)")
    if rising:
        r0 = rising[0]
        print(f"   新星榜首: {r0['repo']} ★{r0['stars']} 建于 {r0['created']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
