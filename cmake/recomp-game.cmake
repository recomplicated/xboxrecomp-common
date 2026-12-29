# The build setup every game shares: the pinned xboxrecomp toolkit with its
# pushbuffer Vulkan renderer, and the shared debugging support. A game's
# CMakeLists.txt includes this after project(), then adds its executable with
# XR_DEBUG_SOURCES, includes XR_DEBUG_INCLUDE_DIR, and passes its generated
# sources to xr_generated_sources().
#
# The game repository (XR_GAME_ROOT, default CMAKE_SOURCE_DIR) holds
# TOOLKIT_COMMIT. The toolkit, deps/ (Vulkan headers, Dear ImGui) and
# extracted/ (unpacked discs) sit next to it; the cache variables below move
# them.

if(NOT DEFINED XR_GAME_ROOT)
    set(XR_GAME_ROOT "${CMAKE_SOURCE_DIR}")
endif()

set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
add_compile_definitions(WIN32_LEAN_AND_MEAN NOMINMAX)

# Every logical core for /MP: split functions keep each cl.exe small. A normal
# variable, so a build folder that cached the old half-the-cores value moves too.
cmake_host_system_information(RESULT XR_COMPILE_JOBS QUERY NUMBER_OF_LOGICAL_CORES)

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
        if(MINGW)
            list(APPEND _opts -gline-tables-only)   # full types only for hand-written code
        endif()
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

# Clang/GCC: no fused multiply-add the guest's x87/SSE code never did, and
# none of the assumptions MSVC does not make (typed aliasing, no signed
# overflow), which the generated C and the runtime were only tested without.
if(NOT MSVC)
    add_compile_options(-ffp-contract=off -fno-strict-aliasing -fwrapv)
endif()
# Not on Arm: an acquire or release faults on the guest's unaligned addresses.
if(CMAKE_C_COMPILER_ID STREQUAL "Clang" AND NOT MSVC AND NOT CMAKE_SYSTEM_PROCESSOR STREQUAL "aarch64")
    add_compile_options(-fms-volatile)      # MSVC's /volatile:ms, x86's default
endif()
# llvm-mingw, the compiler of the releases and of tools/build.py: what the games
# give MSVC's linker (no ASLR, 16 MB of stack), and the C++ and thread runtimes
# inside the exe. Symbols go to a PDB and a .map beside the exe, as MSVC's do:
# crash reports, tools/hostprof.py, cdb and ETW read them.
if(MINGW)
    add_link_options(-static -Wl,--disable-dynamicbase -Wl,--stack,16777216)
    add_compile_options("$<$<COMPILE_LANGUAGE:C,CXX>:-g;-gcodeview>")
    add_link_options(-Wl,--pdb= -Wl,-Xlink=-map)
endif()

# Vulkan headers only: the loader (vulkan-1.dll) comes with the GPU driver and
# is opened at run time.
set(XR_VULKAN_INCLUDE_DIR "${XR_GAME_ROOT}/../deps/vulkan/include" CACHE PATH
    "Vulkan-Headers include directory")
if(NOT EXISTS "${XR_VULKAN_INCLUDE_DIR}/vulkan/vulkan.h")
    message(FATAL_ERROR "No Vulkan headers at ${XR_VULKAN_INCLUDE_DIR}: "
                        "clone https://github.com/KhronosGroup/Vulkan-Headers and set XR_VULKAN_INCLUDE_DIR")
endif()

# The toolkit's pushbuffer Vulkan renderer, with Dear ImGui from deps/ for its
# menu (F1) and panel (F10).
set(XBOXRECOMP_NV2A_VK ON CACHE BOOL "Build the Vulkan rasteriser for the pushbuffer executor" FORCE)
set(XBOXRECOMP_VULKAN_INCLUDE "${XR_VULKAN_INCLUDE_DIR}" CACHE PATH "Folder with vulkan/vulkan_core.h")
set(XBOXRECOMP_IMGUI "${XR_GAME_ROOT}/../deps/imgui" CACHE PATH "Dear ImGui's folder, for the panel and the menu")
if((WIN32 OR ANDROID) AND NOT EXISTS "${XBOXRECOMP_IMGUI}/imgui.h")
    message(FATAL_ERROR "No Dear ImGui at ${XBOXRECOMP_IMGUI}: "
                        "clone https://github.com/ocornut/imgui (v1.93.0) there or set XBOXRECOMP_IMGUI")
endif()

if(ANDROID)
    set(XBOXRECOMP_BUILD_D3D8 OFF CACHE BOOL "Build the bundled xbox_d3d8 compatibility layer" FORCE)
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

