import re
from urllib.parse import urlparse


def extract_batch_urls(text):
    """Extract and split attached or whitespace-separated HTTP(S) URLs."""
    if not text:
        return []

    out = []
    for part in re.split(r"(?=https?://)", text):
        match = re.match(r"https?://[^\s<>]+", part)
        if not match:
            continue

        url = match.group(0).rstrip(".,،؛!؟)]}")
        parsed = urlparse(url)
        if parsed.scheme in ("http", "https") and parsed.netloc and url not in out:
            out.append(url)

    return out
