"""Press buttons and check boxes in a desktop app by their accessible names: through Windows UI
Automation on Windows, and through AT-SPI (the accessibility bus) on Linux.

A step looks in the app's main window first and then in its other top-level windows (from the
profile's `[app.other_windows]`; ASTAROT 0.7 shows its settings in a window of their own).

Windows runs Windows PowerShell's built-in UIAutomationClient, so no Python package is needed. Each
step waits for its control (a button, check box, radio button, tab or text field), then uses the
first pattern it offers: Invoke, Toggle, SelectionItem (select; radio buttons and tabs) or
ExpandCollapse (expand only). Nothing here moves the mouse or takes the foreground.

Linux runs the same steps through AT-SPI with the system's Python and its GObject bindings
(`gi` with the Atspi 2.0 typelib: python-gobject and at-spi2-core on Arch, python3-gi and
gir1.2-atspi-2.0 on Debian), again with no package in SERGULATH's own environment. A GTK app such
as ASTAROT (WebKitGTK) shows its page's controls there; a push button is pressed with its first
action, a toggle button or check box toggled, a radio button or tab selected unless it already
is, and a text field set through its editable text. WebKitGTK 2.54.5 gives a page's fields no
editable text, so setting one fails there. A disabled control is not pressed: the step fails. The
app has to run without NO_AT_BRIDGE=1 (`sergulath app start` takes it out). The Python is
SERGULATH_ATSPI_PYTHON, else this one when it has `gi`, else /usr/bin/python3.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
from dataclasses import dataclass

from . import host

UNSUPPORTED = "it goes through Windows UI Automation (Windows) or AT-SPI (Linux)"
WINDOWS_ONLY = UNSUPPORTED  # the old name, kept for callers
LONGEST_WAIT_S = 1_000_000  # Python refuses to wait for a program for more than about 24 days

_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes
$req = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($env:SERGULATH_UIA)) | ConvertFrom-Json
$A = [Windows.Automation.AutomationElement]
$ofPid = New-Object Windows.Automation.PropertyCondition($A::ProcessIdProperty, [int]$req.pid)
# The app's top-level windows to search, in order: the main window first, then the others (the
# settings window). Looked up again on every try, as a step can open or close one.
function Get-Windows {
  $found = @()
  $tops = @($A::RootElement.FindAll([Windows.Automation.TreeScope]::Children, $ofPid))
  foreach ($w in $req.windows) {
    foreach ($t in $tops) {
      try { if ($t.Current.Name -eq [string]$w.title) { $found += ,@([string]$w.role, $t) } } catch {}
    }
  }
  return ,$found
}
$results = @()
$main = 0
foreach ($pair in (Get-Windows)) { if ($pair[0] -eq 'main') { $main++ } }
if ($main -eq 0) { @{ ok = $false; error = "window not found"; steps = @() } | ConvertTo-Json -Compress -Depth 4; exit }
$buttons = New-Object Windows.Automation.OrCondition(
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, [Windows.Automation.ControlType]::Button)),
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, [Windows.Automation.ControlType]::CheckBox)),
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, [Windows.Automation.ControlType]::RadioButton)),
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, [Windows.Automation.ControlType]::TabItem)),
  (New-Object Windows.Automation.PropertyCondition($A::ControlTypeProperty, [Windows.Automation.ControlType]::Edit)))
function Find-Button($name, $prefix) {
  # The first window (in the order asked) that has the control wins: the main window, then the
  # settings window. A window that closes while it is read is skipped.
  foreach ($pair in (Get-Windows)) {
    try {
      foreach ($b in $pair[1].FindAll([Windows.Automation.TreeScope]::Descendants, $buttons)) {
        $n = $b.Current.Name
        if (($prefix -and $n.StartsWith($name)) -or (-not $prefix -and $n -eq $name)) { return ,@($pair[0], $b) }
      }
    } catch {}
  }
  return $null
}
foreach ($s in $req.steps) {
  $deadline = (Get-Date).AddSeconds([double]$s.timeout)
  $hit = $null
  do { $hit = Find-Button $s.name ([bool]$s.prefix); if (-not $hit) { Start-Sleep -Milliseconds 200 } } while (-not $hit -and (Get-Date) -lt $deadline)
  if (-not $hit) {
    $results += @{ name = $s.name; ok = [bool]$s.optional; done = 'not found' }
    if ($s.optional) { continue } else { break }
  }
  $role = $hit[0]; $el = $hit[1]
  if ($s.check_only) { $results += @{ name = $s.name; ok = $true; done = 'found'; window = $role }; continue }
  $p = $null
  if ($s.value -ne $null) {
    if ($el.TryGetCurrentPattern([Windows.Automation.ValuePattern]::Pattern, [ref]$p)) { $p.SetValue([string]$s.value); $results += @{ name = $s.name; ok = $true; done = 'set'; window = $role } }
    else { $results += @{ name = $s.name; ok = $false; done = 'no value pattern'; window = $role }; break }
    Start-Sleep -Milliseconds ([int]$s.settle_ms); continue
  }
  if ($el.TryGetCurrentPattern([Windows.Automation.InvokePattern]::Pattern, [ref]$p)) { $p.Invoke(); $done = 'invoke' }
  elseif ($el.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern, [ref]$p)) { $p.Toggle(); $done = 'toggle' }
  elseif ($el.TryGetCurrentPattern([Windows.Automation.SelectionItemPattern]::Pattern, [ref]$p)) {
    # Radio buttons and tabs: selecting one that is already selected changes nothing.
    if ($p.Current.IsSelected) { $done = 'already selected' } else { $p.Select(); $done = 'select' }
  }
  elseif ($el.TryGetCurrentPattern([Windows.Automation.ExpandCollapsePattern]::Pattern, [ref]$p)) {
    if ($p.Current.ExpandCollapseState -ne 'Expanded') { $p.Expand(); $done = 'expand' } else { $done = 'already expanded' }
  } else { $results += @{ name = $s.name; ok = $false; done = 'no usable pattern'; window = $role }; break }
  $results += @{ name = $s.name; ok = $true; done = $done; window = $role }
  Start-Sleep -Milliseconds ([int]$s.settle_ms)
}
$ok = ($results.Count -eq $req.steps.Count) -and -not ($results | Where-Object { -not $_.ok })
@{ ok = $ok; steps = $results } | ConvertTo-Json -Compress -Depth 4
"""