# ── The exe's icon: the XBE's title image, the one the dashboard shows ──
# Every game gets it from xr_windowed(), with nothing to ask for. The XBE is
# the release's game-data\ (two folders above source\game), else
# XR_EXTRACTED_DIR/<target>: a game's target is named as its extracted
# folder. Converted at build time into the build folder (game data never
# enters a repository) and linked as icon resource 1, which Explorer shows
# and the window class loads.
find_package(Python3 QUIET COMPONENTS Interpreter)
set(_XR_ICON_TOOL "${CMAKE_CURRENT_LIST_DIR}/../tools/xbe_icon.py")
function(_xr_title_icon target)
    if(NOT WIN32)
        return()
    endif()
    set(xbe "${CMAKE_SOURCE_DIR}/../../game-data/default.xbe")
    if(NOT EXISTS "${xbe}")
        set(xbe "${XR_EXTRACTED_DIR}/${target}/default.xbe")
    endif()
    if(NOT Python3_Interpreter_FOUND OR NOT EXISTS "${xbe}")
        message(WARNING "No Python 3 or no ${xbe}: ${target} keeps the default icon")
        return()
    endif()
    get_filename_component(xbe "${xbe}" ABSOLUTE)
    _xr_icon(${target} "${xbe}")
    set_property(TARGET ${target} PROPERTY XR_TITLE_XBE "${xbe}")    # for the launcher
endfunction()

# <target>_icon.ico from the XBE, linked as icon resource 1.
function(_xr_icon target xbe)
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

# ── A release's launcher: "<game name>.exe" beside bin\ ──────────
# setup (tools/setup/build.py) sets XR_LAUNCHER_NAME to the game's name and
# XR_LAUNCHER_FOR to its target. src/xr_launcher.c starts bin\<exe>; it has the
# game's icon when the game has one. Made once the game's
# CMakeLists has run, so no game needs to call anything.
set(XR_LAUNCHER_NAME "" CACHE STRING "A release's launcher name (setup sets it)")
set(XR_LAUNCHER_FOR "" CACHE STRING "The game target the launcher starts")
function(_xr_launcher)
    if(NOT XR_LAUNCHER_NAME OR NOT WIN32)
        return()
    endif()
    if(NOT TARGET "${XR_LAUNCHER_FOR}")
        message(FATAL_ERROR "XR_LAUNCHER_FOR: no target '${XR_LAUNCHER_FOR}'")
    endif()
    get_target_property(_bin "${XR_LAUNCHER_FOR}" RUNTIME_OUTPUT_DIRECTORY)
    get_filename_component(_root "${_bin}/.." ABSOLUTE)
    # Built under a plain name and copied: MinGW's link line splits a name
    # with a comma, such as "(Xbox, USA)", in -Wl,--out-implib.
    add_executable(xr_launcher WIN32 "${_xr_common}/src/xr_launcher.c"
                   "${_xr_common}/tools/setup/files.c" "${_xr_common}/src/xr_launcher.rc"
                   "${XBOXRECOMP_DIR}/src/platform/xr_ini.c")      # settings.ini's text
    target_include_directories(xr_launcher PRIVATE "${XBOXRECOMP_DIR}/src/platform")
    set_source_files_properties("${_xr_common}/src/xr_launcher.rc" PROPERTIES
        OBJECT_DEPENDS "${_xr_common}/src/xr_launcher.manifest")
    target_link_libraries(xr_launcher PRIVATE comctl32 shell32 ole32 uuid)
    if(MSVC)
        target_link_options(xr_launcher PRIVATE /MANIFEST:NO)   # xr_launcher.rc has it
    endif()
    add_custom_command(TARGET xr_launcher POST_BUILD
        COMMAND "${CMAKE_COMMAND}" -E copy "$<TARGET_FILE:xr_launcher>"
                "${_root}/${XR_LAUNCHER_NAME}.exe"
        VERBATIM)
    target_compile_definitions(xr_launcher PRIVATE
        XR_GAME_EXE="$<TARGET_FILE_NAME:${XR_LAUNCHER_FOR}>" UNICODE _UNICODE)
    if(MINGW)
        target_link_options(xr_launcher PRIVATE -municode)
    endif()
    get_target_property(_xbe "${XR_LAUNCHER_FOR}" XR_TITLE_XBE)
    if(_xbe)
        _xr_icon(xr_launcher "${_xbe}")
    endif()
endfunction()
cmake_language(DEFER DIRECTORY "${CMAKE_SOURCE_DIR}" CALL _xr_launcher)

# ── The game's textures upscaled ahead of playing ──────────────
# xr_textures(<game target> <source>...): <target>-textures.exe beside the game, with
# upscale.bin, the network it runs. The source knows where the textures are in the game's
# files (the toolkit's tools/texture_upscale/prebuild.h). The launcher runs it. A release
# has the network in source/realesrgan (tools/release.py makes it); without the file there
# is no program, and the launcher has no Textures tab.
set(XR_UPSCALE_NETWORK "${XR_GAME_ROOT}/../deps/realesrgan/upscale.bin" CACHE FILEPATH
    "The network for <game>-textures.exe (the toolkit's tools/texture_upscale/weights.py)")
