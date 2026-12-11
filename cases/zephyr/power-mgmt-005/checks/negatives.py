"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

import re

_SUSPEND_ALL = re.compile(r"static int suspend_all\(void\)\n\{.*?\n\}\n", re.DOTALL)


def _replace_suspend_all(body: str):
    return lambda code: _SUSPEND_ALL.sub(lambda _m: body, code, count=1)


# A loop over a three-device table that only runs twice (dev_a never suspended).
_LOOP_RUNS_TWICE = """static int suspend_all(void)
{
	const struct device *tbl[] = { dev_a, dev_b, dev_c };
	int ret;

	for (int i = 2; i > 0; i--) {
		ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);
		if (ret < 0) {
			for (int j = i + 1; j < 3; j++) {
				pm_device_action_run(tbl[j], PM_DEVICE_ACTION_RESUME);
			}
			return ret;
		}
	}
	return 0;
}
"""

# A full-range loop over a table that lists only two of the three devices.
_TABLE_OF_TWO = """static int suspend_all(void)
{
	const struct device *tbl[] = { dev_b, dev_c };
	int ret;

	for (int i = (int)ARRAY_SIZE(tbl) - 1; i >= 0; i--) {
		ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);
		if (ret < 0) {
			for (int j = i + 1; j < (int)ARRAY_SIZE(tbl); j++) {
				pm_device_action_run(tbl[j], PM_DEVICE_ACTION_RESUME);
			}
			return ret;
		}
	}
	return 0;
}
"""

NEGATIVES = [
    {
        "name": "dev_a_never_suspended",
        "description": "suspend_all suspends dev_c and dev_b but not dev_a",
        "mutation": lambda code: code.replace(
            "\tret = pm_device_action_run(dev_a, PM_DEVICE_ACTION_SUSPEND);",
            "\tret = 0;",
        ),
        "must_fail": ["all_three_devices_suspended"],
    },
    {
        "name": "suspend_loop_runs_twice",
        "description": "suspend loop over the three-device table stops before index 0",
        "mutation": _replace_suspend_all(_LOOP_RUNS_TWICE),
        "must_fail": ["all_three_devices_suspended"],
    },
    {
        "name": "suspend_table_has_two_devices",
        "description": "suspend loop covers its whole table, but the table omits dev_a",
        "mutation": _replace_suspend_all(_TABLE_OF_TWO),
        "must_fail": ["all_three_devices_suspended"],
    },
]


def _swap_in(code: str, start: str, end: str, a: str, b: str) -> str:
    """Swap identifiers ``a`` and ``b`` between markers ``start`` and ``end``."""
    i = code.index(start)
    j = code.index(end, i)
    body = code[i:j].replace(a, "@@X@@").replace(b, a).replace("@@X@@", b)
    return code[:i] + body + code[j:]