# The AT-SPI side, run by the system's Python: the same request and the same answer as _SCRIPT.
_ATSPI_SCRIPT = r"""
import base64, json, os, sys, time
try:
    import gi
    gi.require_version("Atspi", "2.0")
    from gi.repository import Atspi
except (ImportError, ValueError) as e:
    print(json.dumps({"ok": False, "error": "AT-SPI is not available to %s: %s" % (sys.executable, e)}))
    sys.exit(0)

req = json.loads(base64.b64decode(os.environ["SERGULATH_UIA"]).decode("utf-8"))
R, S = Atspi.Role, Atspi.StateType
PRESS = {R.PUSH_BUTTON}
TOGGLE = {R.TOGGLE_BUTTON, R.CHECK_BOX} | ({R.SWITCH} if hasattr(R, "SWITCH") else set())
SELECT = {R.RADIO_BUTTON, R.PAGE_TAB}
FIELDS = {R.ENTRY, R.PASSWORD_TEXT}
CONTROLS = PRESS | TOGGLE | SELECT | FIELDS | {R.TEXT}  # TEXT only when editable (a text area)
LIMIT = 20000


def app_of(pid):
    desktop = Atspi.get_desktop(0)
    for i in range(desktop.get_child_count()):
        a = desktop.get_child_at_index(i)
        try:
            if a is not None and a.get_process_id() == pid:
                return a
        except Exception:
            pass
    return None


def tops():
    a = app_of(int(req["pid"]))
    found = []
    if a is None:
        return found
    for i in range(a.get_child_count()):
        w = a.get_child_at_index(i)
        try:
            if w is not None:
                found.append(w)
        except Exception:
            pass
    return found


def states(el):
    try:
        return el.get_state_set()
    except Exception:
        return None


def get_windows():
    # The app's top-level windows to search, in order (main first); looked up on every try.
    found = []
    windows = tops()
    for w in req.get("windows", []):
        for t in windows:
            try:
                if t.get_name() == str(w["title"]):
                    found.append((str(w["role"]), t))
            except Exception:
                pass
    return found


def descendants(root):
    stack, seen = [root], 0
    while stack and seen < LIMIT:
        node = stack.pop()
        seen += 1
        try:
            n = node.get_child_count()
        except Exception:
            continue
        children = []
        for i in range(n):
            try:
                c = node.get_child_at_index(i)
            except Exception:
                c = None
            if c is not None:
                children.append(c)
        for c in reversed(children):
            yield c
            stack.append(c)


def find(name, prefix):
    for role, window in get_windows():
        try:
            for el in descendants(window):
                try:
                    kind = el.get_role()
                    if kind == R.UNKNOWN and not is_summary(el):
                        continue
                    if kind not in CONTROLS and kind != R.UNKNOWN:
                        continue
                    if kind == R.TEXT and not (states(el) and states(el).contains(S.EDITABLE)):
                        continue
                    n = el.get_name() or ""
                except Exception:
                    continue
                if (prefix and n.startswith(name)) or (not prefix and n == name):
                    return role, el
        except Exception:
            pass
    return None


def is_summary(el):
    # A <details> fold's <summary>: WebKitGTK gives it no role, WebView2 a button (pressed alike).
    try:
        return (el.get_attributes() or {}).get("tag") == "summary"
    except Exception:
        return False


def act(el):
    action = el.get_action_iface()
    if action is None or action.get_n_actions() < 1:
        return False
    # The action's own name (get_name from at-spi2-core 2.48); an Accessible's get_name is another.
    name_of = getattr(Atspi.Action, "get_name", None) or Atspi.Action.get_action_name
    names = [(name_of(action, i) or "").lower() for i in range(action.get_n_actions())]
    for wanted in ("click", "press", "activate", "toggle", "select", "jump"):
        if wanted in names:
            return action.do_action(names.index(wanted))
    return action.do_action(0)


if req.get("mode") == "windows":
    listed = []
    for t in tops():
        st = states(t)
        try:
            listed.append({"title": t.get_name(), "role": t.get_role_name(),
                           "showing": bool(st and st.contains(S.SHOWING)),
                           "minimized": bool(st and st.contains(S.ICONIFIED))})
        except Exception:
            pass
    print(json.dumps({"ok": True, "windows": listed}, ensure_ascii=False))
    sys.exit(0)

if not any(role == "main" for role, _ in get_windows()):
    print(json.dumps({"ok": False, "error": "window not found", "steps": []}))
    sys.exit(0)

results = []
for s in req["steps"]:
    deadline = time.monotonic() + float(s["timeout"])
    hit = find(s["name"], bool(s.get("prefix")))
    while hit is None and time.monotonic() < deadline:
        time.sleep(0.2)
        hit = find(s["name"], bool(s.get("prefix")))
    if hit is None:
        results.append({"name": s["name"], "ok": bool(s.get("optional")), "done": "not found"})
        if s.get("optional"):
            continue
        break
    role, el = hit
    if s.get("check_only"):
        results.append({"name": s["name"], "ok": True, "done": "found", "window": role})
        continue
    try:
        kind = el.get_role()
        st = states(el)
        if s.get("value") is not None:
            text = el.get_editable_text_iface()
            if text is None:
                results.append({"name": s["name"], "ok": False, "done": "no value pattern", "window": role,
                                "reason": "the app has no way to set this text through AT-SPI (WebKitGTK has none for a "
                                          "web page's fields)"})
                break
            text.set_text_contents(str(s["value"]))
            results.append({"name": s["name"], "ok": True, "done": "set", "window": role})
            time.sleep(int(s["settle_ms"]) / 1000)
            continue
        if kind in SELECT and st and (st.contains(S.SELECTED) or st.contains(S.CHECKED)):
            done = "already selected"
        elif st and not st.contains(S.SENSITIVE):  # GTK 3 says it did the action, but the control ignores it
            results.append({"name": s["name"], "ok": False, "done": "disabled", "window": role})
            break
        elif kind in SELECT:
            done = "select" if act(el) else None
        elif kind in TOGGLE:
            done = "toggle" if act(el) else None
        elif kind in PRESS or kind == R.UNKNOWN:
            done = "invoke" if act(el) else None
        else:
            done = None
    except Exception as e:
        results.append({"name": s["name"], "ok": False, "done": "error: %s" % e, "window": role})
        break
    if done is None:
        results.append({"name": s["name"], "ok": False, "done": "no usable pattern", "window": role})
        if kind == R.UNKNOWN:  # a <summary>
            results[-1]["reason"] = "WebKitGTK presses a <summary> only if it has a click handler of its own or role=button"
        break
    results.append({"name": s["name"], "ok": True, "done": done, "window": role})
    time.sleep(int(s["settle_ms"]) / 1000)
ok = len(results) == len(req["steps"]) and all(r["ok"] for r in results)
print(json.dumps({"ok": ok, "steps": results}, ensure_ascii=False))
"""


