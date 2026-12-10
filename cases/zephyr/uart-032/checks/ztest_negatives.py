"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "discard_whole_candidate_on_crc_error",
        "description": "a frame that fails its CRC is skipped as a whole, so the start of "
        "the next frame inside its claimed length is never seen",
        "mutation": lambda code: code.replace(
            "\t\t} else {\n\t\t\tdrop_front(1);\n\t\t}",
            "\t\t} else {\n\t\t\tdrop_front(total);\n\t\t}",
        ),
    },
    {
        "name": "length_not_limited",
        "description": "LEN above 64 accepted (buffer sized for 255): a hostile frame with "
        "a correct CRC is delivered",
        "mutation": lambda code: code.replace(
            "#define BUF_SIZE          (HDR_LEN + PROTO_MAX_PAYLOAD + CRC_LEN)",
            "#define BUF_SIZE          (HDR_LEN + 255u + CRC_LEN)",
        ).replace("if (len > PROTO_MAX_PAYLOAD) {", "if (len > 255u) {"),
    },
    {
        "name": "crc_not_enforced",
        "description": "frames are delivered once complete whatever their CRC",
        "mutation": lambda code: code.replace(
            "if (want == got) {", "if (want == got || fill >= total) {"
        ),
    },
    {
        "name": "partial_frame_dropped_between_calls",
        "description": "the parser restarts at every proto_rx() call, losing frames split "
        "across chunks",
        "mutation": lambda code: code.replace(
            "void proto_rx(const uint8_t *data, size_t len)\n{\n",
            "void proto_rx(const uint8_t *data, size_t len)\n{\n\tfill = 0;\n",
        ),
    },
]
