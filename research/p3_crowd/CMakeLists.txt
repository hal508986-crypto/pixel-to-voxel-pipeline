cmake_minimum_required(VERSION 3.20)
project(p3_crowd_research LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(MSVC)
    add_compile_options(/utf-8)
endif()

add_library(p3_runtime INTERFACE)
target_include_directories(p3_runtime INTERFACE "${CMAKE_CURRENT_SOURCE_DIR}/runtime/include")

add_executable(p3_cpu_benchmark apps/cpu_benchmark/main.cpp)
target_link_libraries(p3_cpu_benchmark PRIVATE p3_runtime)

add_executable(test_p3_runtime tests/cpp/test_p3_runtime.cpp)
target_link_libraries(test_p3_runtime PRIVATE p3_runtime)

add_executable(test_p3_1_regressions tests/cpp/test_p3_1_regressions.cpp)
target_link_libraries(test_p3_1_regressions PRIVATE p3_runtime)

add_executable(dump_animation_fk_samples tests/cpp/dump_animation_fk_samples.cpp)
target_link_libraries(dump_animation_fk_samples PRIVATE p3_runtime)

add_executable(dump_preset_meshes tests/cpp/dump_preset_meshes.cpp)
target_link_libraries(dump_preset_meshes PRIVATE p3_runtime)

enable_testing()
add_test(NAME p3_runtime COMMAND test_p3_runtime)
add_test(NAME p3_1_regressions COMMAND test_p3_1_regressions)
set_tests_properties(p3_runtime p3_1_regressions PROPERTIES WORKING_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}")

if(WIN32)
    set(RAYLIB_ROOT "${CMAKE_CURRENT_SOURCE_DIR}/../../external/raylib/raylib-5.5_win64_msvc16" CACHE PATH "raylib 5.5 SDK")
    if(EXISTS "${RAYLIB_ROOT}/include/raylib.h" AND EXISTS "${RAYLIB_ROOT}/lib/raylibdll.lib")
        add_executable(p3_crowd_viewer apps/crowd_viewer/main.cpp)
        target_include_directories(p3_crowd_viewer PRIVATE "${RAYLIB_ROOT}/include" "${CMAKE_CURRENT_SOURCE_DIR}/../../viewer/src")
        target_link_libraries(p3_crowd_viewer PRIVATE p3_runtime "${RAYLIB_ROOT}/lib/raylibdll.lib" opengl32 winmm gdi32 user32 shell32 psapi)
        add_custom_command(TARGET p3_crowd_viewer POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RAYLIB_ROOT}/lib/raylib.dll" "$<TARGET_FILE_DIR:p3_crowd_viewer>/raylib.dll")
        add_executable(p3_crowd_viewer_dgpu apps/crowd_viewer/main.cpp)
        target_compile_definitions(p3_crowd_viewer_dgpu PRIVATE P3_REQUEST_DGPU)
        target_include_directories(p3_crowd_viewer_dgpu PRIVATE "${RAYLIB_ROOT}/include" "${CMAKE_CURRENT_SOURCE_DIR}/../../viewer/src")
        target_link_libraries(p3_crowd_viewer_dgpu PRIVATE p3_runtime "${RAYLIB_ROOT}/lib/raylibdll.lib" opengl32 winmm gdi32 user32 shell32 psapi)
        add_custom_command(TARGET p3_crowd_viewer_dgpu POST_BUILD
            COMMAND ${CMAKE_COMMAND} -E copy_if_different "${RAYLIB_ROOT}/lib/raylib.dll" "$<TARGET_FILE_DIR:p3_crowd_viewer_dgpu>/raylib.dll")
    else()
        message(WARNING "raylib 5.5 SDK was not found; CPU targets remain available")
    endif()
endif()
