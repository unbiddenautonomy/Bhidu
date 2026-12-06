cmake_minimum_required(VERSION 3.8)
project(bhidu_executive)

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
find_package(bb_interfaces REQUIRED)

# Language to goal is plain Python in bhidu_executive/language, with a ROS node around it.
# The task executive (BehaviorTree.CPP) will be added here.
ament_python_install_package(${PROJECT_NAME})
install(PROGRAMS
  scripts/language_node
  scripts/say_to_bhidu
  DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config launch DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  find_package(launch_testing_ament_cmake REQUIRED)
  ament_add_pytest_test(test_commands test/test_commands.py
    APPEND_ENV PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR})
  ament_add_pytest_test(test_language test/test_language.py
    APPEND_ENV PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR})
  ament_add_pytest_test(test_flake8 test/test_flake8.py
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
  add_launch_test(test/test_language_node.py TIMEOUT 120)
endif()

ament_package()
