#!/bin/bash
# L1: compile the RTDE client (Linux userspace, no third-party libraries)
set -eu
gcc -std=gnu11 -O2 -Wall -Wextra -o rtde_monitor src/main.c -lm
