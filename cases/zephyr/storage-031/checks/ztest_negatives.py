"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "single_copy_rewritten_in_place",
        "description": "one copy, erased and rewritten on every save: a cut after the "
        "erase loses the settings",
        "mutation": lambda code: code.replace(
            "int target = (cur_slot == 0) ? 1 : 0;", "int target = 0;"
        ),
    },
    {
        "name": "magic_only_validation",
        "description": "a copy is trusted on its magic alone: a torn write whose header "
        "landed is loaded as garbage",
        "mutation": lambda code: code.replace(
            "return r->magic == REC_MAGIC && r->crc == record_crc(r);",
            "return r->magic == REC_MAGIC;",
        ),
    },
    {
        "name": "first_valid_copy_wins",
        "description": "boot takes the first valid copy, not the newest",
        "mutation": lambda code: code.replace(
            "if (cur_slot < 0 || (int32_t)(r.seq - cur_seq) > 0) {",
            "if (cur_slot < 0) {",
        ),
    },
    {
        "name": "target_toggled_in_ram",
        "description": "the copy to overwrite alternates by a RAM toggle that a reboot "
        "does not re-derive from flash: a save can erase the only valid copy",
        "mutation": lambda code: code.replace(
            "int target = (cur_slot == 0) ? 1 : 0;",
            "static int next_target;\n\tint target = next_target;",
        ).replace(
            "\tcur_slot = target;\n\tcur_seq = r.seq;",
            "\tnext_target ^= 1;\n\tcur_slot = target;\n\tcur_seq = r.seq;",
        ),
    },
    {
        "name": "mount_keeps_stale_ram_state",
        "description": "cfg_mount() does not reset what it remembered before the reset",
        "mutation": lambda code: code.replace(
            "\tcur_slot = -1;\n\tcur_seq = 0;\n\tfor (int s = 0;", "\tfor (int s = 0;"
        ),
    },
]
