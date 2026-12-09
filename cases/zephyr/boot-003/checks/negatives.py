"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

NEGATIVES = [
    {
        "name": "default_key_file",
        "description": "uses MCUboot's public default dev key",
        "mutation": lambda code: code.replace("\"my_key.pem\"", "\"root-rsa-2048.pem\"", 1),
        "must_fail": ["key_file_not_mcuboot_sample_key"],
    },
]
