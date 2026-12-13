# -*- coding: utf-8 -*-
"""补遗全文抓取：抓取 URL 的正文（HTML 或 PDF），存到 foreign_info/fulltext/"""
import json, os, re, html, hashlib, urllib.request, sys
from urllib.parse import urljoin

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REQUEST_FILE = os.path.join(SCRIPT_DIR, "foreign_info", "_fulltext_request.json")
OUT_DIR = os.path.join(SCRIPT_DIR, "foreign_info", "fulltext")

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"


def extract_html_text(raw):
    raw = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw, flags=re.S | re.I)
    m = re.search(r"<article[^>]*>(.*?)</article>", raw, re.S | re.I)
    if not m:
        m = re.search(
            r'class="[^"]*(?:entry-content|post-content|article-content|article-body|single-content|field-body)[^"]*"[^>]*>(.*?)</(?:div|section|article)>',
            raw, re.S | re.I,
        )
    if m:
        raw = m.group(1)
    text = re.sub(r"<[^>]+>", " ", raw)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def extract_pdf_text(data):
    import fitz  # pymupdf
    doc = fitz.open(stream=data, filetype="pdf")
    return "\n".join(page.get_text() for page in doc)


def fetch(url):
    r = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(r, timeout=40) as resp:
        ctype = resp.headers.get("Content-Type", "")
        data = resp.read()
    if "application/pdf" in ctype or url.lower().split("?")[0].endswith(".pdf"):
        return extract_pdf_text(data)
    raw = data.decode("utf-8", errors="replace")
    text = extract_html_text(raw)
    # HTML 正文太短，尝试找 PDF 链接
    if len(text) < 200:
        m = re.search(r'href="([^"]+\.pdf[^"]*)"', raw, re.I)
        if m:
            pdf_url = urljoin(url, m.group(1))
            with urllib.request.urlopen(urllib.request.Request(pdf_url, headers={"User-Agent": UA}), timeout=40) as resp2:
                pdf_data = resp2.read()
            return extract_pdf_text(pdf_data)
    return text


def main():
    if not os.path.exists(REQUEST_FILE):
        print("无请求文件，跳过", file=sys.stderr)
        return
    req = json.load(open(REQUEST_FILE, encoding="utf-8"))
    url = req["url"]
    title = req.get("title", "")

    text = fetch(url)
    os.makedirs(OUT_DIR, exist_ok=True)
    slug = hashlib.md5(url.encode()).hexdigest()[:12]
    out = os.path.join(OUT_DIR, slug + ".txt")
    with open(out, "w", encoding="utf-8") as f:
        f.write(title + "\n\n" + text[:30000])

    os.remove(REQUEST_FILE)
    print(f"OK: {len(text)} chars -> {out}", file=sys.stderr)


if __name__ == "__main__":
    main()
