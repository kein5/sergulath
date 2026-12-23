"""One-use receipts for temporary registrations, under the SteamVR lease."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from . import driver, lock


def _registry() -> str:
    return os.path.normcase(str(driver.openvr_paths_file().resolve()))


def receipt() -> Path:
    target = [os.path.normcase(str(driver.STAGE)), _registry()]
    key = hashlib.sha256(json.dumps(target).encode()).hexdigest()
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
    return {"path": str(driver.STAGE), "registry": _registry(), "owner": lock.owner(), "session": session}


def add(session: str) -> dict:
    # Recheck after HMD setup. Never infer success from a later status query.
    require_absent()
    record = {**_identity(session), "present_before": False, "added": None}
    # Associate a nested driver run with the outer HMD for restart checks
    # only. The child's unique session remains the sole removal authority.
    lease = lock.read() or {}
    if lease.get("hmd_wrapper_snapshot"):
        record["parent_hmd"] = lease["hmd_wrapper_snapshot"]
    _write(record)
    driver.register()
    added = {**record, "added": True, "deferred": False, "spent": False}
    _write(added)
    return added


def hand_over(added: dict) -> None:
    """Allow a subsequent hmd off only after an intentional handover."""
    _write({**added, "deferred": True})


def _read() -> dict | None:
    try:
        record = json.loads(receipt().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return None
    return record if isinstance(record, dict) else None


def settled(record: dict) -> bool:
    """Nothing is left to undo: it was removed, or someone registered the driver on purpose since."""
    return record.get("removed") is True or (record.get("manual") is True and record.get("spent") is not True)


def removable(record: dict, *, deferred: bool) -> bool:
    """Whether the session confirmed that it added the driver, and nobody tried to remove it yet."""
    return (record.get("spent") is False and record.get("present_before") is False and record.get("added") is True
            and record.get("deferred") is deferred)


def check_restart(snapshot: Path | None) -> None:
    """An incomplete temporary registration can block startup even without an HMD session."""
    record = _read()
    if not record or settled(record):
        return
    if driver.is_registered():
        if snapshot and record.get("parent_hmd") == str(snapshot.resolve()):
            raise RuntimeError("nested driver run left a registration. Verify ownership before manual removal")
        raise RuntimeError("driver remains registered after incomplete recovery. Verify ownership before manual removal")


def manual_change(operation, *, hmd_snapshot: Path | None = None) -> None:
    """Revoke automatic removal first, retaining evidence until vrpathreg succeeds."""
    record = _read()
    if record and record.get("spent") is not True:
        _write({**record, "spent": True})
    operation()
    if hmd_snapshot:
        # A successful explicit register during this HMD session is intentional.
        # Allow restart, without granting removal authority to hmd off.
        _write({**_identity(str(hmd_snapshot.resolve())), "manual": True})
    else:
        receipt().unlink(missing_ok=True)


def claim(session: str, *, deferred: bool = False) -> dict | None:
    """Spend the receipt before recovery starts, even if shutdown is interrupted."""
    record = _read()
    if record is None or any(record.get(k) != v for k, v in _identity(session).items()):
        raise RuntimeError("driver registration ownership unknown; check `sergulath driver status`")
    if record.get("spent") is True:
        if record.get("removed") is not True and driver.is_registered():
            raise RuntimeError("driver remains registered after incomplete recovery. "
                               "Check `sergulath driver status` and verify ownership before manual removal")
        return None
    if record.get("manual") is True and deferred:
        return None
    if not removable(record, deferred=deferred):
        raise RuntimeError("driver registration unconfirmed; check `sergulath driver status`")
    # Consume before touching vrpathreg. An interrupted remove must never be
    # replayed against a later registration of the same folder.
    spent = {**record, "spent": True}
    _write(spent)
    return spent


def remove(claimed: dict) -> None:
    """Only mark removal complete after absence has been verified."""
    if claimed["registry"] != _registry():
        raise RuntimeError("OpenVR registration file changed during recovery")
    if driver.is_registered():
        driver.unregister()
    _write({**claimed, "removed": True})
