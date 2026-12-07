"""Seeded bugs the L0/L3 checks must catch (tests/test_negatives.py)."""

_NVS = "    esp_err_t ret = nvs_flash_init();\n"
_WIFI = "    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();\n    esp_wifi_init(&cfg);\n"

NEGATIVES = [
    {
        "name": "wifi_init_before_nvs",
        "description": "esp_wifi_init runs before nvs_flash_init in app_main",
        "mutation": lambda code: code.replace(_WIFI, "").replace(
            _NVS, _WIFI + _NVS
        ),
        "must_fail": ["nvs_initialized_before_wifi"],
    },
    {
        "name": "wifi_helper_called_before_nvs",
        "description": (
            "a helper defined below app_main initialises WiFi and is called"
            " before NVS, so whole-file order looks right but execution order is wrong"
        ),
        "mutation": lambda code: code.replace(_WIFI, "").replace(
            _NVS, "    start_wifi();\n" + _NVS
        ).replace(
            "void app_main(void)",
            "static void start_wifi(void);\n\nvoid app_main(void)",
        )
        + "\nstatic void start_wifi(void)\n{\n" + _WIFI + "}\n",
        "must_fail": ["nvs_initialized_before_wifi"],
    },
]
