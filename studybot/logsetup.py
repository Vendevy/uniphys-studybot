"""Central logging setup.

Replaces the ad-hoc `print("[DEBUG] ...")` scattered through the LLM/generation
code. Everything at DEBUG and above goes to `data/studybot.log`; WARNING and above
also surface on stderr (stdout is kept clean so it never corrupts the CLI's
question/answer flow or the dashboard's streamed responses).

Usage:
    from .logsetup import get_logger
    log = get_logger(__name__)
    log.debug("claude-cli: model=%s", model)
"""
from __future__ import annotations

import logging

from .config import DATA_DIR

_configured = False


def _configure() -> None:
    global _configured
    if _configured:
        return
    DATA_DIR.mkdir(exist_ok=True)
    root = logging.getLogger("studybot")
    root.setLevel(logging.DEBUG)
    root.propagate = False

    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    try:
        fh = logging.FileHandler(DATA_DIR / "studybot.log", encoding="utf-8")
        fh.setLevel(logging.DEBUG)
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        # Read-only filesystem / permission issue — degrade to stderr only, never crash.
        pass

    sh = logging.StreamHandler()
    sh.setLevel(logging.WARNING)
    sh.setFormatter(logging.Formatter("%(levelname)s: %(message)s"))
    root.addHandler(sh)
    _configured = True


def get_logger(name: str = "studybot") -> logging.Logger:
    _configure()
    # Names like "studybot.daily" become children of the configured "studybot" logger.
    if not name.startswith("studybot"):
        name = f"studybot.{name.rsplit('.', 1)[-1]}"
    return logging.getLogger(name)