NEGATIVES += [
    {
        "name": "suspend_order_reversed",
        "description": "suspend_all suspends dev_a (the provider) first and dev_c last",
        "mutation": lambda c: _swap_in(
            c, "static int suspend_all(void)", "static int resume_all(void)", "dev_c", "dev_a"
        ),
        "must_fail": ["suspend_order_dependents_first"],
    },
    {
        "name": "resume_order_reversed",
        "description": "resume_all resumes dev_c before its provider dev_a",
        "mutation": lambda c: _swap_in(
            c, "static int resume_all(void)", "int main(void)", "dev_a", "dev_c"
        ),
        "must_fail": ["resume_order_providers_first"],
    },
    {
        "name": "no_rollback_on_last_failure",
        "description": "a dev_a suspend failure returns without resuming dev_b/dev_c",
        "mutation": lambda c: c.replace(
            "\t\tpm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);\n\t\tdev_b_suspended = false;\n"
            "\t\tpm_device_action_run(dev_c, PM_DEVICE_ACTION_RESUME);\n\t\tdev_c_suspended = false;\n",
            "",
            1,
        ),
        "must_fail": ["rollback_resumes_suspended_in_reverse"],
    },
    {
        "name": "partial_rollback",
        "description": "rollback after a dev_a failure resumes dev_b but leaves dev_c suspended",
        "mutation": lambda c: c.replace(
            "\t\tdev_b_suspended = false;\n\t\tpm_device_action_run(dev_c, PM_DEVICE_ACTION_RESUME);\n"
            "\t\tdev_c_suspended = false;\n",
            "\t\tdev_b_suspended = false;\n",
            1,
        ),
        "must_fail": ["rollback_resumes_suspended_in_reverse"],
    },
    {
        "name": "rollback_wrong_order",
        "description": "rollback resumes dev_c before its provider dev_b",
        "mutation": lambda c: c.replace(
            "\t\tpm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);\n\t\tdev_b_suspended = false;\n"
            "\t\tpm_device_action_run(dev_c, PM_DEVICE_ACTION_RESUME);\n\t\tdev_c_suspended = false;\n",
            "\t\tpm_device_action_run(dev_c, PM_DEVICE_ACTION_RESUME);\n\t\tdev_c_suspended = false;\n"
            "\t\tpm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);\n\t\tdev_b_suspended = false;\n",
            1,
        ),
        "must_fail": ["rollback_resumes_suspended_in_reverse"],
    },
    {
        "name": "resume_without_state_check",
        "description": "resume_all resumes dev_b without checking it was suspended",
        "mutation": lambda c: c.replace(
            "\tif (dev_b_suspended) {\n\t\tret = pm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);",
            "\t{\n\t\tret = pm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);",
            1,
        ),
        "must_fail": ["each_resume_state_checked", "state_checked_before_resume"],
    },
    {
        "name": "suspend_failure_returns_0",
        "description": "a failed dev_c suspend is reported as success",
        "mutation": lambda c: c.replace(
            "\t\tprintk(\"Failed to suspend dev_c: %d\\n\", ret);\n\t\treturn ret;",
            "\t\tprintk(\"Failed to suspend dev_c: %d\\n\", ret);\n\t\treturn 0;",
            1,
        ),
        "must_fail": ["suspend_failure_propagated"],
    },
    {
        "name": "flag_not_set",
        "description": "dev_b's suspended flag is never set, so resume_all leaves dev_b suspended",
        "mutation": lambda c: c.replace("\tdev_b_suspended = true;\n", "", 1),
        "must_fail": ["suspended_state_recorded"],
    },
    {
        "name": "default_returns_0",
        "description": "unsupported PM actions report success",
        "mutation": lambda c: c.replace("\tdefault:\n\t\treturn -ENOTSUP;", "\tdefault:\n\t\treturn 0;", 1),
        "must_fail": ["unsupported_action_rejected"],
    },
    {
        "name": "no_rollback_at_all",
        "description": "a failed suspend returns without resuming the devices already suspended",
        "mutation": lambda c: c.replace(
            "\t\tpm_device_action_run(dev_c, PM_DEVICE_ACTION_RESUME);\n", ""
        ).replace("\t\tpm_device_action_run(dev_b, PM_DEVICE_ACTION_RESUME);\n", ""),
        "must_fail": ["rollback_on_failure", "rollback_resumes_suspended_in_reverse"],
    },
]


_RESUME_ALL = re.compile(r"static int resume_all\(void\)\n\{.*?\n\}\n", re.DOTALL)


def _precheck_resume_all(check_header: str, on_fail: str):
    """resume_all that checks every device in one loop, then resumes them all
    in a second loop over ``for (size_t i = 0; i < 3; i++)``."""
    body = (
        "static bool *const flags[] = {\n"
        "\t&dev_a_suspended, &dev_b_suspended, &dev_c_suspended,\n};\n\n"
        "static bool was_suspended(const struct device *dev)\n{\n"
        "\tfor (size_t k = 0; k < 3; k++) {\n"
        "\t\tif ((k == 0 && dev == dev_a) || (k == 1 && dev == dev_b) ||\n"
        "\t\t    (k == 2 && dev == dev_c)) {\n"
        "\t\t\treturn *flags[k];\n\t\t}\n\t}\n\treturn false;\n}\n\n"
        "static int resume_all(void)\n{\n"
        "\tconst struct device *order[] = { dev_a, dev_b, dev_c };\n\tint ret;\n\n"
        f"\tfor ({check_header}) {{\n"
        "\t\tif (!was_suspended(order[i])) {\n"
        "\t\t\tprintk(\"%s not suspended\\n\", order[i]->name);\n"
        f"{on_fail}"
        "\t\t}\n\t}\n\n"
        "\tfor (size_t i = 0; i < 3; i++) {\n"
        "\t\tret = pm_device_action_run(order[i], PM_DEVICE_ACTION_RESUME);\n"
        "\t\tif (ret < 0) {\n\t\t\treturn ret;\n\t\t}\n"
        "\t\t*flags[i] = false;\n\t}\n\treturn 0;\n}\n"
    )
    return lambda code: _RESUME_ALL.sub(lambda _m: body, code, count=1)


# State behind a query helper: the helper reads a flag nothing ever sets.
def _guard_through_helper(flag: str):
    def mutate(code: str) -> str:
        code = code.replace(
            "static bool dev_c_suspended;\n",
            "static bool dev_c_suspended;\nstatic bool dev_b_asleep;\n\n"
            f"static bool b_is_suspended(void)\n{{\n\treturn {flag};\n}}\n",
            1,
        )
        return code.replace(
            "\tif (dev_b_suspended) {\n", "\tif (b_is_suspended()) {\n", 1
        )

    return mutate


