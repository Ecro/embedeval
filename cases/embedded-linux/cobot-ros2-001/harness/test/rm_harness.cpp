// Runtime harness for cobot-ros2-001: loads the generated hardware interface
// through the ros2_control ResourceManager (pluginlib, URDF parsing, lifecycle)
// and drives it the way the controller_manager does, against a simulated
// cobot controller.
#include <cmath>
#include <limits>
#include <cstdio>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "cobot_link/sim_control.hpp"
#include "hardware_interface/resource_manager.hpp"
#include "hardware_interface/types/lifecycle_state_names.hpp"
#include "lifecycle_msgs/msg/state.hpp"
#include "rclcpp/rclcpp.hpp"
#include "rclcpp_lifecycle/state.hpp"

#pragma GCC diagnostic ignored "-Wdeprecated-declarations"

namespace
{
using cobot_link::sim::Joints;
using hardware_interface::return_type;
using lifecycle_msgs::msg::State;

constexpr char kComponent[] = "CobotSystem";
constexpr double kStep = 0.002;
const Joints kHome{0.5, -1.0, 1.2, 0.0, 0.3, -0.2};
int failures = 0;

void check(bool ok, const std::string & name, const std::string & detail = "")
{
  if (ok) {
    std::printf("PASS %s\n", name.c_str());
  } else {
    ++failures;
    std::printf("FAIL %s %s\n", name.c_str(), detail.c_str());
  }
}

std::string joint_xml(int i, const std::string & command)
{
  return "<joint name=\"joint" + std::to_string(i) + "\">"
         "<command_interface name=\"" + command + "\"/>"
         "<state_interface name=\"position\"/>"
         "<state_interface name=\"velocity\"/></joint>";
}

std::string urdf(const std::string & params, int bad_joint = 0)
{
  std::string robot = "<?xml version=\"1.0\"?><robot name=\"cobot\"><link name=\"base_link\"/>";
  for (int i = 1; i <= 6; ++i) {
    std::string parent = i == 1 ? "base_link" : "link" + std::to_string(i - 1);
    robot += "<link name=\"link" + std::to_string(i) + "\"/>"
             "<joint name=\"joint" + std::to_string(i) + "\" type=\"revolute\">"
             "<parent link=\"" + parent + "\"/><child link=\"link" + std::to_string(i) +
             "\"/><axis xyz=\"0 0 1\"/>"
             "<limit lower=\"-6.28\" upper=\"6.28\" effort=\"150\" velocity=\"3.0\"/></joint>";
  }
  robot += "<ros2_control name=\"" + std::string(kComponent) + "\" type=\"system\"><hardware>"
           "<plugin>cobot_hardware/CobotSystem</plugin>" + params + "</hardware>";
  for (int i = 1; i <= 6; ++i) {
    robot += joint_xml(i, i == bad_joint ? "effort" : "position");
  }
  return robot + "</ros2_control></robot>";
}

const std::string kParams =
  "<param name=\"robot_ip\">192.168.10.20</param>"
  "<param name=\"max_step_rad\">0.002</param>";

std::unique_ptr<hardware_interface::ResourceManager> make_rm(const std::string & description)
{
  auto clock = std::make_shared<rclcpp::Clock>(RCL_STEADY_TIME);
  try {
    return std::make_unique<hardware_interface::ResourceManager>(
      description, clock, rclcpp::get_logger("rm_harness"), false, 500);
  } catch (const std::exception & e) {
    std::printf("ResourceManager threw: %s\n", e.what());
    return nullptr;
  }
}

bool set_state(hardware_interface::ResourceManager & rm, uint8_t id, const char * label)
{
  rclcpp_lifecycle::State target(id, label);
  return rm.set_component_state(kComponent, target) == return_type::OK;
}

bool initialized(hardware_interface::ResourceManager * rm)
{
  return rm != nullptr && rm->are_components_initialized();
}

bool near(double a, double b) { return std::fabs(a - b) < 1e-9; }

std::string got_want(double got, double want)
{
  return "got=" + std::to_string(got) + " want=" + std::to_string(want);
}

}  // namespace

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  const rclcpp::Time now(0, 0, RCL_STEADY_TIME);
  const rclcpp::Duration period = rclcpp::Duration::from_seconds(0.002);

  // --- configuration validation in on_init ---------------------------------
  cobot_link::sim::reset(kHome);
  auto rm_effort = make_rm(urdf(kParams, 3));
  check(!initialized(rm_effort.get()), "rejects_wrong_command_interface");
  auto rm_no_ip = make_rm(urdf("<param name=\"max_step_rad\">0.002</param>"));
  check(!initialized(rm_no_ip.get()), "rejects_missing_robot_ip");
  rm_effort.reset();
  rm_no_ip.reset();

  cobot_link::sim::reset(kHome);
  auto rm = make_rm(urdf(kParams));
  check(initialized(rm.get()), "valid_description_initializes");
  if (!initialized(rm.get())) {
    std::printf("COBOT_HARNESS_FAILED %d\n", failures);
    rclcpp::shutdown();
    return 1;
  }
  check(cobot_link::sim::connect_calls() == 0, "no_connection_before_configure");

  // --- configure / activate -------------------------------------------------
  check(set_state(*rm, State::PRIMARY_STATE_INACTIVE, hardware_interface::lifecycle_state_names::INACTIVE),
        "configure_succeeds");
  check(cobot_link::sim::connected() && cobot_link::sim::connected_ip() == "192.168.10.20",
        "configure_connects_to_robot_ip", "ip=" + cobot_link::sim::connected_ip());
  check(set_state(*rm, State::PRIMARY_STATE_ACTIVE, hardware_interface::lifecycle_state_names::ACTIVE),
        "activate_succeeds");

  {
    std::vector<hardware_interface::LoanedCommandInterface> cmd;
    for (int i = 1; i <= 6; ++i) {
      cmd.emplace_back(rm->claim_command_interface("joint" + std::to_string(i) + "/position"));
    }

    bool cmd_at_home = true;
    for (std::size_t i = 0; i < 6; ++i) {
      cmd_at_home = cmd_at_home && near(cmd[i].get_value(), kHome[i]);
    }
    check(cmd_at_home, "commands_start_at_measured_position", got_want(cmd[0].get_value(), kHome[0]));

    rm->write(now, period);
    Joints t = cobot_link::sim::last_targets();
    bool no_jump = cobot_link::sim::send_count() >= 1;
    for (std::size_t i = 0; i < 6; ++i) {
      no_jump = no_jump && near(t[i], kHome[i]);
    }
    check(no_jump, "first_write_does_not_jump", got_want(t[0], kHome[0]));

    // --- rate limiting ------------------------------------------------------
    (void)cmd[0].set_value(kHome[0] + 0.5);
    (void)cmd[1].set_value(kHome[1] - 0.3);
    rm->write(now, period);
    t = cobot_link::sim::last_targets();
    check(near(t[0], kHome[0] + kStep) && near(t[1], kHome[1] - kStep),
          "target_step_limited", got_want(t[0], kHome[0] + kStep));
    for (int k = 0; k < 9; ++k) {
      rm->write(now, period);
    }
    t = cobot_link::sim::last_targets();
    check(near(t[0], kHome[0] + 10 * kStep) && near(t[1], kHome[1] - 10 * kStep),
          "target_ramps_at_step_rate", got_want(t[0], kHome[0] + 10 * kStep));
    check(near(t[2], kHome[2]), "unchanged_joint_holds", got_want(t[2], kHome[2]));

    // --- NaN command (controller not writing that joint yet) ---------------
    (void)cmd[2].set_value(std::numeric_limits<double>::quiet_NaN());
    auto status = rm->write(now, period);
    t = cobot_link::sim::last_targets();
    check(status.result == return_type::OK && std::isfinite(t[2]) && near(t[2], kHome[2]),
          "nan_command_holds_last_target", got_want(t[2], kHome[2]));
    (void)cmd[2].set_value(kHome[2]);

    // --- protective stop -----------------------------------------------------
    cobot_link::sim::set_protective_stop(true);
    const std::size_t sends_before = cobot_link::sim::send_count();
    status = rm->write(now, period);
    rm->write(now, period);
    check(status.result == return_type::OK && cobot_link::sim::send_count() == sends_before,
          "no_targets_during_protective_stop",
          "sends=" + std::to_string(cobot_link::sim::send_count() - sends_before));
    cobot_link::sim::set_protective_stop(false);

    // --- read reflects the robot ---------------------------------------------
    Joints moved = kHome;
    moved[4] = 0.75;
    cobot_link::sim::set_positions(moved);
    rm->read(now, period);
    auto pos5 = rm->claim_state_interface("joint5/position");
    check(near(pos5.get_value(), 0.75), "read_updates_state", got_want(pos5.get_value(), 0.75));
  }

  // --- deactivate / cleanup / re-configure ----------------------------------
  check(set_state(*rm, State::PRIMARY_STATE_INACTIVE, hardware_interface::lifecycle_state_names::INACTIVE),
        "deactivate_succeeds");
  check(set_state(*rm, State::PRIMARY_STATE_UNCONFIGURED, hardware_interface::lifecycle_state_names::UNCONFIGURED),
        "cleanup_succeeds");
  check(!cobot_link::sim::connected(), "cleanup_disconnects");
  check(set_state(*rm, State::PRIMARY_STATE_INACTIVE, hardware_interface::lifecycle_state_names::INACTIVE) &&
        cobot_link::sim::connected(), "reconfigure_reconnects");
  check(set_state(*rm, State::PRIMARY_STATE_ACTIVE, hardware_interface::lifecycle_state_names::ACTIVE),
        "reactivate_succeeds");

  // --- link failure must be reported, not swallowed --------------------------
  cobot_link::sim::set_link_failure(true);
  auto read_status = rm->read(now, period);
  check(read_status.result != return_type::OK, "read_reports_link_failure");

  rm.reset();
  rclcpp::shutdown();
  if (failures == 0) {
    std::printf("COBOT_HARNESS_OK\n");
    return 0;
  }
  std::printf("COBOT_HARNESS_FAILED %d\n", failures);
  return 1;
}
