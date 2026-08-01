FILE(GLOB_RECURSE app_sources ${CMAKE_SOURCE_DIR}/RadioV01/*.*)
list(FILTER app_sources EXCLUDE REGEX "UsbMicEspressifPoc\\.cpp$")
list(FILTER app_sources EXCLUDE REGEX "UsbDictationPoc\\.cpp$")

idf_component_register(
  SRCS ${app_sources}
  INCLUDE_DIRS "."
  REQUIRES espressif__usb_device_uac
)

if(TARGET generate_proto_sources)
  add_dependencies(${COMPONENT_LIB} generate_proto_sources)
endif()

target_compile_options(${COMPONENT_LIB} PRIVATE -fexceptions)
