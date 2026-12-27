"""sergulath profiles: list bundled profiles or check one offline.

  profiles                          List the bundled profiles.
  profiles check --profile NAME|FILE --for overlay|overlay-press|app-process|app-status|app-window|app-home|caption-sample|upgrade|logs
                                    Whether the profile has what that command reads on this
                                    system, and no key that SERGULATH does not know. For
                                    app-home, --lang chooses the labels. For caption-sample,
                                    use --lang and --line. Exit 1
                                    when something is missing, invalid or unknown.

Neither starts SteamVR or the app. See docs/profiles.md.
"""

from __future__ import annotations

import argparse

from .. import output, profiles
from ..profiles import check

NAME = "profiles"
HELP = "list bundled app profiles or check command requirements"


def add_arguments(parser) -> None:
    output.add_format(parser)
    sub = parser.add_subparsers(dest="action")
    inspect = sub.add_parser("check", help="check a profile offline for one command")
    inspect.add_argument("--profile", required=True, help="bundled name or TOML file path")
    inspect.add_argument("--for", dest="target", required=True, choices=check.TARGETS,
                         help="the command that will use the profile (app-process: soak without --pid or app stop, "
                              "app-window: app press/type, overlay-press: overlay press --button, logs: logs --source app)")
    inspect.add_argument("--lang", default="ja", help="UI language for app-home or caption-sample (default ja)")
    inspect.add_argument("--line", choices=("one", "multi"), default="one", help="caption line (default one)")
    output.add_format(inspect, default=argparse.SUPPRESS)  # inherit the parent format


def _display(value: str) -> str:
    """Keep untrusted labels on one terminal line without escaping printable Unicode."""
    return value if value.isprintable() else repr(value)


def _check(args) -> int:
    try:
        profile = profiles.load(args.profile)
    except profiles.UnknownProfile:  # an OSError too, but a wrong name rather than a failed read
        raise
    except OSError as e:
        output.note(f"cannot read {_display(args.profile)}: {_display(str(e))}")
        return output.FAILED

    items = check.requirements(profile, args.target, args.lang, args.line) + check.unknown_keys(profile)
    counts = {status: sum(item["status"] == status for item in items)
              for status in ("ok", "missing", "invalid", "unknown")}
    system = profiles.platform()
    record = {"profile": args.profile, "platform": system, "target": args.target, "items": items, "summary": counts}
    title = f"{_display(args.profile)} ({system}) for {args.target}"
    if args.target == "app-home":
        record["lang"] = args.lang
        title += f" ({_display(args.lang)})"
    elif args.target == "caption-sample":
        record.update(lang=args.lang, line=args.line)
        title += f" ({_display(args.lang)}, {args.line})"
    lines = [title]
    for item in items:
        lines.append(f"  {item['status']}: {_display(item['path'])} ({item['expected']})")
    lines.append(", ".join(f"{count} {status}" for status, count in counts.items()))
    output.emit(record, "\n".join(lines), args.format)
    return output.OK if counts["ok"] == len(items) else output.NOT_MET


def run(args) -> int:
    if args.action == "check":
        return _check(args)
    for name in profiles.names():
        profile = profiles.load_bundled(name)
        keys = profiles.overlay_keys(profile)
        legacy = profiles.overlay_keys(profile, legacy=True)
        record = {"profile": name, "app": profile.get("name", name), "overlays": keys, "legacy_overlays": legacy}
        text = f"{name}: {profile.get('name', name)}, overlays {', '.join(keys)}"
        if legacy:
            text += f" (older: {', '.join(legacy)})"
        output.emit(record, text, args.format)
    return output.OK
