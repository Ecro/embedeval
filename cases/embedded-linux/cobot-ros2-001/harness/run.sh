#!/bin/bash
# L2: load the plugin through the ResourceManager against the simulated robot
set -u
if [ -f /opt/ros/jazzy/setup.bash ]; then
	set +u
	# shellcheck disable=SC1091
	source /opt/ros/jazzy/setup.bash
	set -u
fi
export AMENT_PREFIX_PATH="$PWD/install${AMENT_PREFIX_PATH:+:$AMENT_PREFIX_PATH}"
export LD_LIBRARY_PATH="$PWD/install/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export RCUTILS_LOGGING_BUFFERED_STREAM=0
exec ./install/lib/cobot_hardware/rm_harness
