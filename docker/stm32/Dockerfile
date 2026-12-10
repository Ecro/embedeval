# Build-and-run image for STM32 HAL (+ FreeRTOS) cases: STM32F407VG.
#
# The evaluator writes the answer to /work/main.c and runs `stm32-build`:
# compile + link against the HAL/LL drivers, the CMSIS startup code and,
# when the answer includes a FreeRTOS header, the FreeRTOS kernel.
FROM ubuntu:24.04

ARG HAL_VERSION=v1.8.6
ARG CMSIS_DEVICE_VERSION=v2.6.12
ARG CMSIS_CORE_VERSION=v5.9.0_20250520
ARG FREERTOS_VERSION=V11.2.0

RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc-arm-none-eabi libnewlib-arm-none-eabi binutils-arm-none-eabi \
        make git ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Sources, pinned. A failed clone fails the build (no `|| true`).
RUN set -e; mkdir -p /opt/stm32; cd /opt/stm32; \
    git clone -q --depth 1 --branch ${HAL_VERSION} https://github.com/STMicroelectronics/stm32f4xx_hal_driver.git hal; \
    git clone -q --depth 1 --branch ${CMSIS_DEVICE_VERSION} https://github.com/STMicroelectronics/cmsis_device_f4.git device; \
    git clone -q --depth 1 --branch ${CMSIS_CORE_VERSION} https://github.com/STMicroelectronics/cmsis_core.git core; \
    git clone -q --depth 1 --branch ${FREERTOS_VERSION} https://github.com/FreeRTOS/FreeRTOS-Kernel.git freertos; \
    rm -rf */.git

COPY env/ /opt/stm32/env/
COPY stm32-build /usr/local/bin/
RUN chmod +x /usr/local/bin/stm32-build \
    && cp /opt/stm32/hal/Inc/stm32f4xx_hal_conf_template.h /opt/stm32/env/stm32f4xx_hal_conf.h \
    && cp /opt/stm32/device/Source/Templates/gcc/startup_stm32f407xx.s /opt/stm32/env/ \
    && cp /opt/stm32/device/Source/Templates/system_stm32f4xx.c /opt/stm32/env/ \
    && stm32-build --prebuild

WORKDIR /work
