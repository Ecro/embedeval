"""Seeded bugs the L0/L3 checks of watchdog-006 must catch (tests/test_negatives.py).

Feed period vs timeout are compared as resolved values, so each mutation
changes one side of the relation the way a real answer could get it wrong.
"""


_INSTALL = "int wdt_channel_id = wdt_install_timeout(wdt, &wdt_cfg);"
_SETUP = "int err = wdt_setup(wdt, WDT_OPT_PAUSE_HALTED_BY_DBG);"


def _setup_before_install(code: str) -> str:
    """Swap the install and setup statements; add a comment naming them in order."""
    swapped = (
        code.replace(_INSTALL, "@@INSTALL@@", 1)
        .replace(_SETUP, _INSTALL, 1)
        .replace("@@INSTALL@@", _SETUP, 1)
    )
    return "/* Calls wdt_install_timeout() and then wdt_setup(). */\n" + swapped


NEGATIVES = [
    {
        "name": "timeout_shorter_than_feed",
        "description": "500 ms timeout against the 1 s feed period; it resets during normal feeding",
        "mutation": lambda code: code.replace(".window.max = 2000,", ".window.max = 500,", 1),
        "must_fail": ["feed_period_below_wdt_timeout"],
    },
    {
        "name": "setup_before_install",
        "description": (
            "wdt_setup() runs before wdt_install_timeout(); a header comment "
            "names the install first — the call order still decides."
        ),
        "mutation": lambda code: _setup_before_install(code),
        "must_fail": ["install_before_setup"],
    },
]
