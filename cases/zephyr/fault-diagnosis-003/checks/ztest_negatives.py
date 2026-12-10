"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "load_does_not_reseal",
        "description": "load() sets 'reported' without recomputing the checksum, so the record turns invalid and the next crash counts from 1",
        "mutation": lambda code: code.replace(
            "\tcrash_rec.reported = 1;\n\tcrash_record_seal();\n",
            "\tcrash_rec.reported = 1;\n",
        ),
    },
    {
        "name": "reported_every_boot",
        "description": "load() never marks the crash reported, so every boot reports it again",
        "mutation": lambda code: code.replace(
            "\tcrash_rec.reported = 1;\n\tcrash_record_seal();\n", ""
        ),
    },
    {
        "name": "load_clears_record",
        "description": "load() invalidates the record after reporting it, losing the consecutive-crash count",
        "mutation": lambda code: code.replace(
            "\tcrash_rec.reported = 1;\n\tcrash_record_seal();\n\treturn 1;",
            "\tcrash_rec.magic = 0;\n\treturn 1;",
        ),
    },
    {
        "name": "checksum_skips_pc_and_count",
        "description": "checksum covers only magic and reason",
        "mutation": lambda code: code.replace(
            "offsetof(struct crash_record, checksum));",
            "offsetof(struct crash_record, pc));",
        ),
    },
    {
        "name": "magic_only_validation",
        "description": "a record is trusted when the magic matches; the checksum is never verified",
        "mutation": lambda code: code.replace(
            "\treturn crash_rec.magic == CRASH_RECORD_MAGIC &&\n"
            "\t       crash_rec.checksum == crash_record_crc(&crash_rec);",
            "\treturn crash_rec.magic == CRASH_RECORD_MAGIC;",
        ),
    },
    {
        "name": "count_not_consecutive",
        "description": "save() always stores crash_count 1",
        "mutation": lambda code: code.replace(
            "\t\tcount = crash_rec.crash_count + 1u;", "\t\tcount = 1u;"
        ),
    },
    {
        "name": "clear_keeps_count",
        "description": "clear() only marks the crash reported, so counting continues after the system was declared healthy",
        "mutation": lambda code: code.replace(
            "\tcrash_rec.magic = 0;\n\tcrash_rec.crash_count = 0;\n\tcrash_rec.reported = 0;",
            "\tcrash_rec.reported = 1;",
        ),
    },
]
