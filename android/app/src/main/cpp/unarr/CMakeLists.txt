cmake_minimum_required(VERSION 3.22)
project(unarr VERSION 1.2.1 LANGUAGES C)
include(FetchContent)

set(source_url "https://codeload.github.com/selmf/unarr/tar.gz/refs/tags/v1.2.1")
if(DEFINED ENV{READER_UNARR_TARBALL})
    set(source_url "$ENV{READER_UNARR_TARBALL}")
endif()
FetchContent_Declare(unarr_src URL "${source_url}"
    URL_HASH SHA256=9ec3c570ec5abee14d6c64a0c04ea55345b87e9bc8db6f1025bcc74357c974ac)
FetchContent_GetProperties(unarr_src)
if(NOT unarr_src_POPULATED)
    FetchContent_Populate(unarr_src)
endif()

# Only the RAR reader, its stream helpers and the PPMd decoder are needed.
configure_file("${unarr_src_SOURCE_DIR}/unarr.h.in" unarr.h @ONLY)
set(rar_sources common/conv.c common/crc32.c common/stream.c common/unarr.c
    rar/filter-rar.c rar/huffman-rar.c rar/parse-rar.c rar/rar.c rar/rarvm.c
    rar/uncompress-rar.c lzmasdk/Ppmd7.c lzmasdk/Ppmd7aDec.c)
list(TRANSFORM rar_sources PREPEND "${unarr_src_SOURCE_DIR}/")
add_library(reader_unarr SHARED ${rar_sources})
target_compile_features(reader_unarr PRIVATE c_std_99)
target_compile_definitions(reader_unarr PRIVATE UNARR_IS_SHARED_LIBRARY UNARR_EXPORT_SYMBOLS)
target_include_directories(reader_unarr PRIVATE "${CMAKE_CURRENT_BINARY_DIR}")
set_target_properties(reader_unarr PROPERTIES C_VISIBILITY_PRESET hidden)
if(NOT ANDROID)
    set_target_properties(reader_unarr PROPERTIES OUTPUT_NAME unarr)
    install(TARGETS reader_unarr LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
endif()