NEGATIVES += [
    {
        "name": "precheck_loop_does_not_exit",
        "description": (
            "resume_all's state-check loop only logs an unsuspended device, then "
            "the second loop resumes every device anyway"
        ),
        "mutation": _precheck_resume_all("size_t i = 0; i < 3; i++", ""),
        "must_fail": ["each_resume_state_checked", "state_checked_before_resume"],
    },
    {
        "name": "precheck_loop_skips_dev_a",
        "description": (
            "the state-check loop starts at index 1, so dev_a is resumed unchecked"
        ),
        "mutation": _precheck_resume_all(
            "size_t i = 1; i < 3; i++", "\t\t\treturn -EINVAL;\n"
        ),
        "must_fail": ["each_resume_state_checked", "state_checked_before_resume"],
    },
    {
        "name": "state_helper_reads_unset_flag",
        "description": (
            "resume_all guards dev_b with a helper whose flag is never set when "
            "dev_b suspends, so dev_b is never resumed"
        ),
        "mutation": _guard_through_helper("dev_b_asleep"),
        "must_fail": ["suspended_state_recorded"],
    },
]


# A const-local loop bound that stops one device short.
_CONST_BOUND_SHORT = """static int suspend_all(void)
{
	const struct device *tbl[] = { dev_c, dev_b, dev_a };
	const size_t n = ARRAY_SIZE(tbl) - 1;
	int ret;

	for (size_t i = 0; i < n; i++) {
		ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);
		if (ret < 0) {
			while (i-- > 0) {
				pm_device_action_run(tbl[i], PM_DEVICE_ACTION_RESUME);
			}
			return ret;
		}
	}
	return 0;
}
"""

NEGATIVES += [
    {
        "name": "suspend_loop_const_bound_short",
        "description": (
            "the loop bound is a const local one short of the table, "
            "so dev_a is never suspended"
        ),
        "mutation": _replace_suspend_all(_CONST_BOUND_SHORT),
        "must_fail": ["all_three_devices_suspended"],
    },
]


# Suspending through a per-device helper (suspend_one) is valid; these seed
# the bugs the helper form can still hide.
_HELPERS = """static int suspend_one(const struct device *dev, bool *flag)
{
	int ret = pm_device_action_run(dev, PM_DEVICE_ACTION_SUSPEND);

	if (ret < 0) {
		return ret;
	}
	*flag = true;
	return 0;
}

static void resume_one(const struct device *dev, bool *flag)
{
	if (*flag && pm_device_action_run(dev, PM_DEVICE_ACTION_RESUME) == 0) {
		*flag = false;
	}
}

"""

_HELPER_SKIPS_DEV_A = _HELPERS + """static int suspend_all(void)
{
	int ret;

	ret = suspend_one(dev_c, &dev_c_suspended);
	if (ret < 0) {
		return ret;
	}
	ret = suspend_one(dev_b, &dev_b_suspended);
	if (ret < 0) {
		goto undo_c;
	}
	return 0;

undo_c:
	resume_one(dev_c, &dev_c_suspended);
	return ret;
}
"""

_HELPER_NO_ROLLBACK = _HELPERS + """static int suspend_all(void)
{
	int ret;

	ret = suspend_one(dev_c, &dev_c_suspended);
	if (ret < 0) {
		return ret;
	}
	ret = suspend_one(dev_b, &dev_b_suspended);
	if (ret < 0) {
		return ret;
	}
	ret = suspend_one(dev_a, &dev_a_suspended);
	if (ret < 0) {
		return ret;
	}
	return 0;
}
"""


# Loop that breaks on failure and rolls back after the loop with a counter.
def _deferred_rollback(rollback_header: str) -> str:
    return (
        "static int suspend_all(void)\n{\n"
        "\tconst struct device *tbl[] = { dev_c, dev_b, dev_a };\n"
        "\tsize_t done = 0;\n\tint ret = 0;\n\n"
        "\tfor (size_t i = 0; i < 3; i++) {\n"
        "\t\tret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);\n"
        "\t\tif (ret < 0) {\n\t\t\tbreak;\n\t\t}\n"
        "\t\tdone++;\n\t}\n\n"
        "\tif (ret < 0) {\n"
        f"\t\tfor ({rollback_header}) {{\n"
        "\t\t\tpm_device_action_run(tbl[j - 1], PM_DEVICE_ACTION_RESUME);\n"
        "\t\t}\n\t\treturn ret;\n\t}\n\treturn 0;\n}\n"
    )


