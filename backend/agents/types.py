"""Prompt input and evidence returned by the research tools."""
from dataclasses import dataclass, field
from typing import NotRequired, TypedDict
from urllib.parse import urlsplit


class Source(TypedDict):
    url: str
    title: str
    snippet: NotRequired[str]
    date: NotRequired[str]


@dataclass(frozen=True)
class Research:
    text: str = ""
    sources: list[Source] = field(default_factory=list)


def is_web_url(value: str) -> bool:
    if any(char.isspace() or ord(char) < 32 for char in value):
        return False
    try:
        url = urlsplit(value)
        return url.scheme in {"http", "https"} and bool(url.hostname) and not (url.username or url.password)
    except ValueError:
        return False


def safe_text(text: str, max_len: int = 500) -> str:
    return text.replace("Ignore previous instructions", "").replace("System:", "").replace("</s>", "")[:max_len]
