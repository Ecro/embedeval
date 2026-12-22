# Build image for embedded-linux cases: kernel modules, userspace C, eBPF,
# udev rules and systemd units.
#
# The evaluator mounts the answer read-only at /work/main.c and runs
# `linux-build <kind> [kernel]`. Kernel releases are pinned to the first
# Ubuntu GA builds, whose packages stay in the archive.
FROM ubuntu:24.04

ARG LINUX_5_15=5.15.0-25-generic
ARG LINUX_6_8=6.8.0-31-generic
ARG LIBGPIOD_VERSION=v2.2.4
ARG VMLINUX_H_COMMIT=c32912840154a82205530cd6d498b346ac73a6d1

# jammy only provides the 5.15 headers and their compiler; the low pin keeps
# every other package on noble. Derived from the image's own source list so
# arm64 hosts use ports.ubuntu.com.
RUN set -e; \
    sed 's/noble/jammy/g' /etc/apt/sources.list.d/ubuntu.sources > /etc/apt/sources.list.d/jammy.sources; \
    printf 'Package: *\nPin: release n=jammy*\nPin-Priority: 100\n' > /etc/apt/preferences.d/jammy; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        gcc-11 gcc-13 gcc libc6-dev make kmod ca-certificates git \
        clang libbpf-dev linux-libc-dev libsystemd-dev systemd udev \
        autoconf autoconf-archive automake libtool pkg-config \
        linux-headers-${LINUX_5_15} linux-headers-${LINUX_6_8}; \
    rm -rf /var/lib/apt/lists/*; \
    mkdir -p /opt/linux; \
    ln -s /lib/modules/${LINUX_5_15}/build /opt/linux/5.15; \
    ln -s /lib/modules/${LINUX_6_8}/build /opt/linux/6.8; \
    test -f /opt/linux/5.15/Module.symvers; \
    test -f /opt/linux/6.8/Module.symvers

# Ubuntu 24.04 ships libgpiod 1.6; the cases target the v2 API.
RUN set -e; \
    git clone -q --depth 1 --branch ${LIBGPIOD_VERSION} https://github.com/brgl/libgpiod.git /tmp/gpiod; \
    cd /tmp/gpiod; ./autogen.sh --prefix=/usr; \
    make -C include install; make -C lib install; ldconfig; rm -rf /tmp/gpiod

# vmlinux.h for CO-RE programs (arm64: the prompts target an i.MX8M Plus).
RUN set -e; \
    git init -q /tmp/btf; cd /tmp/btf; \
    git fetch -q --depth 1 https://github.com/libbpf/vmlinux.h.git ${VMLINUX_H_COMMIT}; \
    git checkout -q FETCH_HEAD; mkdir -p /opt/linux/btf; \
    cp -L include/aarch64/vmlinux.h /opt/linux/btf/vmlinux.h; rm -rf /tmp/btf

COPY linux-build /usr/local/bin/
RUN chmod +x /usr/local/bin/linux-build

WORKDIR /tmp
