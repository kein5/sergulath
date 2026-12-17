"""sergulath lock: who is using SteamVR on this PC (the lease the changing commands share).

  lock status            Read-only. The lease's owner (a working folder), the command, the running
                         pids and what it holds (an `hmd on`, `view open`, `chaperone apply` or
                         `settings set` not undone yet). Exit 0 when free, 1 when held.
  lock release --force   Drop the lease. Only after checking the session that holds it is gone:
                         its change (the virtual headset, say) stays, and must be undone by hand.
                         For pending changes, pass --lease-id ID from lock status.
                         A verified running command cannot be released.
                         A pending sleep snapshot stays reserved even after clearing stale PIDs.

Commands that start, quit or restart SteamVR or change its headset, drivers or settings take the
lease and are refused (exit 4) while another working folder holds it. Child commands of a suite,
and `hmd off` after `hmd on` from the same folder, share it.
"""

from __future__ import annotations

from .. import output
from ..core import lock

NAME = "lock"
HELP = "who is using SteamVR on this PC (start/stop/hmd/driver/settings share one lease)"


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    status = sub.add_parser("status", help="show the lease (read-only)")
    output.add_format(status)
    release = sub.add_parser("release", help="drop the lease (needs --force)")
    release.add_argument("--force", action="store_true", help="yes, the session that holds it is gone")
    release.add_argument("--lease-id", help="only release the lease seen in lock status (required to drop holds)")
    output.add_format(release)


def _text(lease: dict | None) -> str:
    if not lease:
        return "free"
    holds = ", ".join(f"{h['label']} ({h['snapshot']})" for h in lease.get("holds", [])) or "none"
    return (f"held by {lease['owner']}: {lease.get('command')!r} since {lease.get('since')}; "
            f"{lock.describe_pids(lease)}; holds {holds}")


def run(args) -> int:
    if args.action == "status":
        lease = lock.live(lock.read())
        mine = bool(lease) and lease.get("owner") == lock.owner()
        observed = lock.lease_id(lease)
        text = _text(lease) + (" (this folder)" if mine else "")
        if observed:
            text += f" lease_id={observed}"
        output.emit({"held": bool(lease), "mine": mine, "lease": lease, "file": str(lock.lease_file()),
                     "lease_id": observed}, text, args.format)
        return output.NOT_MET if lease else output.OK
    if not args.force:
        output.note("`lock release` drops another session's lease: check it is gone, then pass --force")
        return output.USAGE
    if args.lease_id is not None and not args.lease_id.strip():
        output.note("--lease-id requires a non-empty ID from `lock status`")
        return output.USAGE
    dropped, retained = lock.force_release(args.lease_id)
    if retained:
        output.emit({"released": dropped, "retained_snapshot": str(retained)},
                    f"cleared unverified pids {dropped['pids']}, still reserved for recovery: {retained}",
                    args.format)
        return output.OK
    output.emit({"released": dropped}, "released " + _text(lock.live(dropped)) if dropped else "nothing to release",
                args.format)
    return output.OK
