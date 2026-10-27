"""RSS 2.0 and Atom parsing. Uses only the standard library, and rejects any document with a
DTD or entity declaration (blocks entity-expansion attacks) before parsing."""

import hashlib
import html
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser


class FeedError(Exception):
    """Message is safe to show to the user."""


@dataclass
class FeedItem:
    guid: str | None
    title: str
    link: str | None
    summary: str
    published: datetime | None
    company: str | None


class _Stripper(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        self.parts.append(data)

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag in ("br", "p", "li", "div", "h1", "h2", "h3", "h4"):
            self.parts.append("\n")


def strip_html(text: str, limit: int = 8000) -> str:
    stripper = _Stripper()
    try:
        stripper.feed(text)
        stripper.close()
        plain = "".join(stripper.parts)
    except Exception:
        plain = re.sub(r"<[^>]+>", " ", text)
    plain = html.unescape(plain)
    plain = re.sub(r"[ \t\r\f\v]+", " ", plain)
    plain = re.sub(r"\n\s*\n+", "\n", plain).strip()
    return plain[:limit]


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _child(el: ET.Element, *names: str) -> ET.Element | None:
    for child in el:
        if _local(child.tag) in names:
            return child
    return None


def _text(el: ET.Element, *names: str) -> str | None:
    child = _child(el, *names)
    if child is None:
        return None
    value = "".join(child.itertext()).strip()
    return value or None


def _date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _atom_link(entry: ET.Element) -> str | None:
    best: str | None = None
    for child in entry:
        if _local(child.tag) == "link":
            href = child.attrib.get("href")
            if href and child.attrib.get("rel", "alternate") == "alternate":
                return href
            best = best or href
    return best


def parse_feed(data: bytes, max_items: int = 100) -> list[FeedItem]:
    lowered = data.lower()
    if b"<!doctype" in lowered or b"<!entity" in lowered:
        raise FeedError("Feeds with DTD or entity declarations are not accepted")
    try:
        root = ET.fromstring(data)
    except ET.ParseError as exc:
        raise FeedError("The URL did not return a valid RSS or Atom feed") from exc

    kind = _local(root.tag)
    items: list[FeedItem] = []
    if kind in ("rss", "rdf"):
        entries = [e for e in root.iter() if _local(e.tag) == "item"]
    elif kind == "feed":
        entries = [e for e in root if _local(e.tag) == "entry"]
    else:
        raise FeedError("The URL did not return an RSS or Atom feed")

    for entry in entries[:max_items]:
        title = _text(entry, "title")
        if not title:
            continue
        if kind == "feed":
            link = _atom_link(entry)
            guid = _text(entry, "id")
            raw_summary = _text(entry, "content", "summary") or ""
            published = _date(_text(entry, "published", "updated"))
            author = _child(entry, "author")
            company = _text(author, "name") if author is not None else None
        else:
            link = _text(entry, "link")
            guid = _text(entry, "guid")
            raw_summary = _text(entry, "encoded", "description") or ""
            published = _date(_text(entry, "pubdate", "date"))
            company = _text(entry, "company", "creator", "author")
        items.append(
            FeedItem(
                guid=guid,
                title=strip_html(title, 300),
                link=link[:2000] if link else None,
                summary=strip_html(raw_summary),
                published=published,
                company=strip_html(company, 200) if company else None,
            )
        )
    return items


def dedupe_hash(item: FeedItem) -> str:
    key = item.guid or item.link or f"{item.title}|{item.summary[:200]}"
    return hashlib.sha256(key.strip().lower().encode()).hexdigest()
