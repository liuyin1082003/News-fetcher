#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
国外涉华深度信息抓取工具 v1.0
==============================

从外国智库 / Newsletter / 媒体抓取涉华深度内容，只存「标题 + 摘要 + 链接」元数据。
抓取在 GitHub Actions（海外服务器）执行，避免本地网络限制。

用法：
  python fetch_foreign.py                # 抓取最近 2 天
  python fetch_foreign.py --days 3       # 抓取最近 3 天
  python fetch_foreign.py --config xx.json

输出：
  写入 foreign_info/ 目录：
    - foreign_YYYY-MM-DD.json   当天数据
    - _probe_report.json        每个源的成功/失败探测报告
"""

import feedparser
import argparse
import json
import sys
import os
import re
import time
import threading
import urllib.request
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed

# ─── UTF-8 编码修复 ─────────────────────────────────
if sys.platform == "win32":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_CONFIG = os.path.join(SCRIPT_DIR, "foreign_sources.json")

USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"

CHINA_KEYWORDS = [
    "china", "chinese", "beijing", "shanghai", "xi jinping",
    "taiwan", "hong kong", "hongkong", "xinjiang", "uyghur", "uighur", "tibet",
    "south china sea", "belt and road", "macau", "macao",
    "huawei", "tiktok", "bytedance", "wechat", "ccp", "communist party",
    "pla", "people's liberation army", "renminbi", "yuan",
    "us-china", "china-us", "china-russia", "china-eu",
]


def _match_keyword(text, keyword):
    """短词用词边界匹配，长词用子串匹配，避免 pla 误伤 platform 等"""
    if len(keyword) <= 3:
        return bool(re.search(r"\b" + re.escape(keyword) + r"\b", text))
    return keyword in text


def is_china_related(text):
    """判断标题+摘要是否涉华"""
    t = text.lower()
    return any(_match_keyword(t, kw) for kw in CHINA_KEYWORDS)


def clean_html(text):
    """去除 HTML 标签，压缩空白"""
    text = re.sub(r"<[^>]+>", "", text or "")
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def cleanup_old_files(days=60):
    """删除 foreign_info/ 下超过 days 天的旧数据文件（按文件名里的日期判断）"""
    out_dir = os.path.join(SCRIPT_DIR, "foreign_info")
    if not os.path.isdir(out_dir):
        return
    cutoff = datetime.now() - timedelta(days=days)
    removed = 0
    for f in os.listdir(out_dir):
        m = re.match(r"foreign_(\d{4}-\d{2}-\d{2})\.json", f)
        if m:
            try:
                d = datetime.strptime(m.group(1), "%Y-%m-%d")
                if d < cutoff:
                    os.remove(os.path.join(out_dir, f))
                    removed += 1
                    print(f"  已删除旧数据: {f}", file=sys.stderr)
            except ValueError:
                pass
    if removed:
        print(f"清理 {removed} 个超过 {days} 天的旧文件", file=sys.stderr)


# Google News 源串行化：news.google.com 对同一 IP 并发请求会返回 429，
# 加锁 + 间隔，确保同一时刻只有一个 Google News 请求，其余源仍并发。
_GN_LOCK = threading.Lock()
_GN_DELAY = 2.0


def fetch_feed(name, url, days=2, china_focused=False):
    """抓取单个源。返回 (name, url, ok, items, error)"""
    if "news.google.com" in url:
        with _GN_LOCK:
            time.sleep(_GN_DELAY)
            return _do_fetch(name, url, days, china_focused)
    return _do_fetch(name, url, days, china_focused)


def _do_fetch(name, url, days, china_focused):
    """实际抓取逻辑（由 fetch_feed 调度，Google News 源已串行化）"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=25) as resp:
            content = resp.read()
        feed = feedparser.parse(content)

        items = []
        now = datetime.now()
        cutoff = now - timedelta(days=days)
        max_entries = 30

        for entry in feed.entries[:max_entries]:
            pub = entry.get("published_parsed") or entry.get("updated_parsed")
            pub_dt = None
            if pub:
                try:
                    pub_dt = datetime(*pub[:6])
                except (ValueError, TypeError):
                    pass

            title = (entry.get("title") or "").strip()
            link = entry.get("link") or "#"
            summary = clean_html(entry.get("summary") or entry.get("description") or "")[:800]

            # 捕获完整正文（Substack 等 feed 的 content 字段常含全文）
            content = ""
            content_list = entry.get("content")
            if content_list:
                try:
                    content = clean_html(content_list[0].get("value", ""))[:8000]
                except (IndexError, TypeError, AttributeError):
                    content = ""

            if not title:
                continue

            # 非中国专属源，按涉华关键词过滤
            if not china_focused and not is_china_related(title + " " + summary):
                continue

            items.append({
                "title": title,
                "link": link,
                "summary": summary,
                "content": content,
                "published": pub_dt.isoformat() if pub_dt else "",
            })

        return name, url, True, items, None

    except Exception as e:
        return name, url, False, [], str(e)


def main():
    parser = argparse.ArgumentParser(description="国外涉华深度信息抓取")
    parser.add_argument("--days", type=int, default=2, help="抓取最近 N 天（默认2）")
    parser.add_argument("--config", default=DEFAULT_CONFIG, help="源配置文件路径")
    args = parser.parse_args()

    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    sources = cfg.get("sources", [])

    # ── 滚动清理旧数据（保留 60 天）──
    cleanup_old_files(days=60)

    print(f"\n🌐 抓取 {len(sources)} 个国外信息源...", file=sys.stderr)

    results = {}
    all_items = []
    with ThreadPoolExecutor(max_workers=5) as ex:
        futures = {ex.submit(fetch_feed, s["name"], s["url"], args.days, s.get("china_focused", False)): s for s in sources}
        for fut in as_completed(futures):
            name, url, ok, items, err = fut.result()
            results[name] = {"url": url, "ok": ok, "count": len(items), "error": err}
            if ok and items:
                for it in items:
                    it["source"] = name
                    it["country"] = next((s["country"] for s in sources if s["name"] == name), "")
                all_items.extend(items)

    # ── 写入探测报告 + 当天数据 ──
    out_dir = os.path.join(SCRIPT_DIR, "foreign_info")
    os.makedirs(out_dir, exist_ok=True)

    ok_count = sum(1 for r in results.values() if r["ok"])
    report = {
        "generated": datetime.now().isoformat(),
        "total_sources": len(sources),
        "ok_sources": ok_count,
        "total_items": len(all_items),
        "results": results,
    }
    with open(os.path.join(out_dir, "_probe_report.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    today = datetime.now().strftime("%Y-%m-%d")
    with open(os.path.join(out_dir, f"foreign_{today}.json"), "w", encoding="utf-8") as f:
        json.dump({"date": today, "count": len(all_items), "items": all_items},
                  f, ensure_ascii=False, indent=2)

    # ── 控制台摘要 ──
    print(f"\n✅ {ok_count}/{len(sources)} 源成功，共 {len(all_items)} 条", file=sys.stderr)
    for name, r in sorted(results.items(), key=lambda x: -x[1]["count"]):
        status = "✅" if r["ok"] else "❌"
        err = f"  → {r['error']}" if r["error"] else ""
        print(f"  {status} {name}: {r['count']} 条{err}", file=sys.stderr)


if __name__ == "__main__":
    main()
