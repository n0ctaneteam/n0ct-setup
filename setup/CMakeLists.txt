# N0ct Setup engine (Python backend installed with the standalone N0ct Setup application).
install(
    PROGRAMS "${CMAKE_CURRENT_SOURCE_DIR}/n0ct-setup"
    DESTINATION "${CMAKE_INSTALL_BINDIR}"
)
install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/n0ct_setup"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/n0ct-setup/python"
    FILES_MATCHING PATTERN "*.py"
)
install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/schemas"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/n0ct-setup"
    FILES_MATCHING PATTERN "*.json"
)
install(
    PROGRAMS "${CMAKE_CURRENT_SOURCE_DIR}/../packaging/arch/n0ct-setup-ui"
    DESTINATION "${CMAKE_INSTALL_BINDIR}"
)
if(BUILD_TESTING)
    find_package(Python3 COMPONENTS Interpreter REQUIRED)
    add_test(
        NAME n0ct-setup-tests
        COMMAND "${Python3_EXECUTABLE}" -m unittest discover
                -s "${CMAKE_CURRENT_SOURCE_DIR}/tests" -v
    )
    set_tests_properties(
        n0ct-setup-tests
        PROPERTIES ENVIRONMENT "PYTHONPATH=${CMAKE_CURRENT_SOURCE_DIR}"
    )
endif()

install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/patches/"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/N0ctOS/patches"
    FILES_MATCHING PATTERN "*.yaml"
)

install(
    FILES "${CMAKE_CURRENT_SOURCE_DIR}/../packaging/systemd/n0ct-power-restore.service"
    DESTINATION "${CMAKE_INSTALL_LIBDIR}/systemd/system"
)
