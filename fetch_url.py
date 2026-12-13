# -*- coding: utf-8 -*-
"""补遗全文抓取：读取请求文件里的 URL，抓取并提取正文，存到 foreign_info/fulltext/"""
import json, os, re, html, hashlib, urllib.request, sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REQUEST_FILE = os.path.join(SCRIPT_DIR, "foreign_info", "_fulltext_request.json")
OUT_DIR = os.path.join(SCRIPT_DIR, "foreign_info", "fulltext")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def extract_text(raw):
    """从 HTML 提取正文文本"""
    raw = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    # 优先取 <article>，其次正文容器
    m = re.search(r"<article[^>]*>(.*?)</article>", raw, re.S | re.I)
    if not m:
        m = re.search(
            r'class="[^"]*(?:entry-content|post-content|article-content|article-body|single-content)[^"]*"[^>]*>(.*?)</(?:div|section|article)>',
            raw, re.S | re.I,
        )
    if m:
        raw = m.group(1)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def main():
    if not os.path.exists(REQUEST_FILE):
        print("无请求文件，跳过", file=sys.stderr)
        return
    req = json.load(open(REQUEST_FILE, encoding="utf-8"))
    url = req["url"]
    title = req.get("title", "")

    r = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(r, timeout=30) as resp:
        raw = resp.read().decode("utf-8", errors="replace")

    text = extract_text(raw)
    os.makedirs(OUT_DIR, exist_ok=True)
    slug = hashlib.md5(url.encode()).hexdigest()[:12]
    out = os.path.join(OUT_DIR, slug + ".txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(title + "\n\n" + text[:20000])

    os.remove(REQUEST_FILE)
    print(f"OK: {len(text)} chars -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
