"""One-use receipts for temporary registrations, under the SteamVR lease."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import driver, lock


def receipt() -> Path:
    key = hashlib.sha256(str(driver.STAGE).encode()).hexdigest()
    return lock.state_dir() / f"registration-{key}.json"


def require_absent() -> None:
    if driver.is_registered():
        raise RuntimeError(f"driver already registered at {driver.STAGE}; nothing was changed")


def _write(record: dict) -> None:
    path = receipt()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(record, indent=2), encoding="utf-8")
    temporary.replace(path)


def _identity(session: str) -> dict:
    return {"path": str(driver.STAGE), "owner": lock.owner(), "session": session}


def add(session: str) -> dict:
    # Recheck after HMD setup. Never infer success from a later status query.
    require_absent()
    record = {**_identity(session), "present_before": False, "added": None}
    _write(record)
    driver.register()
    added = {**record, "added": True, "deferred": False, "spent": False}
    _write(added)
    return added


def hand_over(added: dict) -> None:
    """Allow a subsequent hmd off only after an intentional handover."""
    _write({**added, "deferred": True})


def claim(session: str, *, deferred: bool = False, optional: bool = False) -> bool:
    """Spend the receipt before recovery starts, even if shutdown is interrupted."""
    try:
        record = json.loads(receipt().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        record = None
    if not isinstance(record, dict) or any(record.get(k) != v for k, v in _identity(session).items()):
        if optional:
            return False
        raise RuntimeError("driver registration ownership unknown; check `sergulath driver status`")
    if record.get("spent") is True:
        return False
    if (record.get("spent") is not False or record.get("present_before") is not False or record.get("added") is not True
            or record.get("deferred") is not deferred):
        raise RuntimeError("driver registration unconfirmed; check `sergulath driver status`")
    # Consume before touching vrpathreg. An interrupted remove must never be
    # replayed against a later registration of the same folder.
    _write({**record, "spent": True})
    return True
