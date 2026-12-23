"""sergulath lock: who is using SteamVR on this PC (the lease the changing commands share).

  lock status            Read-only. The lease's owner (a working folder), the command, the running
                         pids and what it holds (an `hmd on`, `view open`, `chaperone apply` or
                         `settings set` not undone yet). Exit 0 when free, 1 when held, 4 when
                         the lease cannot be read.
  lock diagnose          Read-only. Why a lease stays: which recorded processes still run, which
                         changes are pending, and the one next step, with the folder and command
                         for the session that made the change. It also finds changes that lost
                         their lease, in this folder and the folders the lease names, and tells
                         whether each changed setting still has the value it was given, and the play
                         area the one from before. A driver that an interrupted `driver run` or
                         `hmd` left registered is reported from any folder. Exit 0 when nothing is
                         left there, 1 when something is or the evidence is unclear, 4 when it
                         cannot be read. It also says whether SteamVR runs, and lists what it did
                         not check.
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
from ..core import diagnosis, lock

NAME = "lock"
HELP = "who is using SteamVR on this PC (start/stop/hmd/driver/settings share one lease)"
REASONS = {
    "running_command": "a command is still running; wait for it",
    "unverified_process": "a recorded process may still be running; check what it is and wait for it",
    "pending_change": "a change is waiting to be undone",
    "sleep_trial": "a sleep trial is waiting for its own recovery",
    "interrupted_command": "the last command stopped without finishing, so its effects are unknown; "
                           "the lease itself does not block a new command",
    "unrecognized_hold": "the lease names a change or a snapshot path this version does not know",
    "snapshot_missing": "the snapshot is gone and not marked restored; ask the owner where it went",
    "snapshot_damaged": "the snapshot cannot be read, so the undo command would refuse it; ask the owner",
    "owner_missing": "the lease does not say who made the change",
    "owner_mismatch": "the snapshot is not in the owner's folder; ask the owner",
    "another_snapshot": "the undo command would restore a different, newer snapshot; the owner must sort them out",
    "unclaimed_snapshot": "a change was not marked undone and the lease does not name it; whoever made it "
                          "must decide whether to undo it",
    "driver_left_registered": "a temporary driver registration was not removed and SteamVR would load the driver "
                              "at its next start; whoever added it must check it first",
    "receipt_damaged": "a driver registration record cannot be read, so it is unclear who registered the driver",
    "drivers_unreadable": "SteamVR's list of drivers cannot be read, so a temporary registration may be left in it",
    "unsafe_path": "the snapshot path has characters that are unsafe to paste into a shell",
    "unreadable": "the lease could not be read",
}
COMPARISONS = {
    "after": "still changed",
    "before": "already back to the value before",
    "both": "the change set the value it already had",
    "differs": "not the play area from before the change; undoing this puts that one back",
    "neither": "now a different value; undoing this puts back the one from before it",
}
EFFECTS = {
    "needs_steamvr_stopped": "SteamVR must be stopped, or add --restart",
    "starts_or_restarts_steamvr": "it starts or restarts SteamVR",
}


def add_arguments(parser) -> None:
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    status = sub.add_parser("status", help="show the lease (read-only)")
    output.add_format(status)
    diagnose = sub.add_parser("diagnose", help="explain a lease that stays, and who can undo it (read-only)")
    output.add_format(diagnose)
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


def _diagnosis_text(record: dict) -> str:
    step = record["next"]
    reason = REASONS.get(step["reason"], "nothing is left in the lease or in the folders searched")
    lines = [f"{record['status']}: {reason}",
             f"checked from {record['cwd']}, lease {record['lease_file']}"]
    if record["owner"] is not None:
        lines.append(f"owner {record['owner']} ({'you' if record['mine'] else 'not you'}), "
                     f"last command {record['command']!r}, held since {record['since']}")
    for process in record["pids"] or []:
        roles = f" ({', '.join(process['roles'])})" if process["roles"] else ""
        lines.append(f"pid {process['pid']}{roles}: {process['state']}")
    lines.append("SteamVR: " + {True: "running", False: "not running", None: "unknown"}[record["steamvr_running"]])
    if record["steamvr_running"] is False and step["reason"] in (None, "interrupted_command"):  # nothing to undo first
        lines[-1] += "; if it should be, start it with `sergulath steamvr start`"
    # A play area applied under the virtual headset is undone first: its snapshot has the virtual one in it.
    applied = any(f["kind"] == "chaperone" and f["state"] == "pending" for f in record["findings"] or [])
    for finding in record["findings"] or []:
        if finding["kind"] == "registration":
            lines.append(f"registration: {finding['state'].replace('_', ' ')}, {finding['receipt']}")
            if finding["reason"] in (None, "driver_left_registered"):
                lines.append(f"  {finding['driver']} is still registered, by {finding['owner']}"
                             + ("; `hmd off` removes it" if finding["state"] == "handed_over" else ""))
            continue
        since = (", not in the lease" if finding["reason"] == "unclaimed_snapshot"
                 else f", since {finding['since']}" if finding["label"] else "")
        lines.append(f"{finding['kind'] or finding['label']}: {finding['state'].replace('_', ' ')}{since}, {finding['snapshot']}")
        if finding["keys"] is not None:
            lines += [f"  {key}: {COMPARISONS[comparison]}" for key, comparison in finding["keys"].items()]
        elif finding["state"] == "pending":
            lines.append("  not compared with the current values")
        elif finding["state"] == "not_started":
            lines.append("  this snapshot has not been saved, so the change has not been made either")
        elif finding["state"] == "partly_restored":
            lines.append("  the settings are back, but `hmd off` has not finished with the virtual headset's play area")
        if finding["kind"] == "universe" and finding["reason"] == "unclaimed_snapshot" and not applied:
            lines.append("  the virtual headset's play area; `sergulath hmd off` in that folder takes it out")
    if step["actor"] == "owner":
        lines.append(f"next, only by whoever made the change{', in ' + step['folder'] if step['folder'] else ''}: "
                     f"check with `{step['check']}`"
                     + (f", then run `{step['command']}` ({EFFECTS[step['effect']]})" if step["command"] else ""))
    lines.append("not checked: " + ", ".join(limit.replace("_", " ") for limit in record["limits"]))
    # Paths and owners come from a file. Keep control characters off the terminal.
    return "\n".join(line if line.isprintable() else line.encode("unicode_escape").decode() for line in lines)


def run(args) -> int:
    if args.action == "diagnose":
        record = diagnosis.diagnose()
        if record["reason"]:
            output.note(record["reason"])
        output.emit(record, _diagnosis_text(record), args.format)
        return record["exit"]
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
