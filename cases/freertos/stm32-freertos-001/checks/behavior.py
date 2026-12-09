"""Behavioral checks for STM32 FreeRTOS producer-consumer application."""

import re

from embedeval.check_utils import eval_int_expr
from embedeval.models import CheckDetail
from embedeval.check_utils import check_no_cross_platform_apis, resolve_define
from embedeval.check_utils import blank_comments
from embedeval.check_utils import find_in_code


# --- task stack floor (hardening round 2, 2026-12-09) ---------------------
# "Use appropriate stack sizes for each task": no task may get less than
# FreeRTOS's configMINIMAL_STACK_SIZE (128 words in the STM32Cube ports),
# the floor the kernel itself uses for the idle task; on a Cortex-M4F the
# FPU exception frame alone is ~50 words. Native xTaskCreate(Static) and
# CMSIS-RTOS v1 osThreadDef count words; CMSIS-RTOS v2 .stack_size counts
# bytes. Values that cannot be resolved are not judged.
_MIN_STACK_WORDS = 128


def _stack_int(code: str, expr: str) -> int | None:
    defs = {
        m.group(1): m.group(2).strip()
        for m in re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)[ \t]+([^\n]+)", code, re.MULTILINE)
    }
    defs.pop("configMINIMAL_STACK_SIZE", None)
    for _ in range(6):
        new = re.sub(r"\b[A-Za-z_]\w*\b", lambda m: f"({defs[m.group(0)]})" if m.group(0) in defs else m.group(0), expr)
        if new == expr:
            break
        expr = new
    expr = re.sub(r"\bconfigMINIMAL_STACK_SIZE\b", str(_MIN_STACK_WORDS), expr)
    expr = re.sub(r"\bsizeof\s*\(\s*(?:StackType_t|uint32_t|int32_t|portSTACK_TYPE|int|unsigned(?:\s+int)?)\s*\)", "4", expr)
    expr = re.sub(r"\(\s*(?:u?int(?:16|32)_t|uint16_t|size_t|unsigned(?:\s+int)?|int|configSTACK_DEPTH_TYPE)\s*\)", "", expr)
    expr = re.sub(r"\b(0[xX][0-9a-fA-F]+|\d+)[uUlL]*\b", lambda m: str(int(m.group(1), 0)), expr)
    if not re.fullmatch(r"[\d\s+\-*/()]+", expr):
        return None
    try:
        return eval_int_expr(expr)
    except Exception:
        return None


def _args_at(b: str, open_paren: int) -> list[str]:
    depth, args, cur = 0, [], ""
    for ch in b[open_paren:]:
        if ch == "(":
            depth += 1
            if depth == 1:
                continue
        elif ch == ")":
            depth -= 1
            if depth == 0:
                args.append(cur.strip())
                break
        if ch == "," and depth == 1:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return args


def undersized_task_stacks(code: str) -> list[str]:
    """Task stacks below configMINIMAL_STACK_SIZE (words)."""
    b = re.sub(r'"(?:[^"\\\n]|\\.)*"', '""', blank_comments(code))
    bad = []
    for m in re.finditer(r"\b(xTaskCreate(?:Static)?|osThreadDef)\s*\(", b):
        args = _args_at(b, m.end() - 1)
        idx = 4 if m.group(1) == "osThreadDef" else 2
        if len(args) <= idx:
            continue
        words = _stack_int(b, args[idx])
        if words is not None and words < _MIN_STACK_WORDS:
            bad.append(f"{args[idx]} = {words} words")
    for m in re.finditer(r"\.\s*stack_size\s*=\s*([^,;}\n]+)", b):
        size = _stack_int(b, m.group(1))
        if size is not None and size < _MIN_STACK_WORDS * 4:
            bad.append(f"stack_size {m.group(1).strip()} = {size} bytes")
    return bad
# --------------------------------------------------------------------------


