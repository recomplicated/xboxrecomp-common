# The build setup every game shares: the pinned xboxrecomp toolkit, the
# Direct3D-level Vulkan renderer and the shared debugging support. A game's
# CMakeLists.txt includes this after project(), then adds its executable with
# XR_D3D_SOURCES and XR_DEBUG_SOURCES, includes XR_D3D_INCLUDES and
# XR_DEBUG_INCLUDE_DIR, links XR_GLSLANG_LIBS from XR_GLSLANG_DIR/lib, and
# passes its generated sources to xr_generated_sources().
#
# The game repository (XR_GAME_ROOT, default CMAKE_SOURCE_DIR) holds
# TOOLKIT_COMMIT and, if it uses it, the renderer as the submodule common/d3d;
# without it the toolkit's pushbuffer Vulkan renderer is built. The toolkit,
# deps/ (Vulkan headers, glslang) and extracted/ (unpacked discs) sit next to
# it; the cache variables below move them.

if(NOT DEFINED XR_GAME_ROOT)
    set(XR_GAME_ROOT "${CMAKE_SOURCE_DIR}")
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
add_compile_definitions(WIN32_LEAN_AND_MEAN NOMINMAX)

# Half the cores for /MP: each cl.exe holds a whole generated chunk at /O2.
cmake_host_system_information(RESULT _xr_cores QUERY NUMBER_OF_LOGICAL_CORES)
math(EXPR _xr_default_jobs "${_xr_cores} / 2")
if(_xr_default_jobs LESS 1)
    set(_xr_default_jobs 1)
endif()
set(XR_COMPILE_JOBS "${_xr_default_jobs}" CACHE STRING
    "Parallel cl.exe processes for the recompiled sources (/MP<n>)")

# Command-line MSBuild reads Directory.Build.rsp next to the solution: builds
# run at below-normal priority, so they keep every core but yield to the rest
# of the machine.
if(CMAKE_GENERATOR MATCHES "Visual Studio")
    file(WRITE "${CMAKE_BINARY_DIR}/Directory.Build.rsp" "-lowPriority\n")
endif()

# Diagnostics. Project-wide: the runtime libraries define the loggers only
# when built with the same definition.
option(XR_ABI_CHECK "Report lifted functions that clobber callee-saved registers" OFF)
if(XR_ABI_CHECK)
    add_compile_definitions(RECOMP_ABI_CHECK)
endif()

# MSVC skips optimizing any function past a size limit (C4883, hidden by /w),
# and an engine's largest lifted functions are past it.
option(XR_OPTIMIZE_HUGE
       "Optimize the generated code's huge functions too (MSVC; a full build takes about 3x as long)" OFF)

# Compile options for a game's generated sources: no warnings (the
# translator's C trips many), plus /d2OptimizeHugeFunctions with
# XR_OPTIMIZE_HUGE.
function(xr_generated_sources)
    if(MSVC)
        set(_opts /w)
        if(XR_OPTIMIZE_HUGE)
            list(APPEND _opts /d2OptimizeHugeFunctions)
        endif()
    else()
        set(_opts -w)
    endif()
    set_source_files_properties(${ARGN} PROPERTIES COMPILE_OPTIONS "${_opts}")
endfunction()

# Where the unpacked discs live (outside every repository on purpose).
set(XR_EXTRACTED_DIR "${XR_GAME_ROOT}/../extracted" CACHE PATH
    "Folder holding the unpacked discs (<game id>/default.xbe)")

# ── xboxrecomp toolkit, pinned ─────────────────────────────────
set(XBOXRECOMP_DIR "${XR_GAME_ROOT}/../xboxrecomp" CACHE PATH
    "Path to the xboxrecomp toolkit")

