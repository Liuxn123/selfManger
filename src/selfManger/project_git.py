from __future__ import annotations

import re
from urllib.parse import urlsplit


def validate_project_repository_url(value):
    """Accept only credential-safe HTTPS or SSH Git remotes."""
    value = str(value or "").strip()
    if not value or any(character.isspace() for character in value) or value.startswith("-"):
        return False
    if "://" not in value:
        return bool(re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9.-]+:[^\s:][^\s]*", value))
    try:
        parsed = urlsplit(value)
        if parsed.scheme not in {"https", "ssh"} or not parsed.hostname or not parsed.path.strip("/"):
            return False
        if parsed.password or parsed.query or parsed.fragment:
            return False
        if parsed.scheme == "https" and parsed.username:
            return False
        _ = parsed.port
        return True
    except ValueError:
        return False
