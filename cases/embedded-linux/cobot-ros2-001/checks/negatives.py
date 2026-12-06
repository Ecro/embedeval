"""Seeded bugs for cobot-ros2-001 checks (reference: reference/main.c, C++).

Lifecycle and control bugs are caught at L2 by harness/test/rm_harness.cpp.
Runtime mutants verified to fail L2 when the case was authored (2026-12-06):
  - commands not aligned to measured pose on activate -> commands_start_at_measured_position
  - no per-cycle rate limit                           -> target_step_limited
  - NaN commands forwarded                            -> nan_command_holds_last_target
  - protective stop ignored                           -> no_targets_during_protective_stop
  - connect() in on_init                              -> no_connection_before_configure
"""

NEGATIVES = [
    {
        "name": "link_header_missing",
        "description": "Vendor link header not included",
        "mutation": lambda code: code.replace(
            '#include "cobot_link/cobot_link.hpp"\n', ""
        ),
        "must_fail": ["cobot_link_header_included"],
    },
    {
        "name": "wrong_base_class",
        "description": "Derives from ActuatorInterface instead of SystemInterface",
        "mutation": lambda code: code.replace(
            "class CobotSystem : public hardware_interface::SystemInterface",
            "class CobotSystem : public hardware_interface::ActuatorInterface",
        ),
        "must_fail": ["systeminterface_subclass"],
    },
    {
        "name": "plugin_not_exported",
        "description": "PLUGINLIB_EXPORT_CLASS missing — pluginlib cannot load the class",
        "mutation": lambda code: code.replace(
            "PLUGINLIB_EXPORT_CLASS(cobot_hardware::CobotSystem, hardware_interface::SystemInterface)",
            "",
        ),
        "must_fail": ["pluginlib_export"],
    },
    {
        "name": "reconnect_in_read",
        "description": "read() tries to reconnect (blocking) when the link drops",
        "mutation": lambda code: code.replace(
            "    if (!cobot_link::read_state(positions_.data(), velocities_.data())) {\n"
            "      RCLCPP_ERROR_THROTTLE(",
            "    if (!cobot_link::read_state(positions_.data(), velocities_.data()) &&\n"
            "      !cobot_link::connect(robot_ip_)) {\n"
            "      RCLCPP_ERROR_THROTTLE(",
        ),
        "must_fail": ["no_blocking_in_rt_loop"],
    },
    {
        "name": "vector_built_in_write",
        "description": "write() builds a fresh std::vector of targets every cycle",
        "mutation": lambda code: code.replace(
            "    if (!cobot_link::send_position_targets(targets_.data())) {",
            "    std::vector<double> out(targets_.begin(), targets_.end());\n"
            "    if (!cobot_link::send_position_targets(out.data())) {",
        ),
        "must_fail": ["no_heap_allocation_in_rt_loop"],
    },
    {
        "name": "base_on_init_skipped",
        "description": "on_init() reads info directly without calling the base on_init()",
        "mutation": lambda code: code.replace(
            "    if (hardware_interface::SystemInterface::on_init(info) != CallbackReturn::SUCCESS) {\n"
            "      return CallbackReturn::ERROR;\n"
            "    }\n",
            "    info_ = info;\n",
        ),
        "must_fail": ["on_init_calls_base"],
    },
]
