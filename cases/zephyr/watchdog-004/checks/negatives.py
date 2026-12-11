"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re

_HELPER = (
    "static int install_channel(const struct device *dev, uint32_t timeout_ms)\n"
    "{\n"
    "\tstruct wdt_timeout_cfg cfg = {\n"
    "\t\t.flags = WDT_FLAG_RESET_SOC,\n"
    "\t\t.window.min = 0,\n"
    "\t\t.window.max = timeout_ms,\n"
    "\t\t.callback = NULL,\n"
    "\t};\n\n"
    "\treturn wdt_install_timeout(dev, &cfg);\n"
    "}\n\n"
    "int main(void)\n"
)


def _helper_same_timeout(code: str) -> str:
    """Both channels installed through a helper, but with the same timeout."""
    code = code.replace("int main(void)\n", _HELPER, 1)
    return re.sub(
        r"\tstruct wdt_timeout_cfg ch0_config = \{.*?ch1_id = wdt_install_timeout\(wdt, &ch1_config\);\n",
        "\tch0_id = install_channel(wdt, 1000);\n\tch1_id = install_channel(wdt, 1000);\n",
        code,
        flags=re.DOTALL,
    )


NEGATIVES = [
    {
        "name": "second_channel_not_installed",
        "description": "only one channel is installed; the second 'channel' reuses its ID",
        "mutation": lambda code: code.replace(
            "ch1_id = wdt_install_timeout(wdt, &ch1_config);", "ch1_id = ch0_id;"
        ),
        "must_fail": [
            "two_channels_installed",
            "separate_channel_ids",
            "channel_ids_stored_separately",
        ],
    },
    {
        "name": "both_ids_in_one_variable",
        "description": "both installs write the same variable, so one channel ID is lost",
        "mutation": lambda code: code.replace(
            "ch1_id = wdt_install_timeout(", "ch0_id = wdt_install_timeout("
        ),
        "must_fail": ["separate_channel_ids", "channel_ids_stored_separately"],
    },
    {
        "name": "same_timeout_both_channels",
        "description": "the slow channel gets the fast channel's timeout",
        "mutation": lambda code: code.replace(".window.max = 5000,", ".window.max = 1000,"),
        "must_fail": ["distinct_channel_timeouts"],
    },
    {
        "name": "helper_called_with_same_timeout",
        "description": "an install helper is called twice with the same timeout argument",
        "mutation": _helper_same_timeout,
        "must_fail": ["distinct_channel_timeouts"],
    },
    {
        "name": "ch1_branch_feeds_ch0",
        "description": "the 'channel 1' branch feeds channel 0, so channel 1 is never fed",
        "mutation": lambda code: code.replace(
            "wdt_feed(wdt, ch1_id);", "wdt_feed(wdt, ch0_id);", 1
        ),
        "must_fail": ["each_channel_fed_with_own_id"],
    },
    {
        "name": "slow_channel_no_reset",
        "description": "the slow channel is installed with WDT_FLAG_RESET_NONE",
        "mutation": lambda code: code.replace(
            ".flags = WDT_FLAG_RESET_SOC,\n\t\t.window.min = 0,\n\t\t.window.max = 5000,",
            ".flags = WDT_FLAG_RESET_NONE,\n\t\t.window.min = 0,\n\t\t.window.max = 5000,",
            1,
        ),
        "must_fail": ["no_channel_without_reset"],
    },
    # --- feed timing relations (round 2 hardening) ---
    {
        "name": "ch1_fed_too_late",
        "description": "channel 1 fed every 12 x 500 ms = 6 s against its 5 s timeout",
        "mutation": lambda code: code.replace("iteration % 8 == 0", "iteration % 12 == 0", 1),
        "must_fail": ["each_channel_fed_within_timeout"],
    },
    {
        "name": "ch0_fed_too_late",
        "description": "loop period 1200 ms against channel 0's 1000 ms timeout",
        "mutation": lambda code: code.replace("k_sleep(K_MSEC(500));", "k_sleep(K_MSEC(1200));", 1),
        "must_fail": ["each_channel_fed_within_timeout"],
    },
]


def _feed_helper(code: str) -> str:
    """Both feeds go through one helper taking the channel ID."""
    return code.replace(
        "int main(void)",
        "static void feed_channel(const struct device *dev, int id)\n{\n"
        "\twdt_feed(dev, id);\n}\n\nint main(void)",
        1,
    ).replace("wdt_feed(wdt, ch0_id);", "feed_channel(wdt, ch0_id);", 1).replace(
        "wdt_feed(wdt, ch1_id);", "feed_channel(wdt, ch1_id);", 1
    )


NEGATIVES += [
    {
        "name": "channel0_fed_twice",
        "description": "both feed calls name channel 0; channel 1 is never fed",
        "mutation": lambda code: code.replace(
            "wdt_feed(wdt, ch1_id);", "wdt_feed(wdt, ch0_id);", 1
        ),
        "must_fail": ["both_channels_fed", "feeds_both_channels"],
    },
    {
        "name": "helper_fed_channel0_twice",
        "description": "a feed helper is called twice with channel 0; channel 1 is never fed",
        "mutation": lambda code: _feed_helper(code).replace(
            "feed_channel(wdt, ch1_id);", "feed_channel(wdt, ch0_id);", 1
        ),
        "must_fail": [
            "both_channels_fed",
            "feeds_both_channels",
            "each_channel_fed_with_own_id",
        ],
    },
]
