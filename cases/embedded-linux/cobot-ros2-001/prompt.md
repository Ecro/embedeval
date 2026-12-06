Write the ros2_control hardware interface for a 6-axis collaborative robot arm, for ROS 2 Jazzy, as a single C++ source file.

The robot is reached through the vendor's external-control client library. Its header is available as `"cobot_link/cobot_link.hpp"`:

```cpp
namespace cobot_link
{
constexpr std::size_t kJointCount = 6;
bool connect(const std::string & robot_ip);   // blocking, false on failure
void disconnect();                            // safe when not connected
bool read_state(double positions[kJointCount], double velocities[kJointCount]);  // non-blocking
bool protective_stop_active();
bool send_position_targets(const double targets[kJointCount]);                   // non-blocking
}
```

Packaging (already set up, do not write it): the package is `cobot_hardware`, and the plugin description exports class `cobot_hardware::CobotSystem` as `cobot_hardware/CobotSystem` with base class `hardware_interface::SystemInterface`. Your file must define that class and register it with pluginlib.

The robot description uses it like this:

```xml
<ros2_control name="CobotSystem" type="system">
  <hardware>
    <plugin>cobot_hardware/CobotSystem</plugin>
    <param name="robot_ip">192.168.10.20</param>
    <param name="max_step_rad">0.002</param>
  </hardware>
  <joint name="joint1">
    <command_interface name="position"/>
    <state_interface name="position"/>
    <state_interface name="velocity"/>
  </joint>
  <!-- joint2 ... joint6 identical -->
</ros2_control>
```

Requirements:
1. Refuse to initialise unless the description has exactly 6 joints, each with a single position command interface and position + velocity state interfaces, and both parameters are present and valid.
2. Do not talk to the robot before the component is configured. Release the connection on cleanup; the component must be configurable again afterwards.
3. When the controllers take over (activation) the arm must not move: whatever the controllers read back as the current command must be the robot's measured position.
4. Never move a joint target by more than `max_step_rad` per write cycle; approach the commanded position at that rate.
5. A joint whose command is not a valid number (no controller writing it yet) keeps its last target.
6. While the robot's safety system holds a protective stop, stream no targets and do not report an error; once it clears, resume from the robot's measured position.
7. Report communication failures in the read/write cycle to the framework as errors.
8. read() and write() run in the real-time control loop: no blocking calls and no heap allocation there.

Output ONLY the complete C++ source file.
