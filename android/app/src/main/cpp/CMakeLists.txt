cmake_minimum_required(VERSION 3.22)
project(reader_cbr C)
include(FetchContent)

# An offline build may provide the release tarball. Verify the same digest either way.
set(archive_url "https://www.libarchive.org/downloads/libarchive-3.8.11.tar.xz")
if(DEFINED ENV{READER_LIBARCHIVE_TARBALL})
    set(archive_url "$ENV{READER_LIBARCHIVE_TARBALL}")
endif()
FetchContent_Declare(reader_libarchive URL "${archive_url}"
    URL_HASH SHA256=a3dc0872b1b39da34dc18ef1b944f0f11ffd37425d70ae04be679279f1cf43d2)
foreach(feature TEST WERROR TAR CPIO CAT UNZIP INSTALL MBEDTLS NETTLE OPENSSL MD LIBB2
        LZ4 LZO LZMA ZSTD BZip2 LIBXML2 BSDXML EXPAT PCREPOSIX PCRE2POSIX ACL XATTR ICONV)
    set(ENABLE_${feature} OFF CACHE BOOL "" FORCE)
endforeach()
set(BUILD_SHARED_LIBS ON CACHE BOOL "" FORCE)
FetchContent_MakeAvailable(reader_libarchive)
set_target_properties(archive PROPERTIES OUTPUT_NAME reader_cbr_archive)
add_subdirectory(unarr)
