#!/bin/bash
# L1: build the hardware-interface plugin (ament_cmake package) and the harness
set -eu
if [ -f /opt/ros/jazzy/setup.bash ]; then
	set +u
	# shellcheck disable=SC1091
	source /opt/ros/jazzy/setup.bash
	set -u
fi
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX="$PWD/install" \
	-DBUILD_TESTING=OFF > cmake-configure.log 2>&1 || { cat cmake-configure.log; exit 1; }
cmake --build build -j"$(nproc)"
cmake --install build > /dev/null
