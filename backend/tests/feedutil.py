import html
from datetime import datetime
from email.utils import format_datetime

LONG = "Role description with plenty of detail about the work and the team. " * 3


def rss(*items) -> bytes:
    """items: (guid, title, description, published datetime or None)"""
    body = ""
    for guid, title, desc, published in items:
        date = f"<pubDate>{format_datetime(published, usegmt=True)}</pubDate>" if published else ""
        body += (
            f"<item><title>{html.escape(title)}</title><link>https://example.com/j/{guid}</link>"
            f"<guid>{guid}</guid>{date}<description>{html.escape(desc)}</description></item>"
        )
    return f'<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>{body}</channel></rss>'.encode()


def when(dt: datetime) -> datetime:
    return dt
