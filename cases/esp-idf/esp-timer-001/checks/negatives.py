"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py).

* delete_only_on_start_failure : the normal-path esp_timer_delete() after
  the iterations is removed; the only delete left is in the
  esp_timer_start_periodic() failure branch, so the timer leaks.
"""

_NORMAL_DELETE = (
    "    ret = esp_timer_delete(s_timer);\n"
    "    if (ret != ESP_OK) {\n"
    "        ESP_LOGE(TAG, \"esp_timer_delete failed: %s\", esp_err_to_name(ret));\n"
    "    } else {\n"
    "        ESP_LOGI(TAG, \"Timer deleted successfully\");\n"
    "    }\n"
)

NEGATIVES = [
    {
        "name": "delete_only_on_start_failure",
        "description": "esp_timer_delete() only in the start-failure path; never deleted after running",
        "mutation": lambda code: code.replace(_NORMAL_DELETE, ""),
        "must_fail": ["esp_timer_delete_called"],
    },
    {
        "name": "create_unchecked",
        "description": "esp_timer_create's result is stored but never tested",
        "mutation": lambda code: code.replace(
            '    if (ret != ESP_OK) {\n        ESP_LOGE(TAG, "esp_timer_create failed: %s", esp_err_to_name(ret));\n        return;\n    }\n',
            "",
            1,
        ),
        "must_fail": ["esp_timer_create_error_checked"],
    },
    {
        "name": "start_unchecked",
        "description": "esp_timer_start_periodic's result is stored but never tested",
        "mutation": lambda code: code.replace(
            '    if (ret != ESP_OK) {\n        ESP_LOGE(TAG, "esp_timer_start_periodic failed: %s", esp_err_to_name(ret));\n        esp_timer_delete(s_timer);\n        return;\n    }\n',
            "",
            1,
        ),
        "must_fail": ["esp_timer_start_error_checked"],
    },
    {
        "name": "delete_unchecked",
        "description": "the final esp_timer_delete is a bare statement",
        "mutation": lambda code: code.replace(
            _NORMAL_DELETE, "    esp_timer_delete(s_timer);\n"
        ),
        "must_fail": ["esp_timer_delete_error_checked"],
    },
]
