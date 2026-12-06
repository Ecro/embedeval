// Vendor-neutral client for the cobot controller's external-control link.
// Provided by the robot vendor SDK; the hardware interface links against it.
#ifndef COBOT_LINK__COBOT_LINK_HPP_
#define COBOT_LINK__COBOT_LINK_HPP_

#include <cstddef>
#include <string>

namespace cobot_link
{

constexpr std::size_t kJointCount = 6;

// Open the external-control session. Blocking; returns false on failure.
bool connect(const std::string & robot_ip);

// Close the session. Safe to call when not connected.
void disconnect();

// Latest joint state from the controller (rad, rad/s). Non-blocking.
// Returns false on a communication error.
bool read_state(double positions[kJointCount], double velocities[kJointCount]);

// True while the robot's safety system holds a protective stop.
bool protective_stop_active();

// Stream joint position targets (rad) for the next control cycle. Non-blocking.
// Returns false on a communication error.
bool send_position_targets(const double targets[kJointCount]);

}  // namespace cobot_link

#endif  // COBOT_LINK__COBOT_LINK_HPP_