def require_supported(feature: str = "pressing the app's buttons") -> None:
    if not (host.WINDOWS or host.LINUX):
        raise host.NotSupportedHere(feature, UNSUPPORTED)


_PYTHON: str | None = None


def atspi_python() -> str:
    """A Python that has AT-SPI's GObject bindings (see the module's notes)."""
    global _PYTHON
    if _PYTHON:
        return _PYTHON
    probe = "import gi; gi.require_version('Atspi', '2.0'); from gi.repository import Atspi"
    candidates = [os.environ.get("SERGULATH_ATSPI_PYTHON"), sys.executable, "/usr/bin/python3"]
    for candidate in [c for c in candidates if c]:
        try:
            if subprocess.run([candidate, "-c", probe], capture_output=True, timeout=20).returncode == 0:
                _PYTHON = candidate
                return candidate
        except (OSError, subprocess.TimeoutExpired):
            continue
    raise RuntimeError("AT-SPI's Python bindings were not found: install python-gobject and at-spi2-core "
                       "(python3-gi and gir1.2-atspi-2.0 on Debian), or set SERGULATH_ATSPI_PYTHON to a Python "
                       "that has them")


def _parse_helper_output(completed: subprocess.CompletedProcess[str], backend: str, *, tail: bool = False) -> dict:
    # Text mode normalizes line endings. Unicode separators can be part of a JSON string.
    out = completed.stdout.strip().rpartition("\n")[2]
    if completed.returncode != 0 or not out:
        error = (completed.stderr or "no output").strip()
        return {"ok": False, "error": error[-500:] if tail else error[:500]}
    try:
        parsed = json.loads(out)
    except json.JSONDecodeError as e:
        return {"ok": False, "error": f"{backend} returned invalid JSON: {e.msg}"}
    if not isinstance(parsed, dict):
        return {"ok": False, "error": f"{backend} returned unexpected JSON: {type(parsed).__name__}"}
    if not isinstance(parsed.get("ok"), bool):
        return {"ok": False, "error": f"{backend} returned an invalid response: expected boolean ok"}
    return parsed


