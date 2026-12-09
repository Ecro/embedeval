"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "same_version_accepted",
        "description": "equal versions are treated as newer",
        "mutation": lambda code: code.replace(
            "return 0; /* same version is not newer */", "return 1; /* same version is not newer */", 1
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
    {
        "name": "minor_before_major",
        "description": "minor compared before major (2.0.0 vs running 1.5.0 rejected)",
        "mutation": lambda code: code.replace(
            "\tif (candidate->major != running->major) {\n\t\treturn candidate->major > running->major ? 1 : 0;\n\t}\n"
            "\tif (candidate->minor != running->minor) {\n\t\treturn candidate->minor > running->minor ? 1 : 0;\n\t}",
            "\tif (candidate->minor != running->minor) {\n\t\treturn candidate->minor > running->minor ? 1 : 0;\n\t}\n"
            "\tif (candidate->major != running->major) {\n\t\treturn candidate->major > running->major ? 1 : 0;\n\t}",
            1,
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
    {
        "name": "major_only_inequality",
        "description": "any differing major accepted (downgrade from 3.x accepted)",
        "mutation": lambda code: code.replace(
            "return candidate->major > running->major ? 1 : 0;", "return 1;", 1
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
    {
        "name": "revision_ignored",
        "description": "revision not compared",
        "mutation": lambda code: code.replace(
            "\tif (candidate->revision != running->revision) {\n"
            "\t\treturn candidate->revision > running->revision ? 1 : 0;\n\t}\n",
            "",
            1,
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
    {
        "name": "always_accept",
        "description": "comparison result ignored: always updates",
        "mutation": lambda code: code.replace(
            "if (version_newer(&offered, running)) {", "if (version_newer(&offered, running) || 1) {", 1
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
    {
        "name": "rejected_continues",
        "description": "reject path prints the rejection, then proceeds with the update",
        "mutation": lambda code: code.replace(
            '\t\tprintk("Update rejected: offered version not newer\\n");\n\t\treturn 0;',
            '\t\tprintk("Update rejected: offered version not newer\\n");\n\t\tprintk("Proceeding with OTA\\n");',
            1,
        ),
        "must_fail": ["version_gate_strictly_newer"],
    },
]