def run_checks(generated_code: str) -> list[CheckDetail]:
    """Validate STM32 FreeRTOS producer-consumer behavioral properties."""
    details: list[CheckDetail] = []

    # Check 1: Producer sends to queue (xQueueSend or osMessageQueuePut)
    has_send = any(
        p in generated_code
        for p in ["xQueueSend", "xQueueSendToBack", "osMessageQueuePut"]
    )
    details.append(
        CheckDetail(
            check_name="producer_sends_to_queue",
            passed=has_send,
            expected="xQueueSend or osMessageQueuePut used in producer",
            actual="present" if has_send else "missing",
            check_type="exact_match",
        )
    )

    # Check 2: Consumer receives from queue (xQueueReceive or osMessageQueueGet)
    has_receive = any(
        p in generated_code
        for p in ["xQueueReceive", "osMessageQueueGet"]
    )
    details.append(
        CheckDetail(
            check_name="consumer_receives_from_queue",
            passed=has_receive,
            expected="xQueueReceive or osMessageQueueGet used in consumer",
            actual="present" if has_receive else "missing",
            check_type="exact_match",
        )
    )

    # Check 3: Producer has delay (not tight loop)
    has_delay = any(
        p in generated_code
        for p in ["vTaskDelay", "osDelay", "pdMS_TO_TICKS"]
    )
    details.append(
        CheckDetail(
            check_name="producer_has_delay",
            passed=has_delay,
            expected="Producer uses vTaskDelay or osDelay (not tight loop)",
            actual="present" if has_delay else "missing — busy loop",
            check_type="constraint",
        )
    )

    # Check 4: Consumer uses blocking receive (portMAX_DELAY or osWaitForever)
    has_blocking = any(
        p in generated_code
        for p in ["portMAX_DELAY", "osWaitForever"]
    )
    details.append(
        CheckDetail(
            check_name="consumer_blocking_receive",
            passed=has_blocking,
            expected="Consumer uses portMAX_DELAY or osWaitForever on receive",
            actual="present" if has_blocking else "missing or non-blocking",
            check_type="constraint",
        )
    )

    # Check 5: Different priorities for producer and consumer
    # Native API: xTaskCreate(..., priority, ...) — accept both digits and macros
    priority_matches = re.findall(
        r"xTaskCreate\s*\([^,]+,\s*[^,]+,\s*[^,]+,\s*[^,]+,\s*(\w+)",
        generated_code,
    )
    if len(priority_matches) < 2:
        # CMSIS-RTOS: osThreadAttr_t or osThreadNew with priority
        priority_matches = re.findall(
            r"osPriority\w+\s*(\d+)|\.priority\s*=\s*(\w+)",
            generated_code,
        )
        priority_matches = [m[0] or m[1] for m in priority_matches]
    # Resolve macros to numeric values for comparison
    resolved = []
    for p in priority_matches:
        if p.isdigit():
            resolved.append(int(p))
        else:
            val = resolve_define(generated_code, p)
            resolved.append(val if val is not None else p)
    different_prio = len(resolved) >= 2 and len(set(resolved)) >= 2
    details.append(
        CheckDetail(
            check_name="different_task_priorities",
            passed=different_prio,
            expected="Producer and consumer have different task priorities",
            actual=f"priorities found: {priority_matches}",
            check_type="constraint",
        )
    )

    # Check 6: Queue created before tasks start using it
    queue_create_pos = -1
    for token in ["xQueueCreate", "osMessageQueueNew"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            queue_create_pos = pos if queue_create_pos == -1 else min(queue_create_pos, pos)

    task_create_pos = -1
    for token in ["xTaskCreate", "osThreadNew"]:
        pos = find_in_code(generated_code, token)
        if pos != -1:
            task_create_pos = pos if task_create_pos == -1 else min(task_create_pos, pos)

    queue_before_tasks = (
        queue_create_pos != -1
        and task_create_pos != -1
        and queue_create_pos < task_create_pos
    )
    details.append(
        CheckDetail(
            check_name="queue_created_before_tasks",
            passed=queue_before_tasks,
            expected="Queue created before tasks are started",
            actual="correct order" if queue_before_tasks else "wrong order or missing",
            check_type="constraint",
        )
    )

    # Check: No cross-platform API contamination
    cross_plat = check_no_cross_platform_apis(generated_code, skip_platforms=["Linux_Userspace", "STM32_HAL", "FreeRTOS"])
    details.append(CheckDetail(
        check_name="no_cross_platform_apis",
        passed=len(cross_plat) == 0,
        expected="No Arduino/POSIX APIs (STM32 HAL and FreeRTOS are expected)",
        actual="clean" if not cross_plat else f"found: {[a for a, _ in cross_plat]}",
        check_type="constraint",
    ))

    # Check: every task stack is at least configMINIMAL_STACK_SIZE.
    small = undersized_task_stacks(generated_code)
    details.append(
        CheckDetail(
            check_name="task_stacks_at_least_minimal",
            passed=not small,
            expected="each task stack >= configMINIMAL_STACK_SIZE (128 words / 512 bytes)",
            actual="adequate" if not small else f"stack too small: {small}",
            check_type="constraint",
        )
    )

    return details
