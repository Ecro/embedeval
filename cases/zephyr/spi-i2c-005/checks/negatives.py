"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "total_count_not_printed",
        "description": "the scan ends without printing how many devices were found",
        "mutation": lambda code: code.replace(
            '\tprintk("Scan complete: %d device(s) found\\n", found);\n', ""
        ),
        "must_fail": ["found_count_reported"],
    },
    {
        "name": "completion_printed_without_count",
        "description": "a completion line is printed, but without the device count",
        "mutation": lambda code: code.replace(
            '\tprintk("Scan complete: %d device(s) found\\n", found);\n',
            '\tprintk("Scan complete\\n");\n',
        ),
        "must_fail": ["found_count_reported"],
    },
    {
        "name": "scan_stops_on_first_nack",
        "description": "the scan breaks out of the loop at the first address that does not ACK",
        "mutation": lambda code: code.replace(
            "\t\t\tfound++;\n\t\t}\n",
            "\t\t\tfound++;\n\t\t} else {\n\t\t\tbreak;\n\t\t}\n",
        ),
        "must_fail": ["scan_continues_after_nack"],
    },
]
