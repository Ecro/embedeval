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
        "must_fail": ["hash_verify_gates_flash_write"],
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
    # 2026-12 safety-rule hardening: one seeded violation per closed hole.
    {
        "name": "compare_16_bytes",
        "description": 'memcmp only 16 bytes',
        "mutation": lambda code: code.replace('memcmp(computed, expected, 32)', 'memcmp(computed, expected, 16)', 1),
        "must_fail": ["hash_compare_full_digest"],
    },
    {
        "name": "inverted_compare",
        "description": '== 0 treated as mismatch',
        "mutation": lambda code: code.replace('if (memcmp(computed, expected, 32) != 0) {', 'if (memcmp(computed, expected, 32) == 0) {', 1),
        "must_fail": ["hash_compare_polarity"],
    },
    {
        "name": "hash_status_ignored",
        "description": 'compute_hash returns 0 even on PSA failure',
        "mutation": lambda code: code.replace('\t\tprintk("psa_hash_compute failed: %d\\n", (int)status);\n\t\treturn -EIO;', '\t\tprintk("psa_hash_compute failed: %d\\n", (int)status);', 1),
        "must_fail": ["psa_hash_failure_propagated"],
    },
    {
        "name": "hash_partial_image",
        "description": 'hashes only first 1024 bytes',
        "mutation": lambda code: code.replace('ret = compute_hash(image_buf, IMAGE_SIZE, computed_hash);', 'ret = compute_hash(image_buf, 1024, computed_hash);', 1),
        "must_fail": ["hash_covers_whole_image"],
    },
    {
        "name": "done_unchecked",
        "description": 'dfu_target_done result ignored',
        "mutation": lambda code: code.replace('\tret = dfu_target_done(true);\n\tif (ret < 0) {\n\t\tprintk("dfu_target_done failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '\t(void)dfu_target_done(true);\n', 1),
        "must_fail": ["dfu_results_checked"],
    },
    {
        "name": "init_unchecked",
        "description": 'dfu_target_init result ignored',
        "mutation": lambda code: code.replace('\tif (ret < 0) {\n\t\tprintk("dfu_target_init failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["dfu_results_checked"],
    },
]
