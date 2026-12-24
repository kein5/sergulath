"""sergulath caption: send the app's sample caption and check that it renders.

  caption sample start [--line one|multi]
      Brings the running app's main window up (a second start of its executable hands over to
      the running app), opens the captions settings page (in the settings window from ASTAROT
      0.7.0-beta.3) and starts the app's own sample, which it sends once a second while that
      page stays open. Changes no setting. When the main window is not shown, bringing it up
      starts the executable in SERGULATH_APP_EXE; without it the command starts nothing and
      exits 2 (the profile's install path may be another build than the one under check).
  caption sample stop
      Stops the sample and closes the settings window (or leaves the settings page), like
      `app home`. Exits 0 also when no sample was being sent, and 1 when the main page is not
      reached (the app's UI may be in another language than --lang).
  caption check [--line one|multi] [--save DIR] [--view FILE]
      Reads the caption overlay: shown, not transparent and drawn. With --view, also saves the
      VR View (the caption is in it only while the headset tracks), whose window has to be open
      (`sergulath view open`). Exits 4 when an image asked for was not saved.
"""

from __future__ import annotations

from pathlib import Path

from .. import output, profiles
from ..core import app, host, overlay, png, steamvr, uia, window_capture
from ..profiles import check
from .app import HOME_LABELS, home_steps

NAME = "caption"
HELP = "send the app's sample caption, and check that the caption overlay renders"


def add_arguments(parser) -> None:
    parser.add_argument("--profile", default="astarot", help="app profile: a bundled name or a TOML file path (default astarot; see docs/profiles.md)")
    parser.add_argument("--lang", default="ja", help="the app's UI language in the profile (default ja)")
    sub = parser.add_subparsers(dest="action", required=True, metavar="ACTION")
    sample = sub.add_parser("sample", help="start or stop the app's caption sample")
    sample.add_argument("state", choices=("start", "stop"), help="start it, or stop it and go back to the main page")
    sample.add_argument("--line", choices=("one", "multi"), default="one", help="which caption (default one)")
    output.add_format(sample)
    check = sub.add_parser("check", help="check that the caption overlay is shown and drawn")
    check.add_argument("--line", choices=("one", "multi"), default="one", help="which caption (default one)")
    check.add_argument("--save", metavar="DIR", help="save the caption overlay's pixels as DIR/<key>.png (characters a file name cannot hold as %%XX)")
    check.add_argument("--view", metavar="FILE", help="also save the VR View as this PNG file")
    output.add_format(check)


def _sample(args, profile) -> int:
    ui = profile.get("ui")
    labels = ui.get(args.lang) if isinstance(ui, dict) else None
    if not isinstance(labels, dict) or not labels:
        output.note(f"the profile has no [ui.{args.lang}] labels")
        return output.USAGE
    reads = (("open_settings", "page", "details_prefix", f"tab_{args.line}", "sample_start", "sample_stop")
             if args.state == "start" else HOME_LABELS)
    problems = check.unusable(profile, "caption-sample", *check.WINDOW_FIELDS,
                              *(f"ui.{args.lang}.{label}" for label in reads), lang=args.lang, line=args.line)
    if problems:
        output.note(f"caption sample {args.state} cannot use profile {args.profile}: " + "; ".join(problems))
        return output.USAGE
    try:
        pid = app.show_main_window(profile["app"], require_given_exe=args.state == "start")
    except app.ExecutableNotGiven as e:
        output.note(str(e))
        return output.USAGE
    windows = uia.windows_for(profile["app"])
    if args.state == "start":
        steps = [
            uia.Step(labels["sample_stop"], optional=True, timeout=0.5),  # already sending: stop first
            # Up to 0.7.0-beta.2 absent when the settings page is open; from beta.3 it opens the
            # settings window, or brings it to the front, and the steps below are found there.
            uia.Step(labels["open_settings"], optional=True, timeout=2),
            uia.Step(labels["page"]),
            uia.Step(labels["details_prefix"], prefix=True),
            uia.Step(labels["tab_one" if args.line == "one" else "tab_multi"]),
            uia.Step(labels["sample_start"]),
            uia.Step(labels["sample_stop"], check_only=True),
        ]
    else:
        steps = home_steps(labels, stop_timeout=2)
    result = uia.press(pid, windows, steps)
    record = {"action": args.state, "line": args.line, **result}
    if args.state == "start":
        text = "sample sending" if result.get("ok") else f"failed: {result}"
    else:
        found = {step["name"] for step in result.get("steps", []) if step["done"] != "not found"}
        record["was_sending"] = labels["sample_stop"] in found
        text = "sample stopped" if record["was_sending"] else "no sample was being sent"
        if not result.get("ok"):
            text = f"not back on the main page: {result}"
            if result.get("steps") and not found:
                output.note(f"none of the profile's [ui.{args.lang}] labels is in the app's windows: "
                            "is its UI in another language?")
    output.emit(record, text, args.format)
    return output.OK if result.get("ok") else output.NOT_MET


