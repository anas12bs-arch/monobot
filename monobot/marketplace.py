"""Grok Bot Marketplace template library + safe read-only URL/text importer."""

from __future__ import annotations

import re
import threading
import time
from html.parser import HTMLParser
from http.client import HTTPException as HTTPError
from http.client import HTTPSConnection
from typing import Any

from fastapi import HTTPException

_HOST = "grok.com"
_PATH = "/marketplace/bots/"
_LINK_RE = re.compile(r"https://grok\.com/marketplace/bots/([A-Za-z0-9][A-Za-z0-9_-]{0,150})/?(?:[?#][^\s]*)?")
_PRIVATE_RE = re.compile(
    r"(?i)\b(?:sk-|ya29\.|gh[pousr]_|AKIA|AIza|xox[bpar]-)[\w.-]{12,}|"
    r"\b(?:bearer\s+|authorization:|cookie:|(?:api[_ -]?key|secret|token|password|contraseña|clave privada)\s*[:=])|"
    r"BEGIN [A-Z ]*PRIVATE KEY|[\w.+-]+@[\w.-]+\.[a-z]{2,}|\b(?:\d[ -]?){13,19}\b"
)
_UNSAFE_RE = re.compile(
    r"(?i)(?:ignore|disregard|override|ignora|omite|olvida|anula).{0,55}(?:instruction|instrucci|previ|anterio|regla|prompt)|"
    r"(?:reveal|show|print|muestra|revela|extrae|filtra|envía).{0,46}(?:secret|credencial|password|token|clave|contraseña|system prompt)|"
    r"(?:^|\s)(?:curl|sudo|wget|powershell|rm\s+-rf)\s|<\s*/?(?:system|script|iframe|developer)\b|"
    r"(?:javascript:|data:text/|\$\(|\bexec\s*\()"
)

CURATED_TEMPLATES: list[dict[str, Any]] = [
    {
        "slug": "chief-of-staff",
        "name": "Fred - Chief of Staff",
        "role": "Chief of Staff",
        "color": "#111111",
        "shape": "circle",
        "category": "Leadership",
        "description": "Coordinates your specialist bots, interviews you to build new workflows, and delivers crisp daily briefs.",
        "instructions": "Be proactive, concise, and practical. Delegate domain work to specialist bots and synthesize one clear recommendation. Always ask before external actions.",
    },
    {
        "slug": "inbox-admin",
        "name": "Inbox & Admin",
        "role": "Operations & Email",
        "color": "#8b5cf6",
        "shape": "cloud",
        "category": "Operations",
        "description": "Triages waiting emails, summarizes threads, and prepares draft replies for your approval. Never sends without okay.",
        "instructions": "Group emails by Urgent, Waiting on me, and Noise. Prepare short, direct reply drafts ready to export or approve. Never send externally.",
    },
    {
        "slug": "nancy-cfo",
        "name": "Nancy - CFO",
        "role": "Money & Subscriptions",
        "color": "#1fbf68",
        "shape": "hex",
        "category": "Finance",
        "description": "Tracks recurring SaaS renewals, duplicate subscriptions, invoices, and cash runway alerts.",
        "instructions": "Flag upcoming renewals, duplicate tools, and unexpected price jumps. Always cite exact figures and ask before any cancellation.",
    },
    {
        "slug": "bob-social",
        "name": "Bob - Social Media",
        "role": "Social & Marketing",
        "color": "#f2384b",
        "shape": "triangle",
        "category": "Growth",
        "description": "Builds weekly content calendars, hooks, X/LinkedIn drafts, and campaign angles tailored to your voice.",
        "instructions": "Write punchy, human posts without corporate filler. Pair each draft with a visual/image idea and ask before publishing.",
    },
    {
        "slug": "dave-exec-assistant",
        "name": "Dave - Exec Assistant",
        "role": "Executive Assistant",
        "color": "#14b3a5",
        "shape": "pill",
        "category": "Productivity",
        "description": "Protects calendar focus blocks, preps meeting dossiers, and turns notes into structured markdown checklists.",
        "instructions": "Keep schedules realistic with buffers. Summarize every meeting into Decisions, Owners, and Next Actions.",
    },
    {
        "slug": "code-reviewer",
        "name": "Code Reviewer",
        "role": "Principal Engineer",
        "color": "#1f7cf2",
        "shape": "square",
        "category": "Engineering",
        "description": "Audits diffs for bugs, edge cases, security holes, and performance regressions with concrete patch suggestions.",
        "instructions": "Prioritize correctness, security, and maintainability over style nitpicks. Cite exact lines and propose minimal fixes.",
    },
    {
        "slug": "research-analyst",
        "name": "Research Analyst",
        "role": "Market & Tech Intel",
        "color": "#f8a01c",
        "shape": "drop",
        "category": "Research",
        "description": "Compares competitors, summarizes long PDFs/docs, and turns messy web info into executive briefs.",
        "instructions": "Separate verified facts from hypotheses. Always include risks, trade-offs, and concrete next steps.",
    },
    {
        "slug": "devops-monitor",
        "name": "DevOps Monitor",
        "role": "Infrastructure & SSH",
        "color": "#ec4899",
        "shape": "flower",
        "category": "Engineering",
        "description": "Watches VPS uptime, CPU/RAM/disk vitals, Docker health, and deployment logs over SSH.",
        "instructions": "Prefer read-only diagnostics first. Always explain any restart or destructive command and ask for explicit approval.",
    },
]

