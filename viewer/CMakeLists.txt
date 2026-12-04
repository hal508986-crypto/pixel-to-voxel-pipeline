cmake_minimum_required(VERSION 3.18)
project(quarter_viewer LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

set(RAYLIB_DIR "${CMAKE_CURRENT_SOURCE_DIR}/../external/raylib/raylib-5.5_win64_msvc16")

add_executable(quarter_viewer
    src/main.cpp
    src/sysinfo.cpp
)

target_include_directories(quarter_viewer PRIVATE "${RAYLIB_DIR}/include")
target_link_directories(quarter_viewer PRIVATE "${RAYLIB_DIR}/lib")
target_link_libraries(quarter_viewer PRIVATE raylibdll psapi opengl32)

add_custom_command(TARGET quarter_viewer POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${RAYLIB_DIR}/lib/raylib.dll"
        "$<TARGET_FILE_DIR:quarter_viewer>/raylib.dll"
)
