# Shared N0ctOS system settings page for fresh install and Modify.
if(NOT WITH_QML)
    calamares_skip_module("n0ctossettings (QML is not supported in this build)")
    return()
endif()

find_package(${qtname} ${QT_VERSION} CONFIG REQUIRED Core)

calamares_add_plugin(n0ctossettings
    TYPE viewmodule
    EXPORT_MACRO PLUGINDLLEXPORT_PRO
    SOURCES
        N0ctOSSettingsViewStep.cpp
    RESOURCES
        n0ctossettings.qrc
    LINK_PRIVATE_LIBRARIES
        calamaresui
        ${qtname}::Core
    SHARED_LIB
)

# Instantiate the actual page QML in an offscreen Qt engine. Static formatting
# does not catch errors raised while creating controls or the root QQuickItem.
if(BUILD_TESTING AND WITH_QML AND WITH_QT6)
    calamares_add_test(
        n0ctossettings_qml_smoke
        GUI
        SOURCES tests/qml-smoke.cpp
        RESOURCES tests/qml-smoke.qrc
        LIBRARIES ${qtname}::Qml ${qtname}::Quick ${qtname}::QuickControls2
    )
    set_tests_properties(
        n0ctossettings_qml_smoke
        PROPERTIES ENVIRONMENT "QT_QPA_PLATFORM=offscreen"
    )
endif()
