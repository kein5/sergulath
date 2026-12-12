"""One module per subcommand. Each defines `NAME`, `HELP`, `add_arguments(parser)` and
`run(args) -> int` (an exit code from `sergulath.output`)."""

from . import (app, asr, audio, caption, chaperone, controller, driver, frame, hmd, lock, logs, overlay, profiles,
               settings, sleep, soak, steamvr, suite, tts, upgrade, view, watch)

COMMANDS = (steamvr, app, settings, sleep, watch, overlay, view, chaperone, caption, logs, frame, hmd, driver, controller,
            asr, tts, audio, soak, upgrade, suite, lock, profiles)
