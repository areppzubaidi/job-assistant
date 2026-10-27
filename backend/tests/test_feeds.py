from datetime import UTC, datetime

import pytest

from app.feeds import FeedError, dedupe_hash, parse_feed, strip_html

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Jobs</title>
<item><title>DevOps Engineer</title><link>https://example.com/jobs/1</link><guid>job-1</guid>
<pubDate>Mon, 26 Oct 2026 08:00:00 GMT</pubDate>
<description>&lt;p&gt;Kuala Lumpur &amp;amp; remote.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Terraform&lt;/li&gt;&lt;/ul&gt;</description></item>
<item><title></title><link>https://example.com/jobs/2</link></item>
<item><title>SRE</title><link>https://example.com/jobs/3</link></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom"><title>Careers</title>
<entry><title>Platform Engineer</title><id>tag:example.com,2026:42</id>
<link rel="alternate" href="https://example.com/careers/42"/>
<updated>2026-10-25T10:30:00Z</updated>
<summary type="html">&lt;b&gt;Kubernetes&lt;/b&gt; platform team</summary>
<author><name>Acme Sdn Bhd</name></author></entry></feed>"""


def test_parse_rss_items_and_html_is_stripped():
    items = parse_feed(RSS)
    assert [i.title for i in items] == ["DevOps Engineer", "SRE"]  # empty title skipped
    first = items[0]
    assert first.link == "https://example.com/jobs/1" and first.guid == "job-1"
    assert first.published == datetime(2026, 10, 26, 8, 0, tzinfo=UTC)
    assert "Terraform" in first.summary and "<" not in first.summary and "&" in first.summary
    assert items[1].published is None


def test_parse_atom():
    (item,) = parse_feed(ATOM)
    assert item.title == "Platform Engineer"
    assert item.link == "https://example.com/careers/42"
    assert item.guid == "tag:example.com,2026:42"
    assert item.company == "Acme Sdn Bhd"
    assert item.summary == "Kubernetes platform team"
    assert item.published == datetime(2026, 10, 25, 10, 30, tzinfo=UTC)


def test_max_items_is_enforced():
    assert len(parse_feed(RSS, max_items=1)) == 1


@pytest.mark.parametrize(
    "data",
    [
        b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY a "aaaa">]><rss><channel/></rss>',
        b"<!doctype html><html></html>",
        b'<rss><!ENTITY x "y"></rss>',
    ],
)
def test_dtd_and_entities_are_rejected(data):
    with pytest.raises(FeedError, match="DTD"):
        parse_feed(data)


def test_invalid_and_non_feed_documents_are_rejected():
    with pytest.raises(FeedError):
        parse_feed(b"not xml at all")
    with pytest.raises(FeedError, match="RSS or Atom"):
        parse_feed(b"<html><body>hi</body></html>")


def test_strip_html():
    assert strip_html("<p>One</p><p>Two &amp; three</p>") == "One\nTwo & three"
    assert strip_html("x" * 50, limit=10) == "x" * 10


def test_dedupe_hash_prefers_guid_and_is_stable():
    a, b = parse_feed(RSS)
    assert dedupe_hash(a) == dedupe_hash(a)
    assert dedupe_hash(a) != dedupe_hash(b)
    assert dedupe_hash(a) == dedupe_hash(type(a)("JOB-1", "Other title", None, "", None, None))
