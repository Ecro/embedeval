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