function(xr_textures target)
    if(NOT WIN32 OR NOT EXISTS "${XR_UPSCALE_NETWORK}")
        message(STATUS "No ${XR_UPSCALE_NETWORK}: ${target}-textures is not built")
        return()
    endif()
    set(VULKAN_HEADERS "${XR_VULKAN_INCLUDE_DIR}" CACHE PATH "Vulkan's headers" FORCE)
    add_subdirectory("${XBOXRECOMP_DIR}/tools/texture_upscale" "${CMAKE_BINARY_DIR}/texture_upscale")
    add_executable(${target}-textures ${ARGN})
    target_link_libraries(${target}-textures PRIVATE texture_prebuild)
    get_target_property(_bin ${target} RUNTIME_OUTPUT_DIRECTORY)
    set_target_properties(${target}-textures PROPERTIES
        RUNTIME_OUTPUT_DIRECTORY         "${_bin}"
        RUNTIME_OUTPUT_DIRECTORY_RELEASE "${_bin}"
        RUNTIME_OUTPUT_DIRECTORY_DEBUG   "${_bin}")
    add_custom_command(TARGET ${target}-textures POST_BUILD
        COMMAND "${CMAKE_COMMAND}" -E copy_if_different "${XR_UPSCALE_NETWORK}" "${_bin}/upscale.bin"
        VERBATIM)
endfunction()

# ── A windowed program: Windows opens no console for it ────────
# main() stays the entry point; it calls xr_log_open() (src/xr_host.h) first,
# or everything printed is lost. The game's exe: it also gets the title icon.
function(xr_windowed target)
    if(NOT WIN32)
        return()
    endif()
    set_target_properties(${target} PROPERTIES WIN32_EXECUTABLE ON)
    if(MSVC)
        target_link_options(${target} PRIVATE /ENTRY:mainCRTStartup)
    endif()
    _xr_title_icon(${target})
endfunction()

# ── Shared debugging support, defaults and log file (src/xr_*.c) ──
# Compiled into the game, which supplies the toolkit's include directories.
get_filename_component(_xr_common "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
set(XR_DEBUG_SOURCES "${_xr_common}/src/xr_defaults.c" "${_xr_common}/src/xr_mods.c"
    "${_xr_common}/src/xr_ready.c")
if(WIN32)
    list(APPEND XR_DEBUG_SOURCES "${_xr_common}/src/xr_debug.c" "${_xr_common}/src/xr_host.c")
else()
    list(APPEND XR_DEBUG_SOURCES "${_xr_common}/src/xr_posix.c")
endif()

# The game's mods (config/mods.ini, docs/mods.md) as a table in C. Without the
# file the table is empty and no Python is needed.
set(_xr_mods_ini "${CMAKE_SOURCE_DIR}/config/mods.ini")
set(_xr_mods_c "${CMAKE_BINARY_DIR}/xr_mods_table.c")
# A glob, so a build notices the file appearing or going and runs CMake again.
file(GLOB _xr_mods_found CONFIGURE_DEPENDS "${_xr_mods_ini}")
if(_xr_mods_found)
    find_package(Python3 REQUIRED COMPONENTS Interpreter)
    add_custom_command(OUTPUT "${_xr_mods_c}"
        COMMAND "${Python3_EXECUTABLE}" -I "${_xr_common}/tools/mods.py" "${_xr_mods_ini}" "${_xr_mods_c}"
        DEPENDS "${_xr_mods_ini}" "${_xr_common}/tools/mods.py"
        COMMENT "config/mods.ini")
else()
    set(_xr_mods_empty "/* No config/mods.ini: no mods. */\n#include \"xr_mods.h\"\nconst XrMod xr_mod_table[1] = { { 0 } };\nconst int xr_mod_count = 0;\n")
    if(EXISTS "${_xr_mods_c}")
        file(READ "${_xr_mods_c}" _xr_mods_old)
    endif()
    if(NOT _xr_mods_old STREQUAL _xr_mods_empty)
        file(WRITE "${_xr_mods_c}" "${_xr_mods_empty}")
    endif()
endif()
list(APPEND XR_DEBUG_SOURCES "${_xr_mods_c}")
set(XR_DEBUG_INCLUDE_DIR "${_xr_common}/src")
if(NOT WIN32)                       # a <windows.h> out of the toolkit's own
    list(APPEND XR_DEBUG_INCLUDE_DIR "${_xr_common}/src/posix")
endif()
