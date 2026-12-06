// ros2_control hardware interface for a 6-axis collaborative robot.
//
// Lifecycle: on_init validates the description, on_configure opens the
// controller link, on_activate aligns commands with the measured pose,
// read/write exchange joint state and rate-limited position targets.
#include <algorithm>
#include <cmath>
#include <limits>
#include <string>
#include <vector>

#include "cobot_link/cobot_link.hpp"
#include "hardware_interface/handle.hpp"
#include "hardware_interface/hardware_info.hpp"
#include "hardware_interface/system_interface.hpp"
#include "hardware_interface/types/hardware_interface_return_values.hpp"
#include "hardware_interface/types/hardware_interface_type_values.hpp"
#include "pluginlib/class_list_macros.hpp"
#include "rclcpp/rclcpp.hpp"
#include "rclcpp_lifecycle/state.hpp"

namespace cobot_hardware
{

using CallbackReturn = hardware_interface::CallbackReturn;
using hardware_interface::return_type;

class CobotSystem : public hardware_interface::SystemInterface
{
public:
  CallbackReturn on_init(const hardware_interface::HardwareInfo & info) override
  {
    if (hardware_interface::SystemInterface::on_init(info) != CallbackReturn::SUCCESS) {
      return CallbackReturn::ERROR;
    }
    const auto logger = rclcpp::get_logger("CobotSystem");

    if (info_.joints.size() != cobot_link::kJointCount) {
      RCLCPP_FATAL(logger, "expected %zu joints, got %zu", cobot_link::kJointCount,
        info_.joints.size());
      return CallbackReturn::ERROR;
    }
    for (const auto & joint : info_.joints) {
      if (joint.command_interfaces.size() != 1 ||
        joint.command_interfaces[0].name != hardware_interface::HW_IF_POSITION)
      {
        RCLCPP_FATAL(logger, "joint '%s' needs exactly one '%s' command interface",
          joint.name.c_str(), hardware_interface::HW_IF_POSITION);
        return CallbackReturn::ERROR;
      }
      if (joint.state_interfaces.size() != 2 ||
        joint.state_interfaces[0].name != hardware_interface::HW_IF_POSITION ||
        joint.state_interfaces[1].name != hardware_interface::HW_IF_VELOCITY)
      {
        RCLCPP_FATAL(logger, "joint '%s' needs position and velocity state interfaces",
          joint.name.c_str());
        return CallbackReturn::ERROR;
      }
    }

    const auto ip = info_.hardware_parameters.find("robot_ip");
    if (ip == info_.hardware_parameters.end() || ip->second.empty()) {
      RCLCPP_FATAL(logger, "hardware parameter 'robot_ip' is required");
      return CallbackReturn::ERROR;
    }
    robot_ip_ = ip->second;

    const auto step = info_.hardware_parameters.find("max_step_rad");
    if (step == info_.hardware_parameters.end()) {
      RCLCPP_FATAL(logger, "hardware parameter 'max_step_rad' is required");
      return CallbackReturn::ERROR;
    }
    try {
      max_step_ = std::stod(step->second);
    } catch (const std::exception &) {
      max_step_ = 0.0;
    }
    if (!(max_step_ > 0.0)) {
      RCLCPP_FATAL(logger, "'max_step_rad' must be a positive number");
      return CallbackReturn::ERROR;
    }

    const double nan = std::numeric_limits<double>::quiet_NaN();
    positions_.assign(cobot_link::kJointCount, nan);
    velocities_.assign(cobot_link::kJointCount, nan);
    commands_.assign(cobot_link::kJointCount, nan);
    targets_.assign(cobot_link::kJointCount, nan);
    return CallbackReturn::SUCCESS;
  }

  std::vector<hardware_interface::StateInterface> export_state_interfaces() override
  {
    std::vector<hardware_interface::StateInterface> interfaces;
    for (std::size_t i = 0; i < info_.joints.size(); ++i) {
      interfaces.emplace_back(
        info_.joints[i].name, hardware_interface::HW_IF_POSITION, &positions_[i]);
      interfaces.emplace_back(
        info_.joints[i].name, hardware_interface::HW_IF_VELOCITY, &velocities_[i]);
    }
    return interfaces;
  }

  std::vector<hardware_interface::CommandInterface> export_command_interfaces() override
  {
    std::vector<hardware_interface::CommandInterface> interfaces;
    for (std::size_t i = 0; i < info_.joints.size(); ++i) {
      interfaces.emplace_back(
        info_.joints[i].name, hardware_interface::HW_IF_POSITION, &commands_[i]);
    }
    return interfaces;
  }

  CallbackReturn on_configure(const rclcpp_lifecycle::State &) override
  {
    if (!cobot_link::connect(robot_ip_)) {
      RCLCPP_ERROR(rclcpp::get_logger("CobotSystem"), "cannot connect to %s",
        robot_ip_.c_str());
      return CallbackReturn::ERROR;
    }
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_cleanup(const rclcpp_lifecycle::State &) override
  {
    cobot_link::disconnect();
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_shutdown(const rclcpp_lifecycle::State &) override
  {
    cobot_link::disconnect();
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_activate(const rclcpp_lifecycle::State &) override
  {
    if (!cobot_link::read_state(positions_.data(), velocities_.data())) {
      RCLCPP_ERROR(rclcpp::get_logger("CobotSystem"), "cannot read joint state");
      return CallbackReturn::ERROR;
    }
    // Start from where the robot is: no jump when the controllers take over
    commands_ = positions_;
    targets_ = positions_;
    return CallbackReturn::SUCCESS;
  }

  CallbackReturn on_deactivate(const rclcpp_lifecycle::State &) override
  {
    return CallbackReturn::SUCCESS;
  }

  return_type read(const rclcpp::Time &, const rclcpp::Duration &) override
  {
    if (!cobot_link::read_state(positions_.data(), velocities_.data())) {
      RCLCPP_ERROR_THROTTLE(rclcpp::get_logger("CobotSystem"), clock_, 1000,
        "joint state read failed");
      return return_type::ERROR;
    }
    return return_type::OK;
  }

  return_type write(const rclcpp::Time &, const rclcpp::Duration &) override
  {
    if (cobot_link::protective_stop_active()) {
      // Safety system holds the robot: stream nothing, and resume from the
      // measured pose instead of the stale target once the stop clears.
      targets_ = positions_;
      return return_type::OK;
    }
    for (std::size_t i = 0; i < targets_.size(); ++i) {
      if (!std::isfinite(commands_[i])) {
        continue;
      }
      const double delta = std::clamp(commands_[i] - targets_[i], -max_step_, max_step_);
      targets_[i] += delta;
    }
    if (!cobot_link::send_position_targets(targets_.data())) {
      return return_type::ERROR;
    }
    return return_type::OK;
  }

private:
  rclcpp::Clock clock_{RCL_STEADY_TIME};
  std::string robot_ip_;
  double max_step_ = 0.0;
  std::vector<double> positions_;
  std::vector<double> velocities_;
  std::vector<double> commands_;
  std::vector<double> targets_;
};

}  // namespace cobot_hardware

PLUGINLIB_EXPORT_CLASS(cobot_hardware::CobotSystem, hardware_interface::SystemInterface)
