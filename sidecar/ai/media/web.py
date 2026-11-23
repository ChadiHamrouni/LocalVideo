"""Web research for the agent.

- Text search: Tavily (langchain-tavily) when an API key is set in Settings; otherwise metasearch over
  public engines via ddgs (often throttled for automated queries).
- Page reading: fetched directly, main text extracted with trafilatura.
- Photos: Openverse (openly licensed images), filtered to licenses that allow commercial use and
  modification, each with a ready credit line.

Only search words and downloads leave the machine; nothing from the project is sent.
"""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlparse

import httpx
import trafilatura
from ddgs import DDGS

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
STOP = set("the a an and or of for to in on with by is are was be it its this that what which how who does do can from about at as".split())


def domain(url: str) -> str:
    try:
        return urlparse(url).hostname.removeprefix("www.")  # type: ignore[union-attr]
    except Exception:
        return url


# ---------------------------------------------------------------- text search
# Public engines rate-limit automated queries unpredictably, so try several in turn: "auto" lets ddgs
# pick (Bing, Google, DuckDuckGo, Brave...), then the engines that answer most reliably.
BACKENDS = ("auto", "bing", "google", "duckduckgo")


ENV_FILE = Path(__file__).resolve().parents[3] / ".env"


def tavily_key(settings_key: str = "") -> str:
    """Settings field first, then the TAVILY_API_KEY environment variable, then the project's .env file
    (either `TAVILY_API_KEY=tvly-...` or just the bare key on a line)."""
    if settings_key.strip():
        return settings_key.strip()
    if os.environ.get("TAVILY_API_KEY", "").strip():
        return os.environ["TAVILY_API_KEY"].strip()
    try:
        for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("TAVILY_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
            if line.startswith("tvly-"):
                return line
    except OSError:
        pass
    return ""


def _tavily(query: str, n: int, key: str) -> list[dict]:
    from langchain_tavily import TavilySearch

    r = TavilySearch(max_results=n, topic="general", tavily_api_key=key).invoke({"query": query})
    if isinstance(r, str):
        raise RuntimeError(f"Tavily: {r[:200]}")
    if r.get("error"):
        raise RuntimeError(f"Tavily: {r['error']}")
    return [{"title": x.get("title", ""), "url": x["url"], "snippet": x.get("content", "")} for x in r.get("results", []) if x.get("url")]


def search(query: str, n: int = 5, settings_key: str = "") -> list[dict]:
    key = tavily_key(settings_key)
    if key:
        return _tavily(query, n, key)
    last: Exception | None = None
    for backend in BACKENDS:
        try:
            rows = DDGS().text(query, max_results=n, backend=backend) or []
        except Exception as e:  # DDGSException("No results found.") when an engine refuses
            last = e
            continue
        out = [{"title": r.get("title", ""), "url": r.get("href", ""), "snippet": r.get("body", "")} for r in rows if r.get("href")]
        if out:
            return out
    if last:
        raise RuntimeError(f"no search engine answered ({last}). Add a free Tavily key in Settings for reliable search")
    return []


# ---------------------------------------------------------------- pages
def terms(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9][a-z0-9.+-]*", text.lower()) if w not in STOP and len(w) > 1]


def read_page(url: str, focus: str = "", max_chars: int = 1800) -> str:
    """Main text of a page; with `focus`, the passages that mention the focus terms most (in page order)."""
    r = httpx.get(url, headers={"user-agent": UA, "accept-language": "en"}, timeout=12, follow_redirects=True)
    r.raise_for_status()
    text = trafilatura.extract(r.text, url=url, include_tables=True, favor_recall=True) or ""
    if not text:
        return ""
    if not focus or len(text) <= max_chars:
        return text[:max_chars]
    want = set(terms(focus))
    parts = [x.strip() for x in re.split(r"\n+|(?<=[.!?])\s+", text) if x.strip()]
    scored = sorted(range(len(parts)), key=lambda i: -sum(1 for w in terms(parts[i]) if w in want))
    keep: list[int] = []
    size = 0
    for i in scored:
        if size + len(parts[i]) > max_chars:
            continue
        keep.append(i)
        size += len(parts[i]) + 1
    return " ".join(parts[i] for i in sorted(keep))


# ---------------------------------------------------------------- photos (Openverse)
OPENVERSE = "https://api.openverse.org/v1/images/"
LICENSES = {"cc0": "CC0", "pdm": "Public Domain Mark", "by": "CC BY", "by-sa": "CC BY-SA"}
ASPECT = {"landscape": "wide", "portrait": "tall", "square": "square"}


def _short_title(t: str) -> str:
    t = re.sub(r"[-_]+", " ", t or "").strip()
    t = re.sub(r"\s+\d{4,}.*$", "", t)  # drop trailing stock ids ("... 846852 pxhere")
    return t[:60] or "Untitled"


def _decode(s: str) -> str:
    """Some providers send URL-encoded names ("Kai%20Oberh%E4user")."""
    if "%" not in s:
        return s
    try:
        return unquote(s, errors="strict")
    except UnicodeDecodeError:
        return unquote(s, encoding="latin-1")


def find_images(query: str, n: int = 6, orientation: str | None = None, page: int = 1) -> list[dict]:
    """Openly licensed photos that allow commercial use and modification, large enough for 1080p."""
    params = {"q": query, "license_type": "commercial,modification", "page_size": 20, "page": page, "mature": "false", "category": "photograph"}
    if orientation in ASPECT:
        params["aspect_ratio"] = ASPECT[orientation]
    r = httpx.get(OPENVERSE, params=params, headers={"user-agent": "LocalReel/0.1 (desktop video editor)"}, timeout=20)
    r.raise_for_status()
    out: list[dict] = []
    for x in r.json().get("results", []):
        w, h = x.get("width") or 0, x.get("height") or 0
        if w and w < 800:
            continue
        if (x.get("filetype") or "jpg").lower() not in ("jpg", "jpeg", "png", "webp"):
            continue
        # Wikimedia answers anonymous automated downloads with 429 (its policy wants contact details in
        # the User-Agent), so those files would fail to import.
        if "upload.wikimedia.org" in x["url"]:
            continue
        lic = f"{LICENSES.get(x.get('license', ''), (x.get('license') or '').upper())} {x.get('license_version') or ''}".strip()
        title = _short_title(x.get("title", ""))
        creator = _decode(x.get("creator") or "").strip()
        provider = (x.get("source") or x.get("provider") or "").replace("_", " ")
        credit = f'Photo: "{title}"' + (f" by {creator[:40]}" if creator else "") + f", {lic}" + (f", via {provider}" if provider else "")
        out.append({
            # Previews come from the file itself (already ~1000 px), not Openverse's thumbnail endpoint,
            # which would use up its anonymous rate limit (20 requests a minute).
            "title": title, "url": x["url"], "thumbnail": x["url"], "width": w, "height": h,
            "license": lic, "creator": creator, "provider": provider, "source": x.get("foreign_landing_url") or x["url"], "credit": credit,
        })
        if len(out) >= n:
            break
    return out


def thumbnail_b64(url: str) -> str:
    r = httpx.get(url, headers={"user-agent": "LocalReel/0.1 (desktop video editor)"}, timeout=15, follow_redirects=True)
    r.raise_for_status()
    return base64.b64encode(r.content).decode()
