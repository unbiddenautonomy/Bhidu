cmake_minimum_required(VERSION 3.8)
project(bhidu_voice)

find_package(ament_cmake REQUIRED)
find_package(ament_cmake_python REQUIRED)
find_package(bb_interfaces REQUIRED)

ament_python_install_package(${PROJECT_NAME})
install(PROGRAMS scripts/voice_node scripts/bhidu_voice_bench scripts/bhidu_voice_fetch
  DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY config corpus launch DESTINATION share/${PROJECT_NAME})

if(BUILD_TESTING)
  find_package(ament_cmake_pytest REQUIRED)
  find_package(launch_testing_ament_cmake REQUIRED)
  # Engine tests skip themselves when Vosk, faster-whisper or Piper models are missing;
  # the voice workflow runs them with the models.
  ament_add_pytest_test(test_core test
    APPEND_ENV PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}
    WORKING_DIRECTORY ${CMAKE_CURRENT_SOURCE_DIR})
  add_launch_test(test_launch/test_voice_node.py TIMEOUT 120)
endif()

ament_package()
