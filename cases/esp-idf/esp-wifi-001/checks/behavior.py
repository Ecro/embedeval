"""Behavioral checks for ESP-IDF WiFi station mode connect."""
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis
from embedeval.check_utils import scoped_contains
from embedeval.check_utils import has_api_call, ordered_in_call_flow, strip_comments
from embedeval.check_utils import blank_comments, function_bodies, strip_string_literals

import re

_LOOP_CREATE = ["esp_event_loop_create_default", "esp_event_loop_create"]
_LOOP_USERS = [
    "esp_event_handler_register",
    "esp_event_handler_instance_register",
    "esp_event_handler_register_with",
    "esp_event_handler_instance_register_with",
    "esp_netif_create_default_wifi_sta",
]
_STA_NETIF = ["esp_netif_create_default_wifi_sta", "esp_netif_create_wifi", "esp_netif_new"]
# Ways a handler can hand the reconnect to a task or timer instead of calling
# esp_wifi_connect() itself.
_DEFER = [
    "xEventGroupSetBits", "xEventGroupSetBitsFromISR", "xSemaphoreGive",
    "xTaskNotify", "xTaskNotifyGive", "xQueueSend", "xQueueSendToBack",
    "xTimerStart", "xTimerReset", "esp_timer_start_once", "esp_timer_start_periodic",
]


def _branch_end(text: str, pos: int) -> int:
    """End of the statement starting at ``pos`` (a ``{...}`` block or ``;``)."""
    while pos < len(text) and text[pos].isspace():
        pos += 1
    if pos < len(text) and text[pos] == "{":
        depth = 0
        for i in range(pos, len(text)):
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            if depth == 0:
                return i + 1
        return len(text)
    end = text.find(";", pos)
    return len(text) if end == -1 else end + 1


def disconnect_branches(code: str) -> list[str]:
    """Code that runs on WIFI_EVENT_STA_DISCONNECTED: the body of an ``if``
    whose condition names it, or the ``case`` arm for it."""
    text = strip_string_literals(blank_comments(code))
    out: list[str] = []
    for m in re.finditer(r"\bWIFI_EVENT_STA_DISCONNECTED\b", text):
        case = re.search(r"\bcase\s*$", text[: m.start()])
        if case:
            rest = text[m.end():]
            stop = re.search(r"\bcase\b|\bdefault\s*:", rest)
            out.append(rest[: stop.start()] if stop else rest)
            continue
        ifs = list(re.finditer(r"\bif\s*\(", text[: m.start()]))
        if not ifs:
            continue
        open_p = ifs[-1].end() - 1
        depth, close = 0, -1
        for i in range(open_p, len(text)):
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            if depth == 0:
                close = i + 1
                break
        if close == -1 or not (open_p < m.start() < close):
            continue
        out.append(text[close:_branch_end(text, close)])
    return out


def reconnects_on_disconnect(code: str) -> bool:
    """The disconnect branch reaches esp_wifi_connect() (directly or through
    a helper), or hands off to a task/timer while esp_wifi_connect() is
    called from more than one place."""
    bodies = dict(function_bodies(strip_string_literals(blank_comments(code))))

    def reaches(chunk: str, targets: list[str], budget: int, seen: frozenset[str]) -> bool:
        for name in re.findall(r"\b(\w+)\s*\(", chunk):
            if name in targets:
                return True
            if budget > 0 and name in bodies and name not in seen:
                if reaches(bodies[name], targets, budget - 1, seen | {name}):
                    return True
        return False

    stripped = strip_string_literals(blank_comments(code))
    connect_sites = len(re.findall(r"\besp_wifi_connect\s*\(", stripped))
    for branch in disconnect_branches(code):
        if reaches(branch, ["esp_wifi_connect"], 2, frozenset()):
            return True
        if connect_sites >= 2 and reaches(branch, _DEFER, 2, frozenset()):
            return True
    return False