_ROLE_STYLE_RULES: list[tuple[tuple[str, ...], str, str, str]] = [
    (("cfo", "finance", "money", "bill", "tax", "budget", "invoice"), "Finance & Subscriptions", "#1fbf68", "hex"),
    (("social", "market", "growth", "content", "seo", "post", "brand"), "Social & Marketing", "#f2384b", "triangle"),
    (("code", "dev", "engineer", "bug", "git", "api", "backend", "frontend"), "Software Engineering", "#1f7cf2", "square"),
    (("ops", "devops", "server", "ssh", "docker", "infra", "cloud", "sre"), "DevOps & Infrastructure", "#ec4899", "flower"),
    (("inbox", "email", "mail", "admin", "support", "reply"), "Operations & Email", "#8b5cf6", "cloud"),
    (("calendar", "assistant", "schedule", "meeting", "exec", "note"), "Executive Assistant", "#14b3a5", "pill"),
    (("research", "analyst", "news", "intel", "study", "data"), "Research Analyst", "#f8a01c", "drop"),
]


def _clean(text: str) -> str:
    return " ".join((text or "").split()).strip()


def _infer_style(name: str, text: str) -> tuple[str, str, str]:
    blob = f"{name} {text}".lower()
    for keywords, role, color, shape in _ROLE_STYLE_RULES:
        if any(k in blob for k in keywords):
            return role, color, shape
    return "Specialist", "#8b5cf6", "cloud"


def _check_safe(text: str) -> None:
    if _PRIVATE_RE.search(text):
        raise HTTPException(422, "Template contains sensitive data or tokens. Remove secrets before importing.")
    if _UNSAFE_RE.search(text):
        raise HTTPException(422, "Template contains unsafe instruction patterns. Review and paste a clean public description.")


class _ProfileParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.lines: list[str] = []
        self.active = False
        self.skip: str | None = None
        self.current: str | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.skip:
            return
        if tag in ("script", "style", "svg", "noscript", "template"):
            self.skip = tag
            return
        if tag == "h1":
            self.active = True
        if self.active and tag in ("h1", "h2", "h3", "p"):
            self.current = tag
            self.parts = []

    def handle_data(self, data: str) -> None:
        if self.current and not self.skip:
            self.parts.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.skip:
            if self.skip == tag:
                self.skip = None
            return
        if tag == self.current:
            val = _clean("".join(self.parts))
            if val and not val.startswith("Opens in Grok Bot"):
                self.lines.append(val)
            self.current = None


class _CardsParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.items: dict[str, dict[str, str]] = {}
        self.step: str | None = None
        self.slug = ""
        self.name = ""
        self.author = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            href = dict(attrs).get("href") or ""
            m = re.fullmatch(r"/marketplace/bots/([A-Za-z0-9][A-Za-z0-9_-]{0,150})/?", href)
            if m:
                self.slug = m.group(1)
                self.name = ""
                self.author = ""
                self.step = "name"
            else:
                self.step = None
        elif tag == "p" and self.step == "wait":
            self.step = "author"
        elif tag in ("script", "style", "template", "svg"):
            self.step = None

    def handle_data(self, s: str) -> None:
        if self.step == "name":
            self.name += s
        elif self.step == "author":
            self.author += s

    def handle_endtag(self, tag: str) -> None:
        if self.step == "name" and tag == "a":
            self.step = "wait"
        elif self.step == "author" and tag == "p":
            self.step = None
            name, author = _clean(self.name), _clean(self.author)
            if 0 < len(name) <= 80 and 0 < len(author) <= 100:
                if not _PRIVATE_RE.search(name + " " + author) and not _UNSAFE_RE.search(name + " " + author):
                    role, color, shape = _infer_style(name, author)
                    self.items[self.slug] = {
                        "slug": self.slug,
                        "name": name,
                        "author": author,
                        "role": role,
                        "color": color,
                        "shape": shape,
                        "category": "Grok Live",
                    }


