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