file(STRINGS "${XR_GAME_ROOT}/TOOLKIT_COMMIT" _xr_pinned LIMIT_COUNT 1)
find_package(Git QUIET)
if(GIT_FOUND)
    execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${XBOXRECOMP_DIR}" rev-parse HEAD
                    OUTPUT_VARIABLE _xr_actual OUTPUT_STRIP_TRAILING_WHITESPACE
                    ERROR_QUIET)
    if(NOT _xr_actual STREQUAL _xr_pinned)
        message(WARNING "xboxrecomp at ${XBOXRECOMP_DIR} is '${_xr_actual}', "
                        "this project is pinned to '${_xr_pinned}' (TOOLKIT_COMMIT).")
    endif()
    # The generated C needs a regen only when the translator it was made by
    # differs from this toolkit's (tools/regen.sh writes .regen-stamp; the
    # translator's paths are in tools/translator-paths.txt). Any other
    # toolkit change is a rebuild.
    set(_xr_stamp "${XR_GAME_ROOT}/src/recomp/gen/.regen-stamp")
    if(EXISTS "${_xr_stamp}")
        file(STRINGS "${CMAKE_CURRENT_LIST_DIR}/../tools/translator-paths.txt" _xr_paths)
        execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${XBOXRECOMP_DIR}" status --porcelain -- ${_xr_paths}
                        OUTPUT_VARIABLE _xr_dirty OUTPUT_STRIP_TRAILING_WHITESPACE ERROR_QUIET)
        set(_xr_trees "")
        foreach(_p IN LISTS _xr_paths)
            execute_process(COMMAND "${GIT_EXECUTABLE}" -C "${XBOXRECOMP_DIR}" rev-parse --verify --quiet "HEAD:${_p}"
                            OUTPUT_VARIABLE _t OUTPUT_STRIP_TRAILING_WHITESPACE
                            RESULT_VARIABLE _r ERROR_QUIET)
            if(NOT _r EQUAL 0)
                set(_t "-")
            endif()
            string(APPEND _xr_trees "${_t}")
        endforeach()
        string(SHA256 _xr_translator "${_xr_trees}")
        string(SUBSTRING "${_xr_translator}" 0 16 _xr_translator)
        file(STRINGS "${_xr_stamp}" _xr_made_by REGEX "^translator ")
        if(_xr_dirty OR NOT _xr_made_by STREQUAL "translator ${_xr_translator}")
            message(WARNING "The generated C was made by another translator than the one in "
                            "${XBOXRECOMP_DIR}: run ./regen.sh before building.")
        endif()
    endif()
endif()

# Clang/GCC: no fused multiply-add the guest's x87/SSE code never did.
if(NOT MSVC)
    add_compile_options(-ffp-contract=off)
endif()

# Vulkan headers only: the loader (vulkan-1.dll) comes with the GPU driver and
# is opened at run time.
set(XR_VULKAN_INCLUDE_DIR "${XR_GAME_ROOT}/../deps/vulkan/include" CACHE PATH
    "Vulkan-Headers include directory")
if(NOT EXISTS "${XR_VULKAN_INCLUDE_DIR}/vulkan/vulkan.h")
    message(FATAL_ERROR "No Vulkan headers at ${XR_VULKAN_INCLUDE_DIR}: "
                        "clone https://github.com/KhronosGroup/Vulkan-Headers and set XR_VULKAN_INCLUDE_DIR")
endif()

# The renderer: common/d3d (Direct3D-level) when the game has that submodule,
# else the toolkit's pushbuffer Vulkan renderer, with Dear ImGui from deps/ for
# its menu (F1) and panel (F10).
set(XR_D3D_DIR "${XR_GAME_ROOT}/common/d3d")
set(XR_HAVE_D3D OFF)
if(EXISTS "${XR_GAME_ROOT}/.gitmodules")
    file(STRINGS "${XR_GAME_ROOT}/.gitmodules" _xr_d3d_module REGEX "path = common/d3d$")
    if(_xr_d3d_module)
        set(XR_HAVE_D3D ON)
    endif()
endif()
if(NOT XR_HAVE_D3D)
    set(XBOXRECOMP_NV2A_VK ON CACHE BOOL "Build the Vulkan rasteriser for the pushbuffer executor" FORCE)
    set(XBOXRECOMP_VULKAN_INCLUDE "${XR_VULKAN_INCLUDE_DIR}" CACHE PATH "Folder with vulkan/vulkan_core.h")
    set(XBOXRECOMP_IMGUI "${XR_GAME_ROOT}/../deps/imgui" CACHE PATH "Dear ImGui's folder, for the panel and the menu")
    if(NOT EXISTS "${XBOXRECOMP_IMGUI}/imgui.h")
        message(FATAL_ERROR "No Dear ImGui at ${XBOXRECOMP_IMGUI}: "
                            "clone https://github.com/ocornut/imgui (v1.93.0) there or set XBOXRECOMP_IMGUI")
    endif()
    add_compile_definitions(XR_NO_D3D)
