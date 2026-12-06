cmake_minimum_required(VERSION 3.16)
project(cobot_hardware LANGUAGES CXX)

if(NOT CMAKE_CXX_STANDARD)
  set(CMAKE_CXX_STANDARD 17)
endif()
add_compile_options(-Wall -Wextra)

find_package(ament_cmake REQUIRED)
find_package(hardware_interface REQUIRED)
find_package(pluginlib REQUIRED)
find_package(rclcpp REQUIRED)
find_package(rclcpp_lifecycle REQUIRED)

# Simulated vendor link (stands in for the robot controller)
add_library(cobot_link_sim SHARED sim/cobot_link_sim.cpp)
target_include_directories(cobot_link_sim PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>)

# The generated hardware interface
add_library(cobot_hardware SHARED src/hardware.cpp)
target_include_directories(cobot_hardware PRIVATE include)
target_link_libraries(cobot_hardware PUBLIC
  cobot_link_sim
  hardware_interface::hardware_interface
  pluginlib::pluginlib
  rclcpp::rclcpp
  rclcpp_lifecycle::rclcpp_lifecycle)
pluginlib_export_plugin_description_file(hardware_interface cobot_hardware.xml)

# Runtime harness: loads the plugin through the ResourceManager
add_executable(rm_harness test/rm_harness.cpp)
target_include_directories(rm_harness PRIVATE include)
target_link_libraries(rm_harness
  cobot_link_sim
  hardware_interface::hardware_interface
  rclcpp::rclcpp
  rclcpp_lifecycle::rclcpp_lifecycle)

install(TARGETS cobot_link_sim cobot_hardware
  LIBRARY DESTINATION lib
  ARCHIVE DESTINATION lib
  RUNTIME DESTINATION bin)
install(TARGETS rm_harness RUNTIME DESTINATION lib/${PROJECT_NAME})

ament_package()
