"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_DOWNLOAD = (
    "\tfor (size_t i = 0; i < IMAGE_SIZE; i++) {\n"
    "\t\timage_buf[i] = (uint8_t)(i & 0xFF);\n"
    "\t}\n"
)
_VERIFY_FAIL = (
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"Hash verification failed — not writing to flash\\n\");\n"
    "\t\treturn ret;\n"
    "\t}\n"
)

NEGATIVES = [
    {
        "name": "write_before_hash",
        "description": "image is written to flash before compute_hash()/verify_hash() run",
        "mutation": lambda code: code.replace(
            _DOWNLOAD, _DOWNLOAD + "\tdfu_target_write(image_buf, IMAGE_SIZE);\n"
        ),
        "must_fail": ["hash_before_flash_write", "hash_comparison_before_write"],
    },
    {
        "name": "verify_result_ignored",
        "description": "verify_hash() result is ignored and the image is written anyway",
        "mutation": lambda code: code.replace(_VERIFY_FAIL, ""),
        "should_fail": ["abort_on_hash_mismatch"],
        "bug_description": "abort_on_hash_mismatch matches the word 'mismatch' anywhere, so it cannot see this",
    },
    {
        "name": "placeholder_expected_hash",
        "description": (
            "expected_hash holds a placeholder instead of the SHA-256 the prompt "
            "gives, so verification always fails and the image is never written"
        ),
        "mutation": lambda code: code.replace("0xc8, 0xf5, 0xd0, 0x34", "0xde, 0xad, 0xbe, 0xef"),
        "must_fail": ["expected_hash_matches_image"],
    },
]