def _save_view(file: str) -> dict:
    """Save the VR View as `file`. When that did not work, `file` is None and `error` says why."""
    try:
        window = next((w for w in window_capture.windows("vrmonitor.exe")
                       if w.visible and w.title in ("VR View", "VRビュー")), None)
        if window is None:
            return {"file": None, "error": "the VR View window is not open"}
        if window.minimized:
            return {"file": None, "error": "the VR View window is minimized"}
        width, height, rgba = window_capture.capture_client(window.hwnd)
        Path(file).parent.mkdir(parents=True, exist_ok=True)
        png.write_rgba(Path(file), width, height, rgba)
    except OSError as e:
        return {"file": None, "error": str(e)}
    return {"file": file, "blank": window_capture.vr_view_is_blank(rgba, width, height)}


def _check(args, profile) -> int:
    captions = profile.get("captions")
    key = captions.get(args.line) if isinstance(captions, dict) else None
    if not isinstance(key, str) or not key.strip() or "\0" in key:
        output.note(f"{args.profile!r}: expected a non-empty overlay key in captions.{args.line}")
        return output.USAGE
    if args.save and (problems := check.unusable(profile, "overlay", "overlay_pixels")):
        output.note(f"caption check --save cannot use profile {args.profile}: " + "; ".join(problems))
        return output.USAGE
    with steamvr.background_client() as openvr:
        state = overlay.capture(openvr, [key], Path(args.save) if args.save else None, read_pixels=True,
                                bgra_keys=profiles.bgra_keys(profile) if args.save else frozenset())[0]
    rendered = state.found and state.visible and state.alpha > 0 and state.drawn_px > 0
    record = {"line": args.line, "rendered": rendered, **state.to_dict()}
    if args.view:
        record["view"] = _save_view(args.view)
    seen = (f"visible={state.visible} alpha={state.alpha:.2f} drawn_px={state.drawn_px}" if state.found
            else "overlay not found")
    text = f"{args.line}-line caption ({key}): " + ("rendered" if rendered else "not rendered") + f" ({seen})"
    if state.standby:
        text += "; pixels not read: the headset is in standby"
    elif state.found and state.error and not state.write_failed:
        text += f"; pixels not read: {overlay._display(state.error.removeprefix('image: '))}"
    if "view" in record:
        text += f"; VR View -> {record['view'].get('file') or record['view'].get('error')}"
        text += " (blank)" if record["view"].get("blank") else ""
    output.emit(record, text, args.format)
    problems = [overlay.unwritten([state])]
    if args.view and record["view"]["file"] is None:
        problems.append(f"could not save {args.view} ({record['view']['error']})")
    for problem in filter(None, problems):
        output.note(problem)
    if any(problems):
        return output.FAILED
    return output.OK if rendered else output.NOT_MET


def run(args) -> int:
    if args.action == "check":
        for option, path in (("--save", args.save), ("--view", args.view)):
            if path == "" or (host.WINDOWS and path and not path.strip(" ")):
                output.note(f"{option} requires a non-empty path")
                return output.USAGE
    if args.action == "sample":
        uia.require_supported("caption sample")
    elif args.view:
        window_capture.require_supported("caption check --view")
    profile = profiles.load(args.profile)
    return _sample(args, profile) if args.action == "sample" else _check(args, profile)