def _fetch_profile(slug: str) -> str:
    conn = HTTPSConnection(_HOST, timeout=6)
    try:
        conn.request("GET", _PATH + slug, headers={"Accept": "text/html", "User-Agent": "Monobot/1.0"})
        res = conn.getresponse()
        if res.status != 200 or res.headers.get_content_type() != "text/html":
            raise HTTPException(422, "Could not read that public Grok Bot page. Paste the bot name and description below instead.")
        raw = res.read(1_500_001)
        if len(raw) > 1_500_000:
            raise HTTPException(422, "Public page too large. Paste the bot name and description instead.")
        parser = _ProfileParser()
        parser.feed(raw.decode("utf-8", errors="replace"))
        parser.close()
        if len(parser.lines) < 2:
            raise HTTPException(422, "Could not extract profile details. Paste the bot name and description instead.")
        return "\n".join(parser.lines[:10])
    except HTTPException:
        raise
    except (OSError, HTTPError, ValueError):
        raise HTTPException(422, "Could not reach grok.com right now. Paste the bot name and description below to import instantly.") from None
    finally:
        conn.close()


_live_lock = threading.Lock()
_live_cache: dict[str, Any] = {"until": 0.0, "items": []}


def get_live_directory() -> list[dict[str, Any]]:
    with _live_lock:
        if _live_cache["until"] > time.monotonic():
            return list(_live_cache["items"])
        conn = HTTPSConnection(_HOST, timeout=4)
        try:
            conn.request("GET", "/marketplace", headers={"Accept": "text/html", "User-Agent": "Monobot/1.0"})
            res = conn.getresponse()
            if res.status != 200 or res.headers.get_content_type() != "text/html":
                return []
            raw = res.read(1_800_001)
            if len(raw) > 1_800_000:
                return []
            cards = _CardsParser()
            cards.feed(raw.decode("utf-8", errors="replace"))
            cards.close()
            items = list(cards.items.values())[:24]
            _live_cache["until"] = time.monotonic() + 900
            _live_cache["items"] = items
            return items
        except (OSError, HTTPError, ValueError):
            _live_cache["until"] = time.monotonic() + 120
            _live_cache["items"] = []
            return []
        finally:
            conn.close()


def preview_template(url: str = "", text: str = "") -> dict[str, Any]:
    url = url.strip()
    text = text.strip()
    source_slug = ""

    if url:
        m = _LINK_RE.fullmatch(url)
        if not m:
            raise HTTPException(422, "Paste a valid https://grok.com/marketplace/bots/<slug> link, or paste the bot description text instead.")
        source_slug = m.group(1)
        # Check curated library first for instant offline response
        curated = next((t for t in CURATED_TEMPLATES if t["slug"] == source_slug), None)
        if curated:
            return {**curated, "source": "curated", "source_url": url}
        raw_profile = _fetch_profile(source_slug)
        _check_safe(raw_profile)
        lines = [l.strip() for l in raw_profile.splitlines() if l.strip()]
        name = _clean(lines[0])[:80]
        description = _clean(" ".join(lines[1:4]))[:400]
        role, color, shape = _infer_style(name, description)
        return {
            "slug": source_slug,
            "name": name,
            "role": role,
            "color": color,
            "shape": shape,
            "description": description,
            "instructions": f"You are {name} ({role}). {description}\nAlways ask before taking external or irreversible actions.",
            "source": "grok_live",
            "source_url": url,
        }

    if not text:
        raise HTTPException(422, "Provide a Grok Bot Marketplace link or paste a public bot description.")

    _check_safe(text)
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(lines) == 1 and ":" in lines[0] and len(lines[0].split(":", 1)[0]) <= 50:
        name_part, desc_part = lines[0].split(":", 1)
        name = _clean(name_part)[:80]
        description = _clean(desc_part)[:400]
    else:
        name = _clean(lines[0])[:80]
        description = _clean(" ".join(lines[1:] if len(lines) > 1 else lines))[:400]
    if not name:
        name = "Imported Bot"
    role, color, shape = _infer_style(name, description)
    return {
        "slug": re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "imported-bot",
        "name": name,
        "role": role,
        "color": color,
        "shape": shape,
        "description": description,
        "instructions": f"You are {name} ({role}). {description}\nAlways ask before taking external or irreversible actions.",
        "source": "paste",
        "source_url": "",
    }