def _run_atspi(request: dict, timeout: float) -> dict:
    env = {**os.environ, "SERGULATH_UIA": base64.b64encode(json.dumps(request, ensure_ascii=False).encode()).decode()}
    try:
        completed = subprocess.run([atspi_python(), "-c", _ATSPI_SCRIPT], capture_output=True, text=True,
                                   encoding="utf-8", env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"AT-SPI did not answer within {timeout:.0f} s"}
    return _parse_helper_output(completed, "AT-SPI", tail=True)


def top_windows(pid: int) -> list[dict]:
    """Linux: the app's top-level windows on the accessibility bus, as {title, role, showing,
    minimized}; [] when the app is not there (not running, or started with NO_AT_BRIDGE=1)."""
    result = _run_atspi({"mode": "windows", "pid": pid}, timeout=30)
    return result.get("windows", []) if result.get("ok") else []


@dataclass
class Step:
    name: str
    prefix: bool = False  # match names that start with `name`
    optional: bool = False  # a missing button does not stop the run
    check_only: bool = False  # only wait until the button exists
    value: str | None = None  # set this text in a field (Edit) instead of pressing
    timeout: float = 5.0
    settle_ms: int = 400

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def windows_for(profile_app: dict) -> list[dict]:
    """The app's windows to look for controls in, in order: its main window, then the other
    windows the profile names (`other_windows`, such as ASTAROT 0.7's settings window)."""
    found = [{"title": profile_app["main_window_title"], "role": "main"}]
    for role, titles in profile_app.get("other_windows", {}).items():
        for title in [titles] if isinstance(titles, str) else titles:
            found.append({"title": title, "role": role})
    return found


def press(pid: int, windows: str | list[dict], steps: list[Step]) -> dict:
    """Run the steps in the app's top-level windows; return {ok, steps|error}.

    `windows` is a main window's title, or a list from `windows_for`: each step uses the control
    in the first window that has it, and its result says which window ("window": the role).
    The main window has to be there; the others may open and close as the steps go.
    An app that does not answer fails the press 60 s after the steps' own waits have passed."""
    require_supported()
    if isinstance(windows, str):
        windows = [{"title": windows, "role": "main"}]
    request = {"pid": pid, "windows": windows, "steps": [s.to_dict() for s in steps]}
    timeout = min(60 + sum(s.timeout + s.settle_ms / 1000 for s in steps), LONGEST_WAIT_S)
    if not host.WINDOWS:
        return _run_atspi(request, timeout)
    env = {"SERGULATH_UIA": base64.b64encode(json.dumps(request, ensure_ascii=False).encode("utf-8")).decode()}

    try:
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", _SCRIPT],
            capture_output=True, text=True, encoding="utf-8", env={**os.environ, **env}, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"UI Automation did not answer within {timeout:.0f} s"}
    return _parse_helper_output(completed, "UI Automation")