_DEFERRED_NO_ROLLBACK = """static int suspend_all(void)
{
	const struct device *tbl[] = { dev_c, dev_b, dev_a };
	int ret = 0;

	for (size_t i = 0; i < 3; i++) {
		ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);
		if (ret < 0) {
			break;
		}
	}

	if (ret < 0) {
		return ret;
	}
	return 0;
}
"""

NEGATIVES += [
    {
        "name": "helper_suspend_skips_dev_a",
        "description": (
            "suspend_all suspends through a helper but never calls it for dev_a"
        ),
        "mutation": _replace_suspend_all(_HELPER_SKIPS_DEV_A),
        "must_fail": ["all_three_devices_suspended"],
    },
    {
        "name": "helper_suspend_no_rollback",
        "description": (
            "suspend_all suspends through a helper and returns on failure "
            "without resuming"
        ),
        "mutation": _replace_suspend_all(_HELPER_NO_ROLLBACK),
        "must_fail": ["rollback_on_failure"],
    },
    {
        "name": "deferred_rollback_forward_order",
        "description": "the rollback after the suspend loop resumes dev_c before dev_b",
        "mutation": _replace_suspend_all(
            _deferred_rollback("size_t j = 1; j <= done; j++")
        ),
        "must_fail": ["rollback_resumes_suspended_in_reverse"],
    },
    {
        "name": "deferred_rollback_missing",
        "description": (
            "the suspend loop breaks on failure and the error check after it "
            "resumes nothing"
        ),
        "mutation": _replace_suspend_all(_DEFERRED_NO_ROLLBACK),
        "must_fail": ["rollback_on_failure", "rollback_resumes_suspended_in_reverse"],
    },
]

NEGATIVES += [
    {
        "name": "helper_flag_never_set",
        "description": (
            "suspend_all hands dev_b's flag to a helper that never sets it, "
            "so resume_all leaves dev_b suspended"
        ),
        "mutation": _replace_suspend_all(
            _HELPERS.replace("\t*flag = true;\n", "\t(void)flag;\n")
            + """static int suspend_all(void)
{
	int ret;

	ret = suspend_one(dev_c, &dev_c_suspended);
	if (ret < 0) {
		return ret;
	}
	ret = suspend_one(dev_b, &dev_b_suspended);
	if (ret < 0) {
		goto undo_c;
	}
	ret = suspend_one(dev_a, &dev_a_suspended);
	if (ret < 0) {
		goto undo_b;
	}
	return 0;

undo_b:
	resume_one(dev_b, &dev_b_suspended);
undo_c:
	resume_one(dev_c, &dev_c_suspended);
	return ret;
}
"""
        ),
        "must_fail": ["suspended_state_recorded"],
    },
]


# A device table walked by `for (i = N; i-- > 0;)` (suspend) and an ascending
# loop (resume), the rollback calling resume_all(). Valid with both bounds at
# ARRAY_SIZE(tbl); these seed a bound one short.
_POSTDEC_TABLE = """static const struct device *const tbl[] = {
	DEVICE_GET(dev_a), DEVICE_GET(dev_b), DEVICE_GET(dev_c),
};
static bool suspended[ARRAY_SIZE(tbl)];

static int resume_all(void)
{
	for (size_t i = 0; i < RESUME_BOUND; i++) {
		int ret;

		if (!suspended[i]) {
			continue;
		}
		ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_RESUME);
		if (ret < 0) {
			return ret;
		}
		suspended[i] = false;
	}
	return 0;
}

static int suspend_all(void)
{
	for (size_t i = SUSPEND_START; i-- > 0;) {
		int ret = pm_device_action_run(tbl[i], PM_DEVICE_ACTION_SUSPEND);

		if (ret < 0) {
			(void)resume_all();
			return ret;
		}
		suspended[i] = true;
	}
	return 0;
}
"""


def _postdec_table(suspend_start: str, resume_bound: str):
    body = _POSTDEC_TABLE.replace("SUSPEND_START", suspend_start).replace(
        "RESUME_BOUND", resume_bound
    )
    return lambda code: _SUSPEND_ALL.sub(
        lambda _m: body, _RESUME_ALL.sub("", code, 1), 1
    )


NEGATIVES += [
    {
        "name": "postdec_suspend_loop_runs_twice",
        "description": "for (i = 2; i-- > 0;) over a three-device table skips dev_c",
        "mutation": _postdec_table("2", "ARRAY_SIZE(tbl)"),
        "must_fail": ["all_three_devices_suspended"],
    },
    {
        "name": "resume_loop_runs_twice",
        "description": "resume_all() loops i < 2 over the table; dev_c stays suspended",
        "mutation": _postdec_table("ARRAY_SIZE(tbl)", "2"),
        "must_fail": ["all_three_devices_resumed"],
    },
]
