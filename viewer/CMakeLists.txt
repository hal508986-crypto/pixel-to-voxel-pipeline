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

add_executable(sprite_baker src/sprite_baker.cpp)
target_include_directories(sprite_baker PRIVATE "${RAYLIB_DIR}/include")
target_link_directories(sprite_baker PRIVATE "${RAYLIB_DIR}/lib")
target_link_libraries(sprite_baker PRIVATE raylibdll opengl32)
if(MSVC)
    target_compile_options(sprite_baker PRIVATE /utf-8)
endif()

add_custom_command(TARGET sprite_baker POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${RAYLIB_DIR}/lib/raylib.dll"
        "$<TARGET_FILE_DIR:sprite_baker>/raylib.dll"
    COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:sprite_baker>/shaders"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.vs"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.fs"
        "$<TARGET_FILE_DIR:sprite_baker>/shaders"
)

add_executable(sprite_relight src/sprite_relight.cpp)
target_include_directories(sprite_relight PRIVATE "${RAYLIB_DIR}/include")
target_link_directories(sprite_relight PRIVATE "${RAYLIB_DIR}/lib")
target_link_libraries(sprite_relight PRIVATE raylibdll opengl32)
if(MSVC)
    target_compile_options(sprite_relight PRIVATE /utf-8 /W4)
endif()

add_custom_command(TARGET sprite_relight POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${RAYLIB_DIR}/lib/raylib.dll"
        "$<TARGET_FILE_DIR:sprite_relight>/raylib.dll"
    COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:sprite_relight>/shaders"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.vs"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.fs"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/relight_lighting.glsl"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_relight.fs"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_depth.fs"
        "${CMAKE_CURRENT_SOURCE_DIR}/shaders/voxel_relight_ref.fs"
        "$<TARGET_FILE_DIR:sprite_relight>/shaders"
)

foreach(target IN ITEMS hd2d_scene_viewer hd2d_scene_viewer_dgpu)
    add_executable(${target} src/hd2d_scene_viewer.cpp)
    target_include_directories(${target} PRIVATE "${RAYLIB_DIR}/include")
    target_link_directories(${target} PRIVATE "${RAYLIB_DIR}/lib")
    target_link_libraries(${target} PRIVATE raylibdll opengl32)
    if(MSVC)
        target_compile_options(${target} PRIVATE /utf-8 /W4)
    endif()
    add_custom_command(TARGET ${target} POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${RAYLIB_DIR}/lib/raylib.dll" "$<TARGET_FILE_DIR:${target}>/raylib.dll"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:${target}>/shaders"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_sprite.vs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_sprite.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_terrain.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_effect.vs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_effect.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_lighting.glsl"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_shadow.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/relight_lighting.glsl"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.vs"
            "$<TARGET_FILE_DIR:${target}>/shaders"
    )
endforeach()
target_compile_definitions(hd2d_scene_viewer_dgpu PRIVATE HD2D_REQUEST_DGPU)

foreach(target IN ITEMS hd2d_hybrid_viewer hd2d_hybrid_viewer_dgpu)
    add_executable(${target} src/hd2d_hybrid_viewer.cpp)
    target_include_directories(${target} PRIVATE "${RAYLIB_DIR}/include")
    target_link_directories(${target} PRIVATE "${RAYLIB_DIR}/lib")
    target_link_libraries(${target} PRIVATE raylibdll opengl32 bcrypt)
    if(MSVC)
        target_compile_options(${target} PRIVATE /utf-8 /W4 /WX)
    endif()
    add_custom_command(TARGET ${target} POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${RAYLIB_DIR}/lib/raylib.dll" "$<TARGET_FILE_DIR:${target}>/raylib.dll"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:${target}>/shaders"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_3d_outline_post.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.vs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/voxel_relight_ref.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/relight_lighting.glsl"
            "$<TARGET_FILE_DIR:${target}>/shaders"
    )
endforeach()
target_compile_definitions(hd2d_hybrid_viewer_dgpu PRIVATE HD2D_HYBRID_REQUEST_DGPU)

foreach(target IN ITEMS hd2d_enemy_viewer hd2d_enemy_viewer_dgpu)
    add_executable(${target} src/hd2d_enemy_viewer.cpp)
    target_include_directories(${target} PRIVATE "${RAYLIB_DIR}/include")
    target_link_directories(${target} PRIVATE "${RAYLIB_DIR}/lib")
    target_link_libraries(${target} PRIVATE raylibdll opengl32 bcrypt)
    if(MSVC)
        target_compile_options(${target} PRIVATE /utf-8 /W4)
    endif()
    add_custom_command(TARGET ${target} POST_BUILD
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${RAYLIB_DIR}/lib/raylib.dll" "$<TARGET_FILE_DIR:${target}>/raylib.dll"
        COMMAND ${CMAKE_COMMAND} -E make_directory "$<TARGET_FILE_DIR:${target}>/shaders"
        COMMAND ${CMAKE_COMMAND} -E copy_if_different
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_sprite.vs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_sprite.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_vfx.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_model.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_post.vs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_post.fs"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/hd2d_enemy_lighting.glsl"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/relight_lighting.glsl"
            "${CMAKE_CURRENT_SOURCE_DIR}/shaders/sprite_bake.vs"
            "$<TARGET_FILE_DIR:${target}>/shaders"
    )
endforeach()
target_compile_definitions(hd2d_enemy_viewer_dgpu PRIVATE HD2D_REQUEST_DGPU)
