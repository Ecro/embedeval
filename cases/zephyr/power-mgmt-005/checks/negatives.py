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
