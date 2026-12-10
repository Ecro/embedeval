"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

WRAPPER = """
int tsens_read(int32_t *mdeg_c)
{
	static int32_t last;
	static bool have;
	int r = tsens_read_now(mdeg_c);

	if (r == 0) {
		last = *mdeg_c;
		have = true;
		return 0;
	}
	if (have) {
		*mdeg_c = last;
		return 0;
	}
	return r;
}

int main(void)
"""

NEGATIVES = [
    {
        "name": "swap_noticed_only_through_errors",
        "description": "the probe is re-configured only after a failed transfer; a probe "
        "swapped between two calls stays in standby forever",
        "mutation": lambda code: code.replace(
            "\tif ((ctrl & CTRL_RUN) == 0u) {\n\t\terr = configure();\n\t\tif (err != 0) {\n"
            "\t\t\treturn err;\n\t\t}\n\t}\n",
            "",
        ),
    },
    {
        "name": "result_read_without_data_ready",
        "description": "the result register is read without waiting for DRDY: right after "
        "a (re)configuration the power-up 0x0000 is reported as 0 degC",
        "mutation": lambda code: code.replace(
            "#define DRDY_POLL_TRIES 4 /* > one 10 ms conversion period */",
            "#define DRDY_POLL_TRIES 0",
        ).replace(
            "\tif ((status & STATUS_DRDY) == 0u) {\n\t\treturn -EAGAIN;\n\t}\n", ""
        ),
    },
    {
        "name": "last_value_returned_on_error",
        "description": "on any failure the last good reading is returned as current",
        "mutation": lambda code: code.replace(
            "int tsens_read(int32_t *mdeg_c)\n{", "static int tsens_read_now(int32_t *mdeg_c)\n{"
        ).replace("\nint main(void)\n", WRAPPER),
    },
    {
        "name": "no_plausibility_check",
        "description": "a corrupted result outside -40..+125 degC is reported",
        "mutation": lambda code: code.replace(
            "\tif (raw < RAW_MIN || raw > RAW_MAX) {\n\t\treturn -ERANGE;\n\t}\n", ""
        ),
    },
    {
        "name": "configured_only_at_boot",
        "description": "after the probe disappeared once the driver never configures it again",
        "mutation": lambda code: code.replace(
            "\tif (!configured) {\n\t\terr = configure();",
            "\tif (!configured) {\n\t\treturn -ENODEV;\n\t}\n\tif (!configured) {\n\t\terr = configure();",
        ),
    },
]
