"""Seeded bugs the hidden Ztest suite (checks/ztest/) must catch at L2.

Each mutation of reference/main.c must make the hidden tests fail; checked by
scripts/verify_hidden_tests.py (needs Docker).
"""

NEGATIVES = [
    {
        "name": "zero_init",
        "description": "starts from 0x0000 (XMODEM) instead of 0xFFFF",
        "mutation": lambda code: code.replace(
            "#define CRC16_CCITT_INIT  0xFFFFU", "#define CRC16_CCITT_INIT  0x0000U"
        ),
    },
    {
        "name": "wrong_polynomial",
        "description": "uses 0x8005 (CRC-16/IBM) instead of 0x1021",
        "mutation": lambda code: code.replace(
            "#define CRC16_CCITT_POLY  0x1021U", "#define CRC16_CCITT_POLY  0x8005U"
        ),
    },
    {
        "name": "byte_counter_overflow",
        "description": "8-bit loop counter: buffers past 255 bytes never finish correctly",
        "mutation": lambda code: code.replace(
            "    for (size_t i = 0; i < len; i++) {",
            "    for (uint8_t i = 0; i < (uint8_t)len; i++) {",
        ),
    },
    {
        "name": "low_byte_xor",
        "description": "xors the data into the low byte (reflected-style mix-up)",
        "mutation": lambda code: code.replace(
            "crc ^= (uint16_t)((uint16_t)data[i] << 8);", "crc ^= (uint16_t)data[i];"
        ),
    },
]
