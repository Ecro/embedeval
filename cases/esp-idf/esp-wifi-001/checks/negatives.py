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
    {
        "name": "no_event_loop",
        "description": "the default event loop is never created, so registration fails",
        "mutation": lambda code: code.replace("    esp_event_loop_create_default();\n", ""),
        "must_fail": ["event_loop_created_before_use"],
    },
    {
        "name": "event_loop_after_register",
        "description": "the default event loop is created after the handlers are registered",
        "mutation": lambda code: code.replace("    esp_event_loop_create_default();\n", "").replace(
            "    wifi_config_t wifi_config = {",
            "    esp_event_loop_create_default();\n\n    wifi_config_t wifi_config = {",
        ),
        "must_fail": ["event_loop_created_before_use"],
    },
    {
        "name": "no_default_sta_netif",
        "description": "no STA netif is created",
        "mutation": lambda code: code.replace("    esp_netif_create_default_wifi_sta();\n", ""),
        "must_fail": ["sta_netif_created_before_start"],
    },
    {
        "name": "no_reconnect",
        "description": "the disconnect branch only logs; the initial connect still exists",
        "mutation": lambda code: code.replace(
            '        ESP_LOGI(TAG, "Disconnected, reconnecting...");\n        esp_wifi_connect();\n',
            '        ESP_LOGI(TAG, "Disconnected");\n',
        ),
        "must_fail": ["reconnect_on_disconnect"],
    },
]
