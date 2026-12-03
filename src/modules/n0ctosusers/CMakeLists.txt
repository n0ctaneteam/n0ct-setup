# N0ctOS account preference selector.
if(NOT WITH_QML)
    calamares_skip_module("n0ctosusers (QML is not supported in this build)")
    return()
endif()

find_package(${qtname} ${QT_VERSION} CONFIG REQUIRED Core)

calamares_add_plugin(n0ctosusers
    TYPE viewmodule
    EXPORT_MACRO PLUGINDLLEXPORT_PRO
    SOURCES
        N0ctOSUsersViewStep.cpp
    RESOURCES
        n0ctosusers.qrc
    LINK_PRIVATE_LIBRARIES
        calamaresui
        ${qtname}::Core
    SHARED_LIB
)
