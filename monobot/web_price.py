"""Safe public web product & price extractor (SSRF-protected, no cookies, no CAPTCHA bypass)."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from fastapi import HTTPException

PRICE_RE = re.compile(r"(?P<sym>[$€£])\s?(?P<amt>\d{1,5}(?:[.,]\d{2})?)|(?P<amt2>\d{1,5}(?:[.,]\d{2})?)\s?(?P<sym2>[$€£]|EUR|USD|GBP)")


def validate_public_url(url: str) -> str:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise HTTPException(422, "Only public http:// or https:// URLs are allowed")
    host = parsed.hostname.lower()
    if host in ("localhost", "localhost.localdomain") or host.endswith(".local"):
        raise HTTPException(422, "Private or local addresses are blocked")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        raise HTTPException(422, f"Could not resolve hostname: {host}")
    for info in infos:
        ip_str = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved:
                raise HTTPException(422, "Private or loopback IP addresses are blocked")
        except ValueError:
            continue
    return raw


class _MetaParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.meta: dict[str, str] = {}
        self.json_ld: list[str] = []
        self._in_title = False
        self._in_ld = False
        self._buf: list[str] = []
        self.title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        d = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (d.get("property") or d.get("name") or "").lower().strip()
            val = d.get("content", "").strip()
            if key and val and key not in self.meta:
                self.meta[key] = val
        elif tag == "title":
            self._in_title = True
            self._buf = []
        elif tag == "script" and "ld+json" in d.get("type", "").lower():
            self._in_ld = True
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_title or self._in_ld:
            self._buf.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "title" and self._in_title:
            self.title = " ".join("".join(self._buf).split())
            self._in_title = False
        elif tag == "script" and self._in_ld:
            self.json_ld.append("".join(self._buf).strip())
            self._in_ld = False


def _extract_from_json_ld(blocks: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in blocks:
        try:
            data = json.loads(raw)
        except Exception:
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if node.get("@type") == "Product" or "offers" in node:
                if node.get("name") and not out.get("title"):
                    out["title"] = str(node["name"])
                img = node.get("image")
                if isinstance(img, list) and img:
                    img = img[0]
                if isinstance(img, str) and not out.get("image"):
                    out["image"] = img
                offers = node.get("offers")
                if isinstance(offers, list) and offers:
                    offers = offers[0]
                if isinstance(offers, dict):
                    if offers.get("price") is not None and not out.get("price"):
                        out["price"] = str(offers["price"])
                    if offers.get("priceCurrency") and not out.get("currency"):
                        out["currency"] = str(offers["priceCurrency"])
    return out


def fetch_product_price(url: str) -> dict[str, Any]:
    from urllib.parse import urljoin

    safe_url = validate_public_url(url)
    try:
        with httpx.Client(timeout=8.0, follow_redirects=False) as client:
            cur_url = safe_url
            resp = None
            for _ in range(5):
                resp = client.get(
                    cur_url,
                    headers={
                        "User-Agent": "Mozilla/5.0 (compatible; Monobot/1.0)",
                        "Accept": "text/html,application/xhtml+xml",
                    },
                )
                if resp.is_redirect and resp.headers.get("location"):
                    cur_url = validate_public_url(urljoin(cur_url, resp.headers["location"]))
                    continue
                break
            assert resp is not None
            if resp.status_code >= 400:
                raise HTTPException(502, f"Target site returned HTTP {resp.status_code}")
            html = resp.text[:1_000_000]
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"Could not fetch product page: {exc}") from exc

    parser = _MetaParser()
    parser.feed(html)
    parser.close()

    ld = _extract_from_json_ld(parser.json_ld)
    m = parser.meta
    title = ld.get("title") or m.get("og:title") or parser.title or urlparse(safe_url).hostname or "Product"
    image = ld.get("image") or m.get("og:image") or ""
    if image:
        image = urljoin(safe_url, image)
    description = (m.get("og:description") or m.get("description") or "")[:240]
    site_name = m.get("og:site_name") or urlparse(safe_url).hostname or ""

    price = ld.get("price") or m.get("product:price:amount") or m.get("og:price:amount") or ""
    currency = ld.get("currency") or m.get("product:price:currency") or m.get("og:price:currency") or ""

    # Clean fallback: scan visible HTML snippet for standard price pattern (e.g. £51.77, $19.99, €29.00)
    if not price:
        match = PRICE_RE.search(re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", " ", html, flags=re.I))
        if match:
            price = match.group("amt") or match.group("amt2") or ""
            sym = match.group("sym") or match.group("sym2") or ""
            currency = {"$": "USD", "€": "EUR", "£": "GBP"}.get(sym, sym or currency)

    return {
        "url": safe_url,
        "title": title.strip()[:160],
        "site_name": site_name.strip()[:80],
        "description": description.strip(),
        "image": image,
        "price": price,
        "currency": currency,
    }
