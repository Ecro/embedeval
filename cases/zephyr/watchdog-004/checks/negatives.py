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


_MAIN_TAIL = re.compile(r"\tstruct wdt_timeout_cfg ch0_config = \{.*\Z", re.DOTALL)

_FEEDER = (
    "struct chan {\n\tint id;\n};\n\n"
    "static const struct device *wdt_dev;\n"
    "static struct chan fast_ch;\nstatic struct chan slow_ch;\n"
    "K_THREAD_STACK_DEFINE(stack0, 512);\nK_THREAD_STACK_DEFINE(stack1, 512);\n"
    "static struct k_thread thread0;\nstatic struct k_thread thread1;\n\n"
    "static void feeder(void *p1, void *p2, void *p3)\n{\n"
    "\tstruct chan *c = p1;\n\n"
    "\twhile (1) {\n\t\twdt_feed(wdt_dev, c->id);\n"
    "\t\tk_sleep(K_MSEC(500));\n\t}\n}\n\n"
    "int main(void)\n"
)


def _threaded_feeds(second: str):
    """Each channel fed by its own thread through a struct passed as p1."""

    def mutate(code: str) -> str:
        code = code.replace("int main(void)\n", _FEEDER, 1)
        install = re.search(
            r"\tstruct wdt_timeout_cfg ch0_config = \{.*?\n\tint err", code, re.DOTALL
        )
        body = install.group(0)[: -len("\tint err")] if install else ""
        return _MAIN_TAIL.sub(
            lambda _m: body
            + "\tint err = wdt_setup(wdt, WDT_OPT_PAUSE_HALTED_BY_DBG);\n\n"
            "\tif (err < 0) {\n\t\treturn -1;\n\t}\n\n"
            "\twdt_dev = wdt;\n\tfast_ch.id = ch0_id;\n\tslow_ch.id = ch1_id;\n"
            "\tk_thread_create(&thread0, stack0, 512, feeder, &fast_ch,\n"
            "\t\t\tNULL, NULL, 5, 0, K_NO_WAIT);\n"
            f"\tk_thread_create(&thread1, stack1, 512, feeder, {second},\n"
            "\t\t\tNULL, NULL, 5, 0, K_NO_WAIT);\n"
            "\treturn 0;\n}\n",
            code,
            count=1,
        )

    return mutate


def _task_wdt(fast_ms: int, slow_ms: int, slow_feed: str):
    """Two task watchdog channels over the hardware WDT, fed from main."""

    def mutate(code: str) -> str:
        code = code.replace(
            "#include <zephyr/drivers/watchdog.h>\n",
            "#include <zephyr/drivers/watchdog.h>\n"
            "#include <zephyr/task_wdt/task_wdt.h>\n",
            1,
        )
        return _MAIN_TAIL.sub(
            lambda _m: "\tif (task_wdt_init(wdt) != 0) {\n\t\treturn -1;\n\t}\n\n"
            f"\tch0_id = task_wdt_add({fast_ms}, NULL, NULL);\n"
            f"\tch1_id = task_wdt_add({slow_ms}, NULL, NULL);\n"
            "\tif (ch0_id < 0 || ch1_id < 0) {\n\t\treturn -1;\n\t}\n\n"
            "\tint iteration = 0;\n\n\twhile (1) {\n"
            '\t\tprintk("Feeding fast channel\\n");\n\t\ttask_wdt_feed(ch0_id);\n'
            "\t\tif (iteration % 8 == 0) {\n"
            '\t\t\tprintk("Feeding slow channel\\n");\n'
            f"\t\t\ttask_wdt_feed({slow_feed});\n"
            "\t\t}\n\t\titeration++;\n\t\tk_sleep(K_MSEC(500));\n\t}\n\n"
            "\treturn 0;\n}\n",
            code,
            count=1,
        )

    return mutate


_SETUP_ERR = (
    "\tint err = wdt_setup(wdt, WDT_OPT_PAUSE_HALTED_BY_DBG);\n\n\tif (err < 0) {\n"
)


def _shared_window_reboot_on_error(code: str) -> str:
    """Both channels share one window; the only sys_reboot() is an error path."""
    code = code.replace(".window.max = 5000,", ".window.max = 1000,", 1)
    return code.replace(
        _SETUP_ERR,
        _SETUP_ERR + "\t\tsys_reboot(SYS_REBOOT_COLD);\n",
        1,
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
    {
        "name": "threads_feed_same_struct",
        "description": "two feeder threads are both handed the fast channel's struct, "
        "so the slow channel is never fed",
        "mutation": _threaded_feeds("&fast_ch"),
        "must_fail": [
            "both_channels_fed",
            "feeds_both_channels",
            "each_channel_fed_with_own_id",
        ],
    },
    {
        "name": "task_wdt_same_timeout",
        "description": "two task watchdog channels with the same 1000 ms period",
        "mutation": _task_wdt(1000, 1000, "ch1_id"),
        "must_fail": ["distinct_channel_timeouts"],
    },
    {
        "name": "task_wdt_slow_channel_never_fed",
        "description": "two task watchdog channels, but the slow branch feeds the "
        "fast one",
        "mutation": _task_wdt(1000, 5000, "ch0_id"),
        "must_fail": ["both_channels_fed", "feeds_both_channels"],
    },
    {
        "name": "shared_window_reboot_only_on_error",
        "description": "both channels share one window; a sys_reboot() on a setup "
        "error is not a per-channel deadline",
        "mutation": _shared_window_reboot_on_error,
        "must_fail": ["distinct_channel_timeouts"],
    },
]


