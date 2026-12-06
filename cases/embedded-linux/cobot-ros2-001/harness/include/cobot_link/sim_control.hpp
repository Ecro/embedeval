// Test-side controls of the simulated cobot controller (harness only).
#ifndef COBOT_LINK__SIM_CONTROL_HPP_
#define COBOT_LINK__SIM_CONTROL_HPP_

#include <array>
#include <cstddef>
#include <string>

#include "cobot_link/cobot_link.hpp"

namespace cobot_link::sim
{

using Joints = std::array<double, kJointCount>;

void reset(const Joints & initial_positions);
bool connected();
std::string connected_ip();
int connect_calls();
std::size_t send_count();
Joints last_targets();
void set_positions(const Joints & positions);
void set_protective_stop(bool active);
void set_link_failure(bool failed);

}  // namespace cobot_link::sim

#endif  // COBOT_LINK__SIM_CONTROL_HPP_
