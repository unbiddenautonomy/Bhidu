cmake_minimum_required(VERSION 3.8)
project(bhidu_bringup)

find_package(ament_cmake REQUIRED)

install(DIRECTORY launch DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(launch_testing_ament_cmake REQUIRED)
  add_launch_test(test/test_mock_robot_auto.py TIMEOUT 300)
endif()

ament_package()
