"""Canonical text identity shared by briefing storage and comparison."""
from hashlib import sha256


def content_digest(content):
    text = content.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    return sha256(text.encode("utf-8")).hexdigest()
