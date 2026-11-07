"""Backup evidence shared by the dashboard and UI."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from . import archives
from .domain import Resource
from .storage import Store

def age_hours(value: str | None, current: datetime | None = None) -> float | None:
    try:
        stamp = datetime.fromisoformat(value)
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        return max(0, ((current or datetime.now(timezone.utc)) - stamp).total_seconds() / 3600)
    except (TypeError, ValueError):
        return None


def fingerprint(path: Path) -> dict:
    stat = path.stat()
    return {"file_size": stat.st_size, "modified_ns": stat.st_mtime_ns}


def backup_health(store: Store, resource: Resource, backup_root: Path,
                  candidates: list[dict] | None = None) -> dict:
    if resource.kind in {"project", "folder", "script", "vault"}:
        candidates = candidates if candidates is not None else archives.list_archives(backup_root, resource.id)
        if not candidates:
            return {"state": "未备份", "source": "", "created_at": None, "verified": False, "rehearsed": False}
        newest = candidates[0]
        path = Path(newest["archive"])
        if "integrity" in newest:
            verified = newest["integrity"] in {"已校验", "已演练"}
            rehearsed = newest["integrity"] == "已演练"
        else:
            evidence = store.evidence(str(path.resolve()))
            try:
                matches = all(evidence.get(key) == value for key, value in fingerprint(path).items())
            except OSError:
                return {"state": "备份已移走", "source": "", "created_at": None, "verified": False, "rehearsed": False}
            verified = bool(matches and evidence.get("verified_at"))
            rehearsed = bool(matches and evidence.get("rehearsed_at"))
        age = age_hours(newest.get("created_at"))
        return {**newest, "source": str(path), "verified": verified, "rehearsed": rehearsed,
                "state": "已过期" if age is not None and age > 48 else "已演练" if rehearsed else "已校验" if verified else "待校验"}
    return {"state": "不支持", "source": "", "created_at": None, "verified": False, "rehearsed": False}
