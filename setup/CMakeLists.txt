# N0ctOS setup engine (Python, installed alongside Calamares).
install(
    PROGRAMS "${CMAKE_CURRENT_SOURCE_DIR}/n0ct-setup"
    DESTINATION "${CMAKE_INSTALL_BINDIR}"
)
install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/n0ct_setup"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/N0ctOS/setup/python"
    FILES_MATCHING PATTERN "*.py"
)
install(
    DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/schemas"
    DESTINATION "${CMAKE_INSTALL_DATADIR}/N0ctOS/setup"
    FILES_MATCHING PATTERN "*.json"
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
