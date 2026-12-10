"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_DOWNLOAD = (
    "\tfor (size_t i = 0; i < IMAGE_SIZE; i++) {\n"
    "\t\timage_buf[i] = (uint8_t)(i & 0xFF);\n"
    "\t}\n"
)
_VERIFY_FAIL = (
    "\tif (ret < 0) {\n"
    "\t\tprintk(\"Hash verification failed - not writing to flash\\n\");\n"
    "\t\treturn ret;\n"
    "\t}\n"
)

NEGATIVES = [
    {
        "name": "write_before_hash",
        "description": "image is written to flash before compute_hash()/verify_hash() run",
        "mutation": lambda code: code.replace(
            _DOWNLOAD, _DOWNLOAD + "\tflash_img_init(&ctx);\n\tflash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true);\n"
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
        "name": "upgrade_unchecked",
        "description": "boot_request_upgrade() result ignored; success is reported anyway",
        "mutation": lambda code: code.replace('\tret = boot_request_upgrade(BOOT_UPGRADE_TEST);\n\tif (ret < 0) {\n\t\tprintk("boot_request_upgrade failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '\t(void)boot_request_upgrade(BOOT_UPGRADE_TEST);\n', 1),
        "must_fail": ["flash_results_checked"],
    },
    {
        "name": "init_unchecked",
        "description": "flash_img_init() result ignored",
        "mutation": lambda code: code.replace('\tif (ret < 0) {\n\t\tprintk("flash_img_init failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["flash_results_checked"],
    },
    {
        "name": "write_unchecked",
        "description": "a failed image write still marks the image for a test boot",
        "mutation": lambda code: code.replace('\tif (ret < 0) {\n\t\tprintk("flash_img_buffered_write failed: %d\\n", ret);\n\t\treturn ret;\n\t}\n', '', 1),
        "must_fail": ["flash_results_checked", "upgrade_after_checked_write"],
    },
    {
        "name": "never_flushed",
        "description": "the image is written without flush; the buffered tail never reaches flash",
        "mutation": lambda code: code.replace("flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true);", "flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, false);", 1),
        "must_fail": ["image_flushed"],
    },
    {
        "name": "permanent_upgrade",
        "description": "a permanent swap is requested, so a bad image can never be reverted",
        "mutation": lambda code: code.replace("BOOT_UPGRADE_TEST", "BOOT_UPGRADE_PERMANENT"),
        "must_fail": ["upgrade_requested_as_test"],
    },
    {
        "name": "upgrade_before_write",
        "description": "the image is marked for boot before it is written",
        "mutation": lambda code: code.replace(
            "\tret = flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true);",
            "\t(void)boot_request_upgrade(BOOT_UPGRADE_TEST);\n\tret = flash_img_buffered_write(&ctx, image_buf, IMAGE_SIZE, true);",
            1,
        ),
        "must_fail": ["upgrade_after_checked_write"],
    },
]