_TASK_HELPER = (
    "struct wd_task {\n\tuint32_t timeout_ms;\n\tint id;\n};\n\n"
    "static struct wd_task fast_task = { .timeout_ms = {fast} };\n"
    "static struct wd_task slow_task = { .timeout_ms = {slow} };\n\n"
    "static int add_channel(struct wd_task *task)\n{\n"
    "\ttask->id = task_wdt_add(task->timeout_ms, NULL, NULL);\n"
    "\treturn task->id;\n}\n\n"
    "int main(void)\n"
)


def _task_wdt_helper(fast_ms: int, slow_ms: int):
    """Task watchdog channels added through a helper that reads the period
    from the task struct passed to it."""

    def mutate(code: str) -> str:
        code = _task_wdt(fast_ms, slow_ms, "ch1_id")(code)
        code = code.replace(
            "int main(void)\n",
            _TASK_HELPER.replace("{fast}", str(fast_ms)).replace(
                "{slow}", str(slow_ms)
            ),
            1,
        )
        return code.replace(
            f"\tch0_id = task_wdt_add({fast_ms}, NULL, NULL);\n"
            f"\tch1_id = task_wdt_add({slow_ms}, NULL, NULL);\n",
            "\tch0_id = add_channel(&fast_task);\n"
            "\tch1_id = add_channel(&slow_task);\n",
            1,
        )

    return mutate


_DEADLINE_TIMER = (
    "#include <zephyr/sys/reboot.h>\n\n"
    "static void slow_deadline_expired(struct k_timer *t)\n{\n"
    "\tARG_UNUSED(t);\n\tsys_reboot(SYS_REBOOT_COLD);\n}\n\n"
    "K_TIMER_DEFINE(slow_deadline, slow_deadline_expired, NULL);\n\n"
    "int main(void)\n"
)


def _shared_window_deadline_timer(rearm_in_loop: bool):
    """Both channels share the 1000 ms window; a k_timer that reboots stands
    for the slow channel's own deadline."""

    def mutate(code: str) -> str:
        code = code.replace(".window.max = 5000,", ".window.max = 1000,", 1)
        code = code.replace("int main(void)\n", _DEADLINE_TIMER, 1)
        code = code.replace(
            "\tint iteration = 0;\n",
            "\tk_timer_start(&slow_deadline, K_MSEC(5000), K_NO_WAIT);\n\n"
            "\tint iteration = 0;\n",
            1,
        )
        if rearm_in_loop:
            code = code.replace(
                "\t\t\twdt_feed(wdt, ch1_id);\n",
                "\t\t\twdt_feed(wdt, ch1_id);\n"
                "\t\t\tk_timer_start(&slow_deadline, K_MSEC(5000), K_NO_WAIT);\n",
                1,
            )
        return code

    return mutate


def _shared_window_run_flag(code: str) -> str:
    """Both channels share one window; the slow feed loop runs while a flag
    another function clears is set (no deadline compared)."""
    code = code.replace(".window.max = 5000,", ".window.max = 1000,", 1)
    code = code.replace(
        "int main(void)\n",
        "static volatile bool running = true;\n\n"
        "void stop_feeding(void)\n{\n\trunning = false;\n}\n\nint main(void)\n",
        1,
    )
    return code.replace("\twhile (1) {\n", "\twhile (running) {\n", 1)


NEGATIVES += [
    {
        "name": "task_wdt_helper_same_period",
        "description": "task watchdog channels added through a helper reading "
        "the period from task structs that both say 1000 ms",
        "mutation": _task_wdt_helper(1000, 1000),
        "must_fail": ["distinct_channel_timeouts"],
    },
    {
        "name": "shared_window_deadline_timer_never_rearmed",
        "description": "shared window plus a rebooting k_timer started once in "
        "main and never re-armed: not a per-channel deadline",
        "mutation": _shared_window_deadline_timer(rearm_in_loop=False),
        "must_fail": ["distinct_channel_timeouts"],
    },
    {
        "name": "shared_window_feed_loop_run_flag",
        "description": "shared window; the feed loop is gated only by a run flag, "
        "not by a deadline",
        "mutation": _shared_window_run_flag,
        "must_fail": ["distinct_channel_timeouts"],
    },
]
