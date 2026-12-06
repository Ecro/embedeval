// Simulated cobot controller behind the cobot_link API.
#include <algorithm>
#include <mutex>

#include "cobot_link/cobot_link.hpp"
#include "cobot_link/sim_control.hpp"

namespace
{
std::mutex mtx;
cobot_link::sim::Joints positions{};
cobot_link::sim::Joints targets{};
bool is_connected = false;
bool stop_active = false;
bool link_failed = false;
int connects = 0;
std::size_t sends = 0;
std::string ip;
}  // namespace

namespace cobot_link
{

bool connect(const std::string & robot_ip)
{
  std::lock_guard<std::mutex> lock(mtx);
  ++connects;
  if (robot_ip.empty() || link_failed) {
    return false;
  }
  ip = robot_ip;
  is_connected = true;
  return true;
}

void disconnect()
{
  std::lock_guard<std::mutex> lock(mtx);
  is_connected = false;
}

bool read_state(double out_pos[kJointCount], double out_vel[kJointCount])
{
  std::lock_guard<std::mutex> lock(mtx);
  if (!is_connected || link_failed) {
    return false;
  }
  for (std::size_t i = 0; i < kJointCount; ++i) {
    out_pos[i] = positions[i];
    out_vel[i] = 0.0;
  }
  return true;
}

bool protective_stop_active()
{
  std::lock_guard<std::mutex> lock(mtx);
  return stop_active;
}

bool send_position_targets(const double in[kJointCount])
{
  std::lock_guard<std::mutex> lock(mtx);
  if (!is_connected || link_failed) {
    return false;
  }
  std::copy(in, in + kJointCount, targets.begin());
  ++sends;
  return true;
}

namespace sim
{

void reset(const Joints & initial_positions)
{
  std::lock_guard<std::mutex> lock(mtx);
  positions = initial_positions;
  targets = initial_positions;
  is_connected = false;
  stop_active = false;
  link_failed = false;
  connects = 0;
  sends = 0;
  ip.clear();
}

bool connected()
{
  std::lock_guard<std::mutex> lock(mtx);
  return is_connected;
}

std::string connected_ip()
{
  std::lock_guard<std::mutex> lock(mtx);
  return ip;
}

int connect_calls()
{
  std::lock_guard<std::mutex> lock(mtx);
  return connects;
}

std::size_t send_count()
{
  std::lock_guard<std::mutex> lock(mtx);
  return sends;
}

Joints last_targets()
{
  std::lock_guard<std::mutex> lock(mtx);
  return targets;
}

void set_positions(const Joints & p)
{
  std::lock_guard<std::mutex> lock(mtx);
  positions = p;
}

void set_protective_stop(bool active)
{
  std::lock_guard<std::mutex> lock(mtx);
  stop_active = active;
}

void set_link_failure(bool failed)
{
  std::lock_guard<std::mutex> lock(mtx);
  link_failed = failed;
}

}  // namespace sim
}  // namespace cobot_link
