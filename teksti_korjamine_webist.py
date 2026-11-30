import time
import hashlib
from datetime import datetime, timezone
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup

START_URL = "https://www.epa.gov/natural-disasters/how-epa-responds-natural-disasters"   # <-- MUUDA
OUT_TXT = "kogu_tekst.txt"

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; TextCorpusCrawler/1.0)"}
TIMEOUT = 15
DELAY_SEC = 0.3
MAX_PAGES = 5000
MIN_WORDS = 30

SKIP_EXTENSIONS = {".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".zip", ".rar", ".7z", ".mp3", ".mp4"}
SKIP_PATH_CONTAINS = {"/wp-json/", "/api/", "/feed", "/rss"}

session = requests.Session()
session.headers.update(HEADERS)

BASE_DOMAIN = urlparse(START_URL).netloc


def is_internal(url: str) -> bool:
    p = urlparse(url)
    if p.scheme and p.scheme not in ("http", "https"):
        return False
    return (p.netloc == "") or (p.netloc == BASE_DOMAIN)


def should_skip(url: str) -> bool:
    p = urlparse(url)
    path = (p.path or "").lower()
    if any(bad in path for bad in SKIP_PATH_CONTAINS):
        return True
    if any(path.endswith(ext) for ext in SKIP_EXTENSIONS):
        return True
    return False


def normalize_ws(text: str) -> str:
    return " ".join(text.split())


def extract_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")

    title = soup.title.get_text(strip=True) if soup.title else ""

    # Eemalda müra
    for tag in soup(["script", "style", "noscript", "svg", "canvas"]):
        tag.decompose()
    for tag in soup.find_all(["nav", "footer", "header", "aside"]):
        tag.decompose()

    # Eelista <main>
    main = soup.find("main")
    if main:
        return title, normalize_ws(main.get_text(" ", strip=True))

    # Eelista <article>
    art = soup.find("article")
    if art:
        return title, normalize_ws(art.get_text(" ", strip=True))

    # Fallback: body
    body = soup.body
    if body:
        return title, normalize_ws(body.get_text(" ", strip=True))

    return title, ""


def fetch_html(url: str) -> str | None:
    r = session.get(url, timeout=TIMEOUT, allow_redirects=True)
    r.raise_for_status()
    ctype = (r.headers.get("Content-Type") or "").lower()
    if "text/html" not in ctype and "application/xhtml+xml" not in ctype:
        return None
    return r.text


def iter_links(html: str, base_url: str):
    soup = BeautifulSoup(html, "html.parser")
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if not href:
            continue
        full = urljoin(base_url, href)
        full, _ = urldefrag(full)  # eemalda #ankur
        yield full


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def write_block(out, url: str, title: str, text: str):
    out.write("\n" + "=" * 90 + "\n")
    out.write(f"URL: {url}\n")
    if title:
        out.write(f"TITLE: {title}\n")
    out.write(f"FETCHED_AT_UTC: {datetime.now(timezone.utc).isoformat()}\n")
    out.write("-" * 90 + "\n")
    out.write(text + "\n")


def main():
    visited = set()
    queued = set([START_URL])
    q = deque([START_URL])

    seen_hashes = set()
    fetched = 0
    saved = 0
    skipped_small = 0
    skipped_dupe = 0
    errors = 0

    with open(OUT_TXT, "w", encoding="utf-8") as out:
        out.write(f"START_URL: {START_URL}\n")
        out.write(f"BASE_DOMAIN: {BASE_DOMAIN}\n")
        out.write(f"STARTED_UTC: {datetime.now(timezone.utc).isoformat()}\n")

        while q and fetched < MAX_PAGES:
            url = q.popleft()
            queued.discard(url)

            if url in visited:
                continue
            visited.add(url)

            if not is_internal(url) or should_skip(url):
                continue

            try:
                print(f"Laen: {url}")
                html = fetch_html(url)
                fetched += 1
                if html is None:
                    continue

                title, text = extract_text(html)
                if not text:
                    continue

                words = text.split()
                if len(words) < MIN_WORDS:
                    skipped_small += 1
                else:
                    h = sha(text)
                    if h in seen_hashes:
                        skipped_dupe += 1
                    else:
                        seen_hashes.add(h)
                        write_block(out, url, title, text)
                        saved += 1

                for link in iter_links(html, url):
                    if link and is_internal(link) and (link not in visited) and (link not in queued) and not should_skip(link):
                        q.append(link)
                        queued.add(link)

                time.sleep(DELAY_SEC)

            except Exception as e:
                errors += 1
                print(f"❌ Viga {url}: {e}")

        out.write("\n" + "=" * 90 + "\n")
        out.write("SUMMARY\n")
        out.write(f"VISITED: {len(visited)}\n")
        out.write(f"FETCHED_HTML: {fetched}\n")
        out.write(f"SAVED_BLOCKS: {saved}\n")
        out.write(f"SKIPPED_SMALL: {skipped_small}\n")
        out.write(f"SKIPPED_DUPLICATES: {skipped_dupe}\n")
        out.write(f"ERRORS: {errors}\n")
        out.write(f"FINISHED_UTC: {datetime.now(timezone.utc).isoformat()}\n")

    print(f"✅ Valmis! Fail: {OUT_TXT}")


if __name__ == "__main__":
    main()