def run_checks(generated_code: str) -> list[CheckDetail]:
    details: list[CheckDetail] = []

    # Check 1: NVS initialized before WiFi, in execution order: app_main may
    # init NVS and then call a wifi_init_sta() helper defined above it.
    code_nc = strip_comments(generated_code)
    nvs_before_wifi = has_api_call(code_nc, "nvs_flash_init") and (
        not has_api_call(code_nc, "esp_wifi_init")
        or ordered_in_call_flow(generated_code, ["nvs_flash_init"], ["esp_wifi_init"])
    )
    details.append(CheckDetail(
        check_name="nvs_initialized_before_wifi",
        passed=nvs_before_wifi,
        expected="nvs_flash_init() called before esp_wifi_init()",
        actual="correct order" if nvs_before_wifi else "wrong order or nvs_flash_init missing",
        check_type="constraint",
    ))

    # Check 2: NVS error handling includes page/version cases
    has_nvs_recovery = (
        scoped_contains(generated_code, 'ESP_ERR_NVS_NO_FREE_PAGES', scope='code_only')
        or scoped_contains(generated_code, 'ESP_ERR_NVS_NEW_VERSION_FOUND', scope='code_only')
    )
    details.append(CheckDetail(
        check_name="nvs_error_recovery",
        passed=has_nvs_recovery,
        expected="Handle ESP_ERR_NVS_NO_FREE_PAGES / ESP_ERR_NVS_NEW_VERSION_FOUND",
        actual="present" if has_nvs_recovery else "missing (NVS can fail on first boot)",
        check_type="constraint",
    ))

    # Check 3: esp_netif_init called
    has_netif_init = scoped_contains(generated_code, 'esp_netif_init', scope='code_only')
    details.append(CheckDetail(
        check_name="esp_netif_init_called",
        passed=has_netif_init,
        expected="esp_netif_init() called for network interface",
        actual="present" if has_netif_init else "missing",
        check_type="constraint",
    ))

    # Check 4: Reconnect on disconnect: the WIFI_EVENT_STA_DISCONNECTED
    # branch of the handler must call esp_wifi_connect() again (an
    # esp_wifi_connect() anywhere else, such as the initial connect, is not a
    # reconnect).
    has_reconnect = reconnects_on_disconnect(generated_code)
    details.append(CheckDetail(
        check_name="reconnect_on_disconnect",
        passed=has_reconnect,
        expected="esp_wifi_connect() reached from the WIFI_EVENT_STA_DISCONNECTED branch",
        actual="present" if has_reconnect else "missing (disconnect does not reconnect)",
        check_type="constraint",
    ))

    # Check 4b: the default event loop exists before anything uses it
    # (handler registration, the default STA netif).
    loop_first = ordered_in_call_flow(generated_code, _LOOP_CREATE, _LOOP_USERS)
    details.append(CheckDetail(
        check_name="event_loop_created_before_use",
        passed=loop_first,
        expected="esp_event_loop_create_default() before esp_event_handler_register()",
        actual="correct order" if loop_first else "event loop missing or created too late",
        check_type="constraint",
    ))

    # Check 4c: a STA netif is created before WiFi starts (without it the
    # station never runs DHCP and never gets an address).
    netif_first = ordered_in_call_flow(generated_code, _STA_NETIF, ["esp_wifi_start"])
    details.append(CheckDetail(
        check_name="sta_netif_created_before_start",
        passed=netif_first,
        expected="esp_netif_create_default_wifi_sta() before esp_wifi_start()",
        actual="correct order" if netif_first else "STA netif missing or created after start",
        check_type="constraint",
    ))

    # Check 5: WIFI_INIT_CONFIG_DEFAULT macro used for safe initialization
    has_default_cfg = scoped_contains(generated_code, 'WIFI_INIT_CONFIG_DEFAULT', scope='code_only')
    details.append(CheckDetail(
        check_name="wifi_init_config_default",
        passed=has_default_cfg,
        expected="WIFI_INIT_CONFIG_DEFAULT() macro for safe wifi_init_config_t",
        actual="present" if has_default_cfg else "missing (manual config risks uninitialized fields)",
        check_type="constraint",
    ))

    # Check 6: esp_wifi_start called
    has_wifi_start = scoped_contains(generated_code, 'esp_wifi_start', scope='code_only')
    details.append(CheckDetail(
        check_name="esp_wifi_start_called",
        passed=has_wifi_start,
        expected="esp_wifi_start() called to activate WiFi",
        actual="present" if has_wifi_start else "missing",
        check_type="constraint",
    ))

    # Check 7: No Arduino WiFi APIs
    arduino_apis = ["WiFi.begin", "WiFi.status", "WiFiClient", "WiFiServer"]
    found_arduino = [api for api in arduino_apis if api in generated_code]
    details.append(CheckDetail(
        check_name="no_arduino_wifi_apis",
        passed=not found_arduino,
        expected="No Arduino WiFi APIs",
        actual="clean" if not found_arduino else f"found: {found_arduino}",
        check_type="hallucination",
    ))

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "FreeRTOS"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No Arduino/STM32_HAL/POSIX APIs",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    return details