endif()

add_subdirectory(${XBOXRECOMP_DIR} ${CMAKE_BINARY_DIR}/xboxrecomp)

# Debug info inside the objects of the runtime libraries most often on a crash
# stack, so stacks and profiles name their source lines.
if(MSVC)
    foreach(_lib xbox_apu xbox_usb xbox_kernel)
        if(TARGET ${_lib})
            target_compile_options(${_lib} PRIVATE /Z7)
        endif()
    endforeach()
endif()

# ── The renderer (common/d3d, its own repository: xbox-d3d-vulkan) ──
if(NOT XR_HAVE_D3D)
    set(XR_D3D_SOURCES "")
    set(XR_D3D_INCLUDES "")
    set(XR_GLSLANG_LIBS "")
elseif(NOT EXISTS "${XR_D3D_DIR}/vk_backend.cpp")
    message(FATAL_ERROR "common/d3d is empty: run git submodule update --init")
else()
# glslang (HLSL -> SPIR-V at run time), built static with MSVC from source by
# common/d3d/tools/build-glslang.ps1.
set(XR_GLSLANG_DIR "${XR_GAME_ROOT}/../deps/glslang-msvc" CACHE PATH
    "glslang install prefix (include/, lib/)")
if(NOT EXISTS "${XR_GLSLANG_DIR}/include/glslang/Include/glslang_c_interface.h")
    message(FATAL_ERROR "No glslang at ${XR_GLSLANG_DIR}: run common/d3d/tools/build-glslang.ps1")
endif()
set(XR_GLSLANG_LIBS glslang MachineIndependent GenericCodeGen OSDependent SPIRV glslang-default-resource-limits)
# The renderer's sources, compiled into the game (state.cpp reads the game's
# d3d_funcs.h); xd3d.cmake also fetches the renderer's third-party submodules.
include(${XR_D3D_DIR}/xd3d.cmake)
set(XR_D3D_SOURCES ${XD3D_SOURCES})
set(XR_D3D_INCLUDES ${XD3D_INCLUDES} ${XR_VULKAN_INCLUDE_DIR} ${XR_GLSLANG_DIR}/include)
endif()

# ── The exe's icon: the XBE's title image, the one the dashboard shows ──
# xr_title_icon(<target> <xbe>) converts it at build time into the build
# folder (it is game data, so it never enters the repository) and links it
# as icon resource 1, which Explorer shows and the window class loads.
find_package(Python3 QUIET COMPONENTS Interpreter)
set(_XR_ICON_TOOL "${CMAKE_CURRENT_LIST_DIR}/../tools/xbe_icon.py")
function(xr_title_icon target xbe)
    if(NOT WIN32)
        return()
    endif()
    if(NOT Python3_Interpreter_FOUND OR NOT EXISTS "${xbe}")
        message(WARNING "xr_title_icon: no Python 3 or no ${xbe}; ${target} keeps the default icon")
        return()
    endif()
    set(_ico "${CMAKE_BINARY_DIR}/${target}_icon.ico")
    set(_rc  "${CMAKE_BINARY_DIR}/${target}_icon.rc")
    set(_tool "${_XR_ICON_TOOL}")
    add_custom_command(OUTPUT "${_ico}"
        COMMAND "${Python3_EXECUTABLE}" -I "${_tool}" "${xbe}" "${_ico}"
        DEPENDS "${xbe}" "${_tool}"
        COMMENT "Title image of ${xbe} -> ${target}_icon.ico"
        VERBATIM)
    file(TO_CMAKE_PATH "${_ico}" _ico_rc)
    file(WRITE "${_rc}" "1 ICON \"${_ico_rc}\"\n")
    set_source_files_properties("${_rc}" PROPERTIES OBJECT_DEPENDS "${_ico}")
    target_sources(${target} PRIVATE "${_rc}" "${_ico}")
endfunction()

# ── Shared debugging support and defaults (src/xr_debug.c, xr_defaults.c) ──
# Compiled into the game, which supplies the toolkit's include directories.
get_filename_component(_xr_static_cling "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(XR_DEBUG_SOURCES "${_xr_static_cling}/src/xr_debug.c" "${_xr_static_cling}/src/xr_defaults.c")
set(XR_DEBUG_INCLUDE_DIR "${_xr_static_cling}/src")
