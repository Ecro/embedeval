"""STM32 HAL (+ FreeRTOS) build for STM32 cases (L1).

Until 2026-12 STM32 cases never compiled in a benchmark run: L1 needed
``STM32_HAL_PATH`` on the host, which no run had, so every answer
auto-passed L1 — the held-out grader audit measured STM32 HAL at 43% of
unseen requirement violations caught. Builds now run in ``embedeval-stm32``
(``docker/stm32/Dockerfile``): the answer is compiled for an STM32F407VG and
linked against the HAL/LL drivers, the CMSIS startup code and, when it
includes a FreeRTOS header, the FreeRTOS kernel, so calling a HAL function
or macro that does not exist fails the build.

What the environment provides is part of the prompt (``target_line``):
a single-file answer cannot know that the project already has a SysTick
handler or a FreeRTOSConfig.h unless it is told.
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_IMAGE = "embedeval-stm32:latest"
# Versions pinned in docker/stm32/Dockerfile; prompts state them.
HAL_VERSION = "v1.8"
FREERTOS_VERSION = "V11.2"
CHIP = "STM32F407VG"
# FreeRTOSConfig.h: configLIBRARY_MAX_SYSCALL_INTERRUPT_PRIORITY.
MAX_SYSCALL_PRIORITY = 5


def image() -> str:
    """Docker image used for STM32 builds."""
    return os.environ.get("EMBEDEVAL_STM32_IMAGE", DEFAULT_IMAGE)


def build_command(workdir: Path, timeout: float) -> list[str]:
    """``stm32-build`` on ``workdir/main.c``, stopped from inside on timeout.

    Runs as the host user so the build tree needs no Docker to delete.
    """
    return [
        "docker",
        "run",
        "--rm",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{workdir}:/work",
        image(),
        "timeout",
        "--signal=KILL",
        str(int(timeout)),
        "stm32-build",
    ]


def target_line(freertos: bool) -> str:
    """The environment statement appended to an STM32 case's prompt."""
    line = (
        f"Target: {CHIP}, STM32CubeF4 HAL {HAL_VERSION}. The project provides "
        "the startup code, system_stm32f4xx.c, stm32f4xx_hal_conf.h with every "
        "HAL module enabled, and a SysTick_Handler that calls HAL_IncTick() "
        "unless your file defines its own."
    )
    if freertos:
        line += (
            f" FreeRTOS {FREERTOS_VERSION}, native API, with a provided "
            "FreeRTOSConfig.h: heap_4 (32 KB), mutexes, counting semaphores, "
            "software timers, static allocation with kernel-provided idle/timer "
            "task memory, no application hooks, "
            f"configMAX_SYSCALL_INTERRUPT_PRIORITY at level {MAX_SYSCALL_PRIORITY}. "
            "SVC_Handler and PendSV_Handler belong to the kernel, and the provided "
            "SysTick_Handler also drives the FreeRTOS tick."
        )
    return line
