import json
import sys
from pathlib import Path

import pytest
from log_budget import replay, session
from loggers import handlers

for name, boot, polls, seconds in [
    ("idle", session.BOOT_REQUESTS, session.IDLE_POLLS, 1800),
    (
        "failure",
        (("GET", "/api/settings", 500),) * 8 + (("POST", "/api/auth/login", 200),),
        {},
        1,
    ),
]:
    with pytest.MonkeyPatch.context() as mp:
        r = replay.replay(handlers, mp, polls, seconds, boot)
        print(name, len(r.sent), r.emitted)
        with Path(name + sys.argv[1] + ".log").open("w") as out:
            for level, event, kw in r.capture.events:
                print(
                    json.dumps(
                        dict(level=level, event=event, **kw), separators=(",", ":")
                    ),
                    file=out,
                )
