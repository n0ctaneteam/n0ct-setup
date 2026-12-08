/* Individual N0ctOS settings page. Each Calamares module instance supplies its own page ID. */

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "qrc:/n0ctos" as N0ctUI

N0ctUI.PageShell {
    id: page
    title: config.pageTitle
    subtitle: config.pageSubtitle
    iconText: config.pageIcon
    // The shared shell owns page actions, status, errors and progress.
    progressVisible: config.applying || !config.ready
    progressText: config.statusMessage
    statusVisible: true
    errorText: config.errorMessage
    actionVisible: config.pageId === "environments" || config.pageId === "power"
        || config.pageId === "sessions" || config.pageId === "swap"
    actionBusy: config.applying
    actionText: {
        if (config.applying) return "Applying…"
        if (config.pageId === "environments")
            return config.environmentPendingCount > 0 ? "Apply changes" : "Applied"
        if (config.pageId === "power")
            return config.powerHasChanges ? "Apply power settings" : "Power settings applied"
        if (config.pageId === "sessions")
            return config.sessionHasChanges ? "Apply changes" : "Applied"
        if (config.pageId === "swap")
            return config.mode === "install"
                ? (config.zramHasChanges ? "Queue for install" : "Queued for install")
                : (config.zramHasChanges ? "Apply changes" : "Applied")
        return "Apply"
    }
    actionStatus: {
        if (config.pageId === "environments")
            return config.environmentPendingCount > 0 ? "Unapplied changes" : "Up to date"
        if (config.pageId === "power") {
            if ((config.powerCapabilities.conflicts || []).length > 0)
                return "Conflicting power manager detected"
            return config.powerHasChanges ? "Unapplied changes" : "Up to date"
        }
        if (config.pageId === "sessions")
            return config.sessionHasChanges ? "Unapplied changes" : "Up to date"
        if (config.pageId === "swap")
            return config.zramHasChanges ? "Unapplied changes" : "Up to date"
        return config.statusMessage
    }
    actionEnabled: config.ready && !config.applying && (
        (config.pageId === "environments" && config.environmentPendingCount > 0)
        || (config.pageId === "power" && config.powerHasChanges
            && (config.powerCapabilities.conflicts || []).length === 0)
        || (config.pageId === "sessions" && config.sessionHasChanges)
        || (config.pageId === "swap" && config.zramHasChanges)
    )
    onApplyRequested: {
        if (config.pageId === "environments")
            config.applyEnvironmentChanges()
        else if (config.pageId === "power")
            config.applyPowerChanges()
        else if (config.pageId === "sessions")
            config.applySessionChanges()
        else if (config.pageId === "swap")
            config.confirmAndApplyZramChanges()
    }

    property string environmentCategory: "all"
    property string advancedTab: "services"
    property string serviceSearchText: ""
    property string softwareSearchText: ""
    property string pendingServiceUnit: ""
    property string pendingServiceAction: ""
    property int serviceDetailTabIndex: 0
    // Keep independent card expansion state across backend model refreshes.
    property var expandedEnvironmentProfileIds: []

    function softwareMatchesCategory(profile) {
        var id = String(profile.id || "")
        if (environmentCategory === "all") return true
        if (environmentCategory === "gaming") return id === "gaming.core"
        if (environmentCategory === "minecraft") return id === "gaming.minecraft"
        if (environmentCategory === "development") return id === "development.core"
        if (environmentCategory === "languages")
            return id.indexOf("development.") === 0 && id !== "development.core"
        return profile.category === "professional" || profile.category === "other"
    }

    function softwareItemMatches(item, query) {
        var haystack = (item.label + " " + item.description + " "
            + (item.warning || "") + " " + item.id).toLocaleLowerCase()
        return haystack.indexOf(query) >= 0
    }

    function visibleEnvironmentProfiles() {
        var profiles = config.environmentProfiles || []
        var query = softwareSearchText.trim().toLocaleLowerCase()
        var result = []
        for (var i = 0; i < profiles.length; ++i) {
            var profile = profiles[i]
            if (!softwareMatchesCategory(profile))
                continue
            if (!query) {
                result.push(profile)
                continue
            }
            var profileText = (profile.id + " " + profile.label + " " + profile.description)
                .toLocaleLowerCase()
            var matches = profileText.indexOf(query) >= 0
            var groups = profile.groups || []
            for (var g = 0; !matches && g < groups.length; ++g) {
                var group = groups[g]
                if (String(group.label || "").toLocaleLowerCase().indexOf(query) >= 0) {
                    matches = true
                    break
                }
                var items = group.items || []
                for (var c = 0; c < items.length; ++c) {
                    if (softwareItemMatches(items[c], query)) {
                        matches = true
                        break
                    }
                }
            }
            if (matches)
                result.push(profile)
        }
        return result
    }

    function visibleSoftwareItems(items, profileInfo, groupInfo) {
        var query = softwareSearchText.trim().toLocaleLowerCase()
        if (!query)
            return items
        var profileText = (profileInfo.label + " " + profileInfo.description).toLocaleLowerCase()
        var groupText = String(groupInfo.label || "").toLocaleLowerCase()
        if (profileText.indexOf(query) >= 0 || groupText.indexOf(query) >= 0)
            return items
        var result = []
        for (var i = 0; i < items.length; ++i) {
            if (softwareItemMatches(items[i], query))
                result.push(items[i])
        }
        return result
    }


    function environmentCategoryLabel(category) {
        if (category === "gaming") return "Gaming"
        if (category === "development") return "Development"
        if (category === "professional") return "Professional"
        return "Other"
    }

    function environmentCategoryHasPending(category) {
        var profiles = config.environmentProfiles || []
        for (var i = 0; i < profiles.length; ++i) {
            if ((category === "all" || profiles[i].category === category)
                    && profiles[i].hasChanges)
                return true
        }
        return false
    }


    function visibleServices() {
        var source = config.services || []
        var query = serviceSearchText.trim().toLocaleLowerCase()
        if (!query)
            return source
        var result = []
        for (var i = 0; i < source.length; ++i) {
            var service = source[i]
            var searchText = [
                service.unit, service.name, service.description, service.unit_file_state,
                service.active_state, service.sub_state, service.fragment_path
            ].join(" ").toLocaleLowerCase()
            if (searchText.indexOf(query) >= 0)
                result.push(service)
        }
        return result
    }

    function serviceUnitIsEnabled(service) {
        var state = String(service.unit_file_state || "").toLowerCase()
        return ["enabled", "enabled-runtime", "linked", "linked-runtime"].indexOf(state) >= 0
    }

    function serviceCanToggle(service) {
        var state = String(service.unit_file_state || "").toLowerCase()
        return ["enabled", "enabled-runtime", "linked", "linked-runtime",
                "disabled", "disabled-runtime"].indexOf(state) >= 0
    }

    function requestServiceAction(unit, action) {
        pendingServiceUnit = unit
        pendingServiceAction = action
        serviceActionConfirm.open()
    }

    function confirmServiceAction() {
        if (!pendingServiceUnit || !pendingServiceAction)
            return
        config.applyServiceAction(pendingServiceUnit, pendingServiceAction)
        pendingServiceAction = ""
        pendingServiceUnit = ""
    }

    function zramAlgorithmOptions() {
        var result = ["auto"]
        var supported = config.zramInventory.supported_algorithms || []
        for (var i = 0; i < supported.length; ++i) {
            if (result.indexOf(supported[i]) < 0)
                result.push(supported[i])
        }
        var selected = config.zramSettings.compression_algorithm || "auto"
        if (selected !== "auto" && result.indexOf(selected) < 0)
            result.push(selected)
        return result
    }

    function sessionOptions(domainId) {
        var domains = config.domains || []
        for (var i = 0; i < domains.length; ++i) {
            if (domains[i].id === domainId)
                return domains[i].options || []
        }
        return []
    }

    function sessionGreeterChoices() {
        return [{ id: "", label: "Do not configure a default" }].concat(
            config.availableGreeters || [])
    }

    function sessionOptionStatus(option) {
        if (option.installed && !option.selected)
            return "WILL REMOVE"
        if (!option.installed && option.selected)
            return "WILL INSTALL"
        return option.installed ? "INSTALLED" : "AVAILABLE"
    }

    ScrollView {
        id: advancedScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "advanced"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: advancedScroll.availableWidth
            spacing: 14

            TabBar {
                id: advancedTabs
                Layout.fillWidth: true
                currentIndex: 0
                onCurrentIndexChanged: {
                    if (currentIndex === 0) page.advancedTab = "services"
                    else if (currentIndex === 1) page.advancedTab = "kernels"
                    else if (currentIndex === 2) page.advancedTab = "security"
                    else page.advancedTab = "other"
                }
                TabButton { text: "Services" }
                TabButton { text: "Kernels" }
                TabButton { text: "Security" }
                TabButton { text: "Other" }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: page.advancedTab === "services"
                spacing: 10

                TextField {
                    Layout.fillWidth: true
                    placeholderText: "Search services by name, unit or state…"
                    text: page.serviceSearchText
                    onTextChanged: page.serviceSearchText = text
                    selectByMouse: true
                }

                Label {
                    Layout.fillWidth: true
                    visible: config.mode !== "modify"
                    text: "Service management is available after N0ctOS is installed and booted. The installer session's services are left untouched."
                    color: page.mutedColor
                    wrapMode: Text.WordWrap
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: config.mode === "modify"
                    Label {
                        Layout.fillWidth: true
                        text: (config.services || []).length + " service units"
                        color: page.mutedColor
                        font.pixelSize: 11
                    }
                    Button {
                        text: "Refresh"
                        enabled: !config.serviceActionRunning
                        onClicked: config.loadServices()
                    }
                }

                GridLayout {
                    Layout.fillWidth: true
                    visible: config.mode === "modify"
                    columns: Math.max(1, Math.floor(advancedScroll.availableWidth / 360))
                    columnSpacing: 10
                    rowSpacing: 10

                    Repeater {
                        model: page.visibleServices()
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 148
                            radius: 12
                            color: "#171B2B"
                            border.width: 1
                            border.color: modelData.is_failed ? page.primaryColor : page.borderColor

                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 11
                                spacing: 7

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 8
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        spacing: 2
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.name
                                            color: page.textColor
                                            font.pixelSize: 13
                                            font.weight: Font.DemiBold
                                            elide: Text.ElideRight
                                        }
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.unit
                                            color: page.mutedColor
                                            font.pixelSize: 10
                                            elide: Text.ElideMiddle
                                        }
                                    }
                                    Label {
                                        text: modelData.is_failed ? "FAILED"
                                            : (modelData.is_running ? "RUNNING" : (modelData.active_state || "UNKNOWN").toUpperCase())
                                        color: modelData.is_failed ? page.primaryColor
                                            : (modelData.is_running ? page.accentColor : page.mutedColor)
                                        font.pixelSize: 9
                                        font.weight: Font.Bold
                                    }
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: (modelData.unit_file_state || "unknown").toUpperCase()
                                        + "  ·  " + (modelData.sub_state || "unknown")
                                        + (Number(modelData.main_pid || 0) > 0 ? "  ·  PID " + modelData.main_pid : "")
                                    color: page.mutedColor
                                    font.pixelSize: 9
                                    elide: Text.ElideRight
                                }

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.fragment_path || "No on-disk unit file (generated or transient)"
                                    color: page.mutedColor
                                    font.pixelSize: 9
                                    elide: Text.ElideMiddle
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Item { Layout.fillWidth: true }
                                    Button {
                                        visible: page.serviceCanToggle(modelData)
                                        text: page.serviceUnitIsEnabled(modelData) ? "Disable" : "Enable"
                                        enabled: !config.serviceActionRunning
                                        onClicked: page.requestServiceAction(
                                            modelData.unit,
                                            page.serviceUnitIsEnabled(modelData) ? "disable" : "enable")
                                    }
                                    Button {
                                        text: "Details"
                                        enabled: !config.serviceActionRunning
                                        onClicked: {
                                            config.inspectService(modelData.unit)
                                            page.serviceDetailTabIndex = 0
                                            serviceDetailsDialog.open()
                                        }
                                    }
                                }
                            }
                        }
                    }
                }

                Label {
                    Layout.fillWidth: true
                    visible: config.mode === "modify" && page.visibleServices().length === 0
                    text: (config.services || []).length === 0
                        ? "No service units were returned by systemd."
                        : "No services match this search."
                    color: page.mutedColor
                    horizontalAlignment: Text.AlignHCenter
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: page.advancedTab === "kernels"
                implicitHeight: kernelLayout.implicitHeight + 32
                radius: 14
                color: page.surfaceColor
                border.width: 1
                border.color: page.secondaryColor

                ColumnLayout {
                    id: kernelLayout
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Label {
                            Layout.fillWidth: true
                            text: "Kernel profiles"
                            color: page.textColor
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                        }

                        Label {
                            text: "ADVANCED"
                            color: page.primaryColor
                            font.pixelSize: 10
                            font.weight: Font.Bold
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: config.mode === "modify"
                            ? "Installed kernels are preserved by default. Select a supported profile to request an addition or removal."
                            : "Linux Zen is the fresh-install default. You can choose other supported kernel profiles."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: config.kernels

                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 54
                            radius: 10
                            color: "#191E31"
                            border.width: 1
                            border.color: "#34304D"

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                spacing: 12

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2

                                    Label {
                                        text: modelData.label
                                        color: page.textColor
                                        font.weight: Font.DemiBold
                                    }
                                    Label {
                                        text: modelData.package
                                        color: page.mutedColor
                                        font.pixelSize: 11
                                    }
                                }

                                Label {
                                    visible: modelData.running
                                    text: "RUNNING"
                                    color: page.accentColor
                                    font.pixelSize: 10
                                    font.weight: Font.Bold
                                }

                                CheckBox {
                                    text: "Kernel"
                                    checked: modelData.selected
                                    onToggled: config.setKernelSelected(modelData.id, checked)
                                }

                                CheckBox {
                                    text: "Headers"
                                    checked: modelData.headersSelected
                                    enabled: modelData.selected
                                    onToggled: config.setKernelHeaders(modelData.id, checked)
                                }
                            }
                        }
                    }

                    Repeater {
                        model: config.customKernels

                        delegate: Label {
                            Layout.fillWidth: true
                            text: "Preserved custom kernel: " + modelData
                            color: page.accentColor
                            wrapMode: Text.WordWrap
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "Kernel selection is saved as setup intent. Package installation and removal will be enabled when N0ctOS supplies reviewed kernel patch mappings."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Repeater {
                model: config.domains

                delegate: Rectangle {
                    property var domainInfo: modelData
                    visible: domainInfo.advanced
                        && ((page.advancedTab === "security" && domainInfo.id === "security")
                            || (page.advancedTab === "other"
                                && domainInfo.id !== "security"
                                && domainInfo.id !== "services"))
                    Layout.fillWidth: true
                    implicitHeight: domainLayout.implicitHeight + 32
                    radius: 14
                    color: page.surfaceColor
                    border.width: 1
                    border.color: page.borderColor

                    ColumnLayout {
                        id: domainLayout
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 9

                        Label {
                            Layout.fillWidth: true
                            text: domainInfo.label
                            color: page.textColor
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: domainInfo.description.length > 0
                            text: domainInfo.description
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                        }

                        Repeater {
                            model: domainInfo.options

                            delegate: CheckBox {
                                Layout.fillWidth: true
                                text: modelData.label
                                checked: modelData.selected
                                onToggled: config.setOptionSelected(domainInfo.id, modelData.id, checked)
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: domainInfo.options.length === 0
                            text: "To be added — N0ctOS must publish reviewed options and their n0ct-patch mappings before this category can make system changes."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }

        }
    }


    function driverIcon(kind) {
        if (kind === "cpu") return "▦"
        if (kind === "gpu") return "◈"
        if (kind === "display") return "▣"
        if (kind === "audio") return "♫"
        if (kind === "network") return "⌁"
        if (kind === "bluetooth") return "ᛒ"
        return "◇"
    }

    function driverOptionIndex(options, selectedId, recommendedId) {
        var wanted = selectedId || recommendedId
        if (!wanted)
            return -1
        for (var i = 0; i < options.length; ++i) {
            if (options[i].id === wanted)
                return i
        }
        return -1
    }

    function requestDriverChange(card, profileId) {
        config.confirmDriverChoice(card.id, profileId)
    }

    GridView {
        id: driversGrid
        anchors.fill: parent
        clip: true
        visible: config.pageId === "drivers"
        cellWidth: width / Math.max(1, Math.floor(width / 360))
        cellHeight: 314
        model: config.hardwareCards
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }

        delegate: Rectangle {
            width: driversGrid.cellWidth - 12
            height: driversGrid.cellHeight - 8
            radius: 14
            color: "#171B2B"
            border.width: 1
            border.color: page.borderColor

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 11
                spacing: 6

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Rectangle {
                        Layout.preferredWidth: 44
                        Layout.preferredHeight: 44
                        radius: 10
                        color: "#211D34"
                        border.width: 1
                        border.color: "#51416B"
                        Label {
                            anchors.centerIn: parent
                            text: page.driverIcon(modelData.icon)
                            color: page.accentColor
                            font.pixelSize: 23
                            font.weight: Font.DemiBold
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3
                        Label {
                            Layout.fillWidth: true
                            text: modelData.label
                            color: page.mutedColor
                            font.pixelSize: 11
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            text: modelData.vendor
                            color: page.textColor
                            font.pixelSize: 15
                            font.weight: Font.Bold
                            elide: Text.ElideRight
                        }
                        Label {
                            Layout.fillWidth: true
                            text: modelData.product
                            color: page.mutedColor
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    color: page.borderColor
                }

                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        text: "DRIVER STATUS"
                        color: page.mutedColor
                        font.pixelSize: 9
                        font.weight: Font.Bold
                    }
                    Item { Layout.fillWidth: true }
                    Label {
                        text: modelData.issue ? "ISSUE" : (modelData.updatesAvailable ? "UPDATE AVAILABLE" : "OK")
                        color: modelData.issue ? page.primaryColor
                            : (modelData.updatesAvailable ? page.accentColor : page.accentColor)
                        font.pixelSize: 9
                        font.weight: Font.Bold
                    }
                }

                Label {
                    Layout.fillWidth: true
                    text: modelData.state
                    color: modelData.issue ? page.primaryColor : page.textColor
                    font.pixelSize: 12
                    font.weight: Font.DemiBold
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                }
                Label {
                    Layout.fillWidth: true
                    text: modelData.issueText || "No hardware issue reported."
                    color: modelData.issue ? page.primaryColor : page.mutedColor
                    font.pixelSize: 10
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                }

                Label {
                    Layout.fillWidth: true
                    text: "DRIVER PACKAGE"
                    color: page.mutedColor
                    font.pixelSize: 9
                    font.weight: Font.Bold
                }
                Label {
                    Layout.fillWidth: true
                    text: modelData.packageLabel
                    color: page.accentColor
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                    maximumLineCount: 2
                    elide: Text.ElideRight
                }

                Label {
                    Layout.fillWidth: true
                    visible: modelData.canChoose && driverChoice.currentIndex < 0
                    text: "Choose a compatible driver"
                    color: page.mutedColor
                    font.pixelSize: 10
                }

                ComboBox {
                    id: driverChoice
                    Layout.fillWidth: true
                    visible: modelData.canChoose
                    model: modelData.options || []
                    textRole: "label"
                    valueRole: "id"
                    currentIndex: page.driverOptionIndex(
                        modelData.options || [],
                        modelData.selectedId || "",
                        modelData.recommendedId || "")
                    enabled: modelData.canChoose && (modelData.options || []).length > 1
                        && !config.applying
                }

                Item { Layout.fillHeight: true }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 6
                    Button {
                        Layout.fillWidth: true
                        text: modelData.updatesAvailable ? "Update" : "Up to date"
                        visible: config.mode === "modify"
                        enabled: modelData.updatesAvailable && modelData.canUpdate && config.ready
                        onClicked: config.updateDriver(modelData.id)
                    }
                    Button {
                        Layout.fillWidth: true
                        text: "Disable"
                        visible: modelData.canDisable && config.mode === "modify"
                        enabled: config.ready
                        onClicked: page.requestDriverChange(modelData, "disabled")
                    }
                    Button {
                        Layout.fillWidth: true
                        text: "Choose"
                        visible: modelData.canChoose
                        enabled: config.ready && !config.applying
                            && (!modelData.canChoose || driverChoice.currentIndex >= 0)
                        highlighted: true
                        onClicked: {
                            var wanted = driverChoice.currentValue || modelData.recommendedId || ""
                            if (wanted.length > 0)
                                page.requestDriverChange(modelData, wanted)
                        }
                    }
                }
            }
        }

        Label {
            anchors.centerIn: parent
            visible: config.ready && config.hardwareCards.length === 0
            text: "No supported hardware devices were detected."
            color: page.mutedColor
        }
    }

    // ---------------------------------------------------------------------
    // Updates — catalogue-backed automatic update policies
    // ---------------------------------------------------------------------
    ScrollView {
        id: updatesScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "updates"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: updatesScroll.availableWidth
            spacing: 14


            Repeater {
                model: config.domains

                delegate: Rectangle {
                    property var domainInfo: modelData
                    visible: domainInfo.id === "automatic_updates"
                    Layout.fillWidth: true
                    implicitHeight: updatePolicyLayout.implicitHeight + 32
                    radius: 14
                    color: page.surfaceColor
                    border.width: 1
                    border.color: page.secondaryColor

                    ColumnLayout {
                        id: updatePolicyLayout
                        anchors.fill: parent
                        anchors.margins: 16
                        spacing: 10

                        Label {
                            Layout.fillWidth: true
                            text: domainInfo.label
                            color: page.textColor
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            visible: domainInfo.description.length > 0
                            text: domainInfo.description
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            font.pixelSize: 11
                        }

                        ButtonGroup { id: updatePolicyGroup }

                        Repeater {
                            model: domainInfo.options

                            delegate: RadioButton {
                                Layout.fillWidth: true
                                text: modelData.label
                                checked: config.optionSelected(domainInfo.id, modelData.id)
                                ButtonGroup.group: updatePolicyGroup
                                onToggled: if (checked) config.setOptionSelected(domainInfo.id, modelData.id, true)

                                ToolTip.visible: hovered && modelData.description.length > 0
                                ToolTip.text: modelData.description
                                ToolTip.delay: 500
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: domainInfo.options.length === 0
                            text: "No reviewed update policies are published yet. N0ctOS has not configured an automatic update timer or background service, so this page will not enable an unreviewed updater."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            font.pixelSize: 12
                        }
                    }
                }
            }

        }
    }

    // ---------------------------------------------------------------------
    // ---------------------------------------------------------------------
    // Environments — composable desired-state profiles
    // ---------------------------------------------------------------------
    ScrollView {
        id: environmentsScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "environments"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: environmentsScroll.availableWidth
            spacing: 14


            TextField {
                Layout.fillWidth: true
                placeholderText: "Search software, runtimes, tools and components…"
                text: page.softwareSearchText
                onTextChanged: page.softwareSearchText = text
                selectByMouse: true
            }

            TabBar {
                id: environmentTabs
                Layout.fillWidth: true
                currentIndex: 0
                onCurrentIndexChanged: {
                    if (currentIndex === 0) page.environmentCategory = "all"
                    else if (currentIndex === 1) page.environmentCategory = "gaming"
                    else if (currentIndex === 2) page.environmentCategory = "minecraft"
                    else if (currentIndex === 3) page.environmentCategory = "development"
                    else if (currentIndex === 4) page.environmentCategory = "languages"
                    else page.environmentCategory = "other"
                }
                TabButton { text: "All" }
                TabButton { text: "Gaming" }
                TabButton { text: "Minecraft" }
                TabButton { text: "Development" }
                TabButton { text: "Languages" }
                TabButton { text: "Other" }
            }

            Repeater {
                model: page.visibleEnvironmentProfiles()

                delegate: ColumnLayout {
                    id: environmentProfileEntry
                    property var profileInfo: modelData
                    Layout.fillWidth: true
                    spacing: 8

                    Label {
                        visible: page.environmentCategory === "all"
                            && (index === 0
                                || page.visibleEnvironmentProfiles()[index - 1].category
                                    !== environmentProfileEntry.profileInfo.category)
                        Layout.fillWidth: true
                        text: page.environmentCategoryLabel(environmentProfileEntry.profileInfo.category)
                        color: page.textColor
                        font.pixelSize: 22
                        font.weight: Font.DemiBold
                        topPadding: 12
                        bottomPadding: 2
                    }

                    Rectangle {
                    id: environmentCard
                    property var profileInfo: environmentProfileEntry.profileInfo
                    // Expansion is keyed per profile so delegates can be safely rebuilt.
                    property string profileKey: String(profileInfo.id || (profileInfo.category + "-" + profileInfo.label))
                    property bool isExpanded: page.expandedEnvironmentProfileIds.indexOf(profileKey) >= 0

                    Layout.fillWidth: true
                    clip: true
                    implicitHeight: environmentCardLayout.implicitHeight + 28
                    radius: 14
                    color: page.surfaceColor
                    border.width: environmentCard.isExpanded ? 2 : 1
                    border.color: environmentCard.isExpanded ? page.secondaryColor : page.borderColor

                    ColumnLayout {
                        id: environmentCardLayout
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.top: parent.top
                        anchors.margins: 14
                        spacing: 10

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 10

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                Label {
                                    Layout.fillWidth: true
                                    text: profileInfo.label
                                    color: page.textColor
                                    font.pixelSize: 16
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: profileInfo.description
                                    color: page.mutedColor
                                    font.pixelSize: 10
                                    wrapMode: Text.WordWrap
                                    maximumLineCount: environmentCard.isExpanded ? 5 : 2
                                    elide: Text.ElideRight
                                }
                            }

                            Label {
                                visible: !environmentCard.isExpanded && profileInfo.hasChanges
                                text: "⚠"
                                color: page.primaryColor
                                font.pixelSize: 17
                            }

                            Label {
                                visible: environmentCard.isExpanded && profileInfo.hasChanges
                                text: "CHANGES"
                                color: page.primaryColor
                                font.pixelSize: 9
                                font.weight: Font.Bold
                            }

                            Label {
                                visible: !environmentCard.isExpanded && profileInfo.selectedCount > 0
                                text: profileInfo.selectedCount + " selected"
                                color: page.accentColor
                                font.pixelSize: 10
                            }

                            ToolButton {
                                text: environmentCard.isExpanded ? "⌃" : "⌄"
                                onClicked: {
                                    var expandedProfiles = page.expandedEnvironmentProfileIds.slice(0)
                                    var expandedIndex = expandedProfiles.indexOf(environmentCard.profileKey)
                                    if (expandedIndex >= 0)
                                        expandedProfiles.splice(expandedIndex, 1)
                                    else
                                        expandedProfiles.push(environmentCard.profileKey)
                                    page.expandedEnvironmentProfileIds = expandedProfiles
                                }
                            }
                        }

                        Label {
                            visible: !environmentCard.isExpanded
                            Layout.fillWidth: true
                            text: profileInfo.selectedCount + " selected  ·  "
                                  + profileInfo.installedCount + " installed"
                            color: page.mutedColor
                            font.pixelSize: 10
                        }

                        Rectangle {
                            Layout.fillWidth: true
                            height: 1
                            color: page.borderColor
                        }

                        ColumnLayout {
                            visible: environmentCard.isExpanded
                            Layout.fillWidth: true
                            Layout.minimumHeight: 0
                            Layout.preferredHeight: environmentCard.isExpanded ? implicitHeight : 0
                            Layout.maximumHeight: environmentCard.isExpanded ? 1000000 : 0
                            spacing: 14

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8

                                Rectangle {
                                    Layout.fillWidth: true
                                    radius: 9
                                    color: "#191E31"
                                    implicitHeight: 54
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 9
                                        spacing: 1
                                        Label {
                                            text: profileInfo.selectedCount
                                            color: page.textColor
                                            font.pixelSize: 17
                                            font.weight: Font.DemiBold
                                        }
                                        Label {
                                            text: "Selected"
                                            color: page.mutedColor
                                            font.pixelSize: 9
                                        }
                                    }
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    radius: 9
                                    color: "#191E31"
                                    implicitHeight: 54
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 9
                                        spacing: 1
                                        Label {
                                            text: profileInfo.installedCount
                                            color: page.textColor
                                            font.pixelSize: 17
                                            font.weight: Font.DemiBold
                                        }
                                        Label {
                                            text: "Installed"
                                            color: page.mutedColor
                                            font.pixelSize: 9
                                        }
                                    }
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    radius: 9
                                    color: "#191E31"
                                    implicitHeight: 54
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 9
                                        spacing: 1
                                        Label {
                                            text: profileInfo.pendingCount
                                            color: profileInfo.pendingCount > 0 ? page.primaryColor : page.textColor
                                            font.pixelSize: 17
                                            font.weight: Font.DemiBold
                                        }
                                        Label {
                                            text: "Pending"
                                            color: page.mutedColor
                                            font.pixelSize: 9
                                        }
                                    }
                                }
                            }

                            Repeater {
                                model: profileInfo.groups

                                delegate: ColumnLayout {
                                    property var groupInfo: modelData
                                    Layout.fillWidth: true
                                    spacing: 8

                                    Label {
                                        Layout.fillWidth: true
                                        text: groupInfo.label
                                        color: page.accentColor
                                        font.pixelSize: 13
                                        font.weight: Font.DemiBold
                                    }

                                    Repeater {
                                        model: page.visibleSoftwareItems(groupInfo.items, profileInfo, groupInfo)

                                        delegate: ColumnLayout {
                                            property var componentInfo: modelData
                                            Layout.fillWidth: true
                                            spacing: 5

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: 10

                                                CheckBox {
                                                    checked: componentInfo.effectiveSelected
                                                    enabled: !componentInfo.locked && config.ready
                                                    onToggled: config.setEnvironmentComponentSelected(
                                                        profileInfo.id, componentInfo.id, checked)
                                                }

                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 2
                                                    Label {
                                                        Layout.fillWidth: true
                                                        text: componentInfo.label
                                                        color: page.textColor
                                                        font.pixelSize: 12
                                                        font.weight: Font.DemiBold
                                                        wrapMode: Text.WordWrap
                                                    }
                                                    Label {
                                                        Layout.fillWidth: true
                                                        text: componentInfo.description
                                                        color: page.mutedColor
                                                        font.pixelSize: 10
                                                        wrapMode: Text.WordWrap
                                                    }
                                                }

                                                ColumnLayout {
                                                    Layout.alignment: Qt.AlignVCenter
                                                    spacing: 3
                                                    Label {
                                                        Layout.alignment: Qt.AlignRight
                                                        text: componentInfo.state
                                                        color: componentInfo.locked
                                                            ? page.accentColor
                                                            : (componentInfo.pending ? page.primaryColor : page.mutedColor)
                                                        font.pixelSize: 9
                                                        horizontalAlignment: Text.AlignRight
                                                    }
                                                    Label {
                                                        Layout.alignment: Qt.AlignRight
                                                        visible: componentInfo.recommended
                                                        text: "RECOMMENDED"
                                                        color: page.accentColor
                                                        font.pixelSize: 8
                                                        font.weight: Font.Bold
                                                    }
                                                }
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                visible: componentInfo.hasConflict
                                                text: "⚠ Conflicts with: " + componentInfo.conflictText
                                                color: page.primaryColor
                                                font.pixelSize: 9
                                                leftPadding: 32
                                                wrapMode: Text.WordWrap
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                visible: componentInfo.ownerText.length > 0
                                                text: componentInfo.locked
                                                    ? "Owned by: " + componentInfo.ownerText
                                                    : "Also used by: " + componentInfo.ownerText
                                                color: page.accentColor
                                                font.pixelSize: 9
                                                leftPadding: 32
                                                wrapMode: Text.WordWrap
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                text: "Applied through the N0ctOS patch runner"
                                                color: page.mutedColor
                                                font.pixelSize: 9
                                                leftPadding: 32
                                                wrapMode: Text.WordWrap
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                visible: componentInfo.warning.length > 0
                                                text: "⚠ " + componentInfo.warning
                                                color: page.primaryColor
                                                font.pixelSize: 9
                                                leftPadding: 32
                                                wrapMode: Text.WordWrap
                                            }

                                            Rectangle {
                                                Layout.fillWidth: true
                                                height: 1
                                                color: page.borderColor
                                                opacity: 0.55
                                            }
                                        }
                                    }
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 7
                                visible: profileInfo.systemChanges.length > 0

                                Label {
                                    text: "System changes"
                                    color: page.textColor
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                }

                                Repeater {
                                    model: profileInfo.systemChanges
                                    delegate: Label {
                                        Layout.fillWidth: true
                                        text: "• " + modelData
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                visible: profileInfo.settings.length > 0

                                Label {
                                    text: "Configurable settings"
                                    color: page.textColor
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                }

                                Repeater {
                                    model: profileInfo.settings

                                    delegate: ColumnLayout {
                                        property var settingInfo: modelData
                                        Layout.fillWidth: true
                                        spacing: 4

                                        CheckBox {
                                            visible: settingInfo.type === "boolean"
                                            Layout.fillWidth: true
                                            text: settingInfo.label
                                            checked: settingInfo.currentValue
                                            onToggled: config.setEnvironmentSetting(
                                                profileInfo.id, settingInfo.id, checked)
                                        }

                                        RowLayout {
                                            visible: settingInfo.type === "choice"
                                            Layout.fillWidth: true
                                            Label {
                                                Layout.fillWidth: true
                                                text: settingInfo.label
                                                color: page.textColor
                                                font.pixelSize: 11
                                                wrapMode: Text.WordWrap
                                            }
                                            ComboBox {
                                                Layout.preferredWidth: 170
                                                model: settingInfo.options
                                                textRole: "label"
                                                valueRole: "id"
                                                currentIndex: {
                                                    var index = 0
                                                    for (var i = 0; i < settingInfo.options.length; ++i) {
                                                        if (settingInfo.options[i].id === settingInfo.currentValue) {
                                                            index = i
                                                            break
                                                        }
                                                    }
                                                    return index
                                                }
                                                onActivated: config.setEnvironmentSetting(
                                                    profileInfo.id, settingInfo.id, currentValue)
                                            }
                                        }

                                        Label {
                                            Layout.fillWidth: true
                                            visible: settingInfo.description.length > 0
                                            text: settingInfo.description
                                            color: page.mutedColor
                                            font.pixelSize: 9
                                            leftPadding: 28
                                            wrapMode: Text.WordWrap
                                        }
                                    }
                                }
                            }
                        }
                    }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: page.visibleEnvironmentProfiles().length === 0
                text: "No profiles are published in this category yet."
                color: page.mutedColor
                font.pixelSize: 12
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
            }

        }
    }

    // ---------------------------------------------------------------------
    // Power — live battery inventory, CPU profiles and firmware charge caps
    // ---------------------------------------------------------------------
    ScrollView {
        id: powerScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "power"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: powerScroll.availableWidth
            spacing: 16


            ColumnLayout {
                Layout.fillWidth: true
                spacing: 4
                Label {
                    text: "Connected batteries"
                    color: page.textColor
                    font.pixelSize: 19
                    font.weight: Font.DemiBold
                }
                Label {
                    Layout.fillWidth: true
                    text: "Live charge levels from your laptop, battery accessories and connected devices."
                    color: page.mutedColor
                    font.pixelSize: 11
                    wrapMode: Text.WordWrap
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: Math.max(1, Math.floor(powerScroll.availableWidth / 285))
                columnSpacing: 10
                rowSpacing: 10

                Repeater {
                    model: config.powerBatteries
                    delegate: Rectangle {
                        Layout.fillWidth: true
                        Layout.minimumWidth: 220
                        Layout.preferredWidth: 285
                        implicitHeight: batteryCard.implicitHeight + 26
                        radius: 13
                        color: "#171B2B"
                        border.width: 1
                        border.color: page.borderColor

                        ColumnLayout {
                            id: batteryCard
                            anchors.fill: parent
                            anchors.margins: 13
                            spacing: 7

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.name
                                    color: page.textColor
                                    font.pixelSize: 13
                                    font.weight: Font.DemiBold
                                    wrapMode: Text.WordWrap
                                }
                                Label {
                                    text: modelData.internal ? "INTERNAL" : "CONNECTED"
                                    color: modelData.internal ? page.accentColor : page.secondaryColor
                                    font.pixelSize: 8
                                    font.weight: Font.Bold
                                }
                            }

                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.percentage === null || modelData.percentage === undefined
                                        ? "Charge unavailable" : modelData.percentage + "%"
                                    color: page.textColor
                                    font.pixelSize: 22
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    text: modelData.status || "Unknown"
                                    color: page.mutedColor
                                    font.pixelSize: 10
                                }
                            }

                            ProgressBar {
                                Layout.fillWidth: true
                                from: 0
                                to: 100
                                value: modelData.percentage === null || modelData.percentage === undefined
                                    ? 0 : modelData.percentage
                                visible: modelData.percentage !== null && modelData.percentage !== undefined
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: modelData.time_to_empty.length > 0 || modelData.time_to_full.length > 0
                                text: modelData.status === "charging"
                                    ? "Full in " + modelData.time_to_full
                                    : (modelData.time_to_empty.length > 0
                                        ? "Remaining " + modelData.time_to_empty : "")
                                color: page.mutedColor
                                font.pixelSize: 10
                            }

                            Label {
                                Layout.fillWidth: true
                                text: modelData.technology || modelData.native_path || modelData.id
                                color: page.mutedColor
                                font.pixelSize: 9
                                elide: Text.ElideRight
                            }

                            Label {
                                Layout.fillWidth: true
                                visible: modelData.threshold_supported
                                text: "Firmware charge limits: " + modelData.startThreshold + "–" + modelData.endThreshold + "%"
                                color: page.accentColor
                                font.pixelSize: 9
                            }
                        }
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                visible: config.powerBatteries.length === 0
                text: "No battery devices were reported by the kernel or UPower."
                color: page.mutedColor
                wrapMode: Text.WordWrap
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: profilesLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: profilesLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Power profiles"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Choose how the system balances performance, responsiveness and battery life."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: Math.max(1, Math.floor(powerScroll.availableWidth / 245))
                        columnSpacing: 8
                        rowSpacing: 8
                        Repeater {
                            model: config.powerCapabilities.profiles || []
                            delegate: Button {
                                Layout.fillWidth: true
                                text: modelData === "power-saver" ? "Power saver"
                                    : (modelData === "performance" ? "Performance" : "Balanced")
                                checkable: true
                                checked: config.powerSettings.profile === modelData
                                enabled: config.powerCapabilities.profile_control_available && !config.applying
                                highlighted: checked
                                onClicked: config.setPowerProfile(modelData)
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: !config.powerCapabilities.profile_control_available
                        text: (config.powerCapabilities.conflicts || []).length > 0
                            ? "Another power manager is active: "
                                + config.powerCapabilities.conflicts.join(", ")
                                + ". Disable it before applying N0ctOS power profiles."
                            : "No supported CPU power-profile controller was detected."
                        color: page.primaryColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 10
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "Controller: " + (config.powerCapabilities.controller || "unavailable")
                        color: page.mutedColor
                        font.pixelSize: 9
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: cpuLayout.implicitHeight + 28
                visible: config.powerCapabilities.controller === "sysfs"
                    && config.powerCapabilities.cpu && config.powerCapabilities.cpu.available
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: powerCpuLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "CPU controls"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Manual controls are available because no desktop power-profile daemon owns the CPU policies."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Governor"
                            color: page.textColor
                            font.pixelSize: 11
                        }
                        ComboBox {
                            Layout.preferredWidth: 190
                            model: config.powerCapabilities.cpu.governors || []
                            currentIndex: {
                                var chosen = config.powerSettings.cpu ? config.powerSettings.cpu.governor : ""
                                var index = model.indexOf(chosen)
                                if (index < 0 && config.powerCapabilities.cpu.policies.length > 0)
                                    index = model.indexOf(config.powerCapabilities.cpu.policies[0].governor)
                                return Math.max(0, index)
                            }
                            onActivated: config.setPowerCpuGovernor(currentText)
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Energy preference"
                            color: page.textColor
                            font.pixelSize: 11
                        }
                        ComboBox {
                            Layout.preferredWidth: 190
                            model: config.powerCapabilities.cpu.epp_values || []
                            currentIndex: {
                                var chosen = config.powerSettings.cpu ? config.powerSettings.cpu.epp : ""
                                var index = model.indexOf(chosen)
                                if (index < 0 && config.powerCapabilities.cpu.policies.length > 0)
                                    index = model.indexOf(config.powerCapabilities.cpu.policies[0].epp)
                                return Math.max(0, index)
                            }
                            onActivated: config.setPowerCpuEpp(currentText)
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                Layout.fillWidth: true
                                text: "Maximum CPU frequency"
                                color: page.textColor
                                font.pixelSize: 11
                            }
                            Label {
                                text: (config.powerSettings.cpu && config.powerSettings.cpu.max_performance
                                    ? config.powerSettings.cpu.max_performance : 100) + "%"
                                color: page.accentColor
                                font.pixelSize: 11
                            }
                        }
                        Slider {
                            Layout.fillWidth: true
                            from: 20
                            to: 100
                            stepSize: 5
                            value: config.powerSettings.cpu && config.powerSettings.cpu.max_performance
                                ? config.powerSettings.cpu.max_performance : 100
                            onMoved: config.setPowerMaxPerformance(Math.round(value))
                        }
                        Label {
                            text: "Limits the maximum frequency as a percentage of the hardware-reported maximum."
                            color: page.mutedColor
                            font.pixelSize: 9
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.powerConservationBatteries.length > 0
                implicitHeight: conservationLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: conservationLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Battery conservation mode"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Use the laptop firmware's built-in battery preservation mode. The charge cap is fixed by your model's firmware; this is not an adjustable percentage range."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: config.powerConservationBatteries
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            spacing: 12

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 2
                                Label {
                                    text: modelData.name
                                    color: page.textColor
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    text: modelData.conservation_control === "conservation_mode"
                                        ? "Lenovo Conservation Mode"
                                        : "Firmware Long Life mode"
                                    color: page.mutedColor
                                    font.pixelSize: 9
                                }
                            }

                            Switch {
                                checked: modelData.conservationEnabled
                                enabled: !config.applying
                                    && (config.powerCapabilities.conflicts || []).length === 0
                                onToggled: config.setPowerConservationMode(modelData.id, checked)
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: chargeLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: chargeLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 12

                    Label {
                        text: "Laptop battery charge range"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Set firmware start and stop thresholds. For a 20–90% range, the laptop charges when it reaches 20% and stops at 90%; the embedded controller handles this automatically."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: config.powerThresholdBatteries
                        delegate: ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.name + " (" + modelData.id + ")"
                                    color: page.textColor
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    text: Math.round(batteryRange.first.value)
                                        + "–" + Math.round(batteryRange.second.value) + "%"
                                    color: page.accentColor
                                    font.pixelSize: 11
                                    font.weight: Font.DemiBold
                                }
                            }
                            RangeSlider {
                                id: batteryRange
                                Layout.fillWidth: true
                                from: 0
                                to: 100
                                stepSize: 5
                                first.value: modelData.startThreshold
                                second.value: modelData.endThreshold
                                enabled: !config.applying
                                    && (config.powerCapabilities.conflicts || []).length === 0
                                first.onMoved: config.setPowerBatteryRange(
                                    modelData.id, Math.round(first.value), Math.round(second.value))
                                second.onMoved: config.setPowerBatteryRange(
                                    modelData.id, Math.round(first.value), Math.round(second.value))
                            }
                            Label {
                                Layout.fillWidth: true
                                text: "These thresholds are written directly to the battery firmware interface exposed by the kernel."
                                color: page.mutedColor
                                font.pixelSize: 9
                                wrapMode: Text.WordWrap
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                height: 1
                                color: page.borderColor
                                opacity: 0.55
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.powerBatteries.length > 0
                            && config.powerThresholdBatteries.length === 0
                            && config.powerConservationBatteries.length === 0
                        text: "Your detected battery does not expose writable charge thresholds or a firmware conservation-mode switch. Battery status is still shown, but no safe charge cap can be applied through this kernel/firmware interface."
                        color: page.primaryColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }

        }
    }

    // ---------------------------------------------------------------------
    // Memory & Swap — ZRAM configuration and live swap inventory
    // ---------------------------------------------------------------------
    ScrollView {
        id: swapScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "swap"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: swapScroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: zramEnableLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: zramEnableLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Compressed-memory swap"
                            color: page.textColor
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                        }
                        Switch {
                            checked: config.zramEnabled
                            enabled: config.ready && !config.applying
                            onToggled: config.setZramEnabled(checked)
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "ZRAM creates a compressed block device in RAM and uses it as swap. It can improve memory headroom without creating a disk swap file."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        visible: config.mode === "install"
                        Layout.fillWidth: true
                        text: "Enabled by default for fresh N0ctOS installations. Turn it off here to opt out."
                        color: page.accentColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.zramEnabled
                implicitHeight: presetLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: presetLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Configuration preset"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Start with a sensible preset. Custom exposes the sizing and compression controls."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    ButtonGroup { id: zramPresetGroup }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 16
                        rowSpacing: 5

                        RadioButton {
                            Layout.fillWidth: true
                            text: "Recommended"
                            checked: config.zramSettings.preset === "recommended"
                            ButtonGroup.group: zramPresetGroup
                            onToggled: if (checked) config.setZramPreset("recommended")
                        }
                        RadioButton {
                            Layout.fillWidth: true
                            text: "Low CPU"
                            enabled: page.zramAlgorithmOptions().indexOf("lz4") >= 0
                            checked: config.zramSettings.preset === "low_cpu"
                            ButtonGroup.group: zramPresetGroup
                            onToggled: if (checked) config.setZramPreset("low_cpu")
                        }
                        RadioButton {
                            Layout.fillWidth: true
                            text: "More compression"
                            enabled: page.zramAlgorithmOptions().indexOf("zstd") >= 0
                            checked: config.zramSettings.preset === "more_compression"
                            ButtonGroup.group: zramPresetGroup
                            onToggled: if (checked) config.setZramPreset("more_compression")
                        }
                        RadioButton {
                            Layout.fillWidth: true
                            text: "Custom"
                            checked: config.zramSettings.preset === "custom"
                            ButtonGroup.group: zramPresetGroup
                            onToggled: if (checked) config.setZramPreset("custom")
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.zramSettings.preset === "recommended"
                        text: "Automatic size: 50% of RAM, capped at 4 GiB. Compression algorithm is left to the kernel."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: config.zramSettings.preset === "low_cpu"
                        text: "Uses LZ4 compression to prioritise speed and lower CPU overhead."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: config.zramSettings.preset === "more_compression"
                        text: "Uses ZSTD compression to prioritise a stronger compression ratio."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        visible: config.zramSettings.preset === "custom"
                        spacing: 8

                        Label {
                            text: "ZRAM capacity"
                            color: page.textColor
                            font.weight: Font.DemiBold
                        }
                        ComboBox {
                            Layout.fillWidth: true
                            model: ["auto", "percent", "fixed"]
                            currentIndex: config.zramSettings.size_mode === "percent" ? 1
                                : (config.zramSettings.size_mode === "fixed" ? 2 : 0)
                            onActivated: config.setZramCustomSize(
                                currentText,
                                Number(config.zramSettings.size_percent || 50),
                                Number(config.zramSettings.size_mib || 4096))
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            visible: config.zramSettings.size_mode === "percent"
                            Label {
                                Layout.fillWidth: true
                                text: "RAM percentage"
                                color: page.mutedColor
                            }
                            Label {
                                text: Number(config.zramSettings.size_percent || 50) + "%"
                                color: page.accentColor
                            }
                        }
                        Slider {
                            Layout.fillWidth: true
                            visible: config.zramSettings.size_mode === "percent"
                            from: 10
                            to: 100
                            stepSize: 5
                            value: Number(config.zramSettings.size_percent || 50)
                            onMoved: config.setZramCustomSize(
                                "percent", Math.round(value), Number(config.zramSettings.size_mib || 4096))
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            visible: config.zramSettings.size_mode === "fixed"
                            Label {
                                Layout.fillWidth: true
                                text: "Fixed capacity (MiB)"
                                color: page.mutedColor
                            }
                            SpinBox {
                                from: 256
                                to: 65536
                                stepSize: 256
                                editable: true
                                value: Number(config.zramSettings.size_mib || 4096)
                                onValueModified: config.setZramCustomSize(
                                    "fixed", Number(config.zramSettings.size_percent || 50), value)
                            }
                        }

                        Label {
                            text: "Compression algorithm"
                            color: page.textColor
                            font.weight: Font.DemiBold
                        }
                        ComboBox {
                            Layout.fillWidth: true
                            model: page.zramAlgorithmOptions()
                            currentIndex: Math.max(0, model.indexOf(
                                config.zramSettings.compression_algorithm || "auto"))
                            onActivated: config.setZramAlgorithm(currentText)
                        }
                        Label {
                            Layout.fillWidth: true
                            text: "Automatic preserves the kernel default. Explicit algorithms must be supported by the installed kernel."
                            color: page.mutedColor
                            font.pixelSize: 9
                            wrapMode: Text.WordWrap
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                Layout.fillWidth: true
                                text: "Swap priority"
                                color: page.textColor
                            }
                            SpinBox {
                                from: -1
                                to: 32767
                                value: config.zramSettings.swap_priority !== undefined
                                    ? Number(config.zramSettings.swap_priority) : 100
                                editable: true
                                onValueModified: config.setZramSwapPriority(value)
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: zramStatsLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: zramStatsLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 9

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Live memory statistics"
                            color: page.textColor
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Button {
                            text: "Refresh"
                            enabled: config.ready && !config.applying
                            onClicked: config.refreshZramInventory()
                        }
                    }

                    Repeater {
                        model: config.zramInventory.devices || []
                        delegate: GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 18
                            rowSpacing: 5

                            Label { text: modelData.path; color: page.accentColor; font.weight: Font.DemiBold }
                            Label { text: modelData.algorithm + " · " + (modelData.active_swap ? "Active" : "Inactive"); color: page.mutedColor }
                            Label { text: "Virtual capacity"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: Math.round(modelData.capacity_mib) + " MiB"; color: page.textColor }
                            Label { text: "Original data"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: Math.round(modelData.original_mib) + " MiB"; color: page.textColor }
                            Label { text: "Compressed data"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: Math.round(modelData.compressed_mib) + " MiB"; color: page.textColor }
                            Label { text: "Physical memory used"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: Math.round(modelData.physical_mib) + " MiB"; color: page.textColor }
                            Label { text: "Memory saved"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: Math.round(modelData.saved_mib) + " MiB"; color: page.accentColor }
                            Label { text: "Compression ratio"; color: page.mutedColor; font.pixelSize: 10 }
                            Label { text: modelData.compression_ratio + "×"; color: page.textColor }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: (config.zramInventory.devices || []).length === 0
                        text: config.zramEnabled
                            ? "No active ZRAM device was found. The generator configuration will be applied during the next boot, or immediately when safe."
                            : "ZRAM is disabled. Existing disk swap devices are left untouched."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.zramInventory.zswap_enabled === true
                        text: "ZSWAP is enabled as well. N0ctOS will not disable it automatically."
                        color: page.primaryColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: swapDevicesLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: swapDevicesLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 8

                    Label {
                        text: "Other swap devices"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                    Repeater {
                        model: (config.zramInventory.swap_devices || []).filter(function(item) { return !item.zram })
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            Label {
                                Layout.fillWidth: true
                                text: modelData.path
                                color: page.textColor
                            }
                            Label {
                                text: Math.round(modelData.used_mib) + " / " + Math.round(modelData.size_mib) + " MiB"
                                color: page.mutedColor
                                font.pixelSize: 10
                            }
                            Label {
                                text: "Priority " + modelData.priority
                                color: page.mutedColor
                                font.pixelSize: 9
                            }
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: (config.zramInventory.swap_devices || []).filter(function(item) { return !item.zram }).length === 0
                        text: "No persistent disk swap device is currently detected. Disk swap configuration is not changed by this page."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "ZRAM is volatile and cannot store hibernation images. Keep suitable persistent disk swap when hibernation is required."
                        color: page.primaryColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }

    Timer {
        interval: 7000
        repeat: true
        running: config.pageId === "swap" && config.mode === "modify" && config.ready
        onTriggered: config.refreshZramInventory()
    }

    // ---------------------------------------------------------------------
    // Sessions — window managers, desktop environments and login greeters
    // ---------------------------------------------------------------------
    ScrollView {
        id: sessionsScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "sessions"
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
            width: 10
            implicitWidth: 10
            contentItem: Rectangle {
                implicitWidth: 4
                radius: width / 2
                color: "#7770C8"
                opacity: parent.active ? 0.85 : 0.45
            }
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: sessionsScroll.availableWidth
            spacing: 14


            Rectangle {
                Layout.fillWidth: true
                implicitHeight: wmLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: wmLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 9

                    Label {
                        text: "Window managers"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Window managers and Wayland compositors can coexist. Select the sessions you want available at login."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: page.sessionOptions("window_managers")
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: wmOptionLayout.implicitHeight + 20
                            radius: 10
                            color: "#191E31"
                            border.width: 1
                            border.color: page.borderColor

                            RowLayout {
                                id: wmOptionLayout
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Label {
                                        text: modelData.label
                                        color: page.textColor
                                        font.weight: Font.DemiBold
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.description
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                        wrapMode: Text.WordWrap
                                    }
                                }
                                Label {
                                    text: page.sessionOptionStatus(modelData)
                                    color: modelData.installed && !modelData.selected
                                        ? page.primaryColor
                                        : (modelData.selected ? page.accentColor : page.mutedColor)
                                    font.pixelSize: 9
                                    font.weight: Font.Bold
                                }
                                CheckBox {
                                    checked: modelData.selected
                                    enabled: config.ready && !config.applying
                                    onToggled: config.setOptionSelected("window_managers", modelData.id, checked)
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: deLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: deLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 9

                    Label {
                        text: "Desktop environments"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Install one or both desktop environments. Greeters are not bundled here, so you can choose your login manager separately."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: Math.max(1, Math.floor(sessionsScroll.availableWidth / 330))
                        columnSpacing: 9
                        rowSpacing: 9

                        Repeater {
                            model: page.sessionOptions("desktop_environments")
                            delegate: Rectangle {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 250
                                implicitHeight: deOptionLayout.implicitHeight + 22
                                radius: 10
                                color: "#191E31"
                                border.width: 1
                                border.color: page.borderColor

                                ColumnLayout {
                                    id: deOptionLayout
                                    anchors.fill: parent
                                    anchors.margins: 11
                                    spacing: 5

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label {
                                            Layout.fillWidth: true
                                            text: modelData.label
                                            color: page.textColor
                                            font.weight: Font.DemiBold
                                        }
                                        Label {
                                            text: page.sessionOptionStatus(modelData)
                                            color: modelData.installed && !modelData.selected
                                                ? page.primaryColor
                                                : (modelData.selected ? page.accentColor : page.mutedColor)
                                            font.pixelSize: 8
                                            font.weight: Font.Bold
                                        }
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.description
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                        wrapMode: Text.WordWrap
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Item { Layout.fillWidth: true }
                                        CheckBox {
                                            text: modelData.selected ? "Selected" : "Install"
                                            checked: modelData.selected
                                            enabled: config.ready && !config.applying
                                            onToggled: config.setOptionSelected("desktop_environments", modelData.id, checked)
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: greeterLayout.implicitHeight + 28
                radius: 13
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: greeterLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 9

                    Label {
                        text: "Login greeters"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Install multiple greeters if needed. Only the greeter chosen below will be configured as the system default."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: page.sessionOptions("greeters")
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: greeterOptionLayout.implicitHeight + 20
                            radius: 10
                            color: "#191E31"
                            border.width: 1
                            border.color: page.borderColor

                            RowLayout {
                                id: greeterOptionLayout
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Label {
                                        text: modelData.label
                                        color: page.textColor
                                        font.weight: Font.DemiBold
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.description
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                        wrapMode: Text.WordWrap
                                    }
                                }
                                Label {
                                    text: page.sessionOptionStatus(modelData)
                                    color: modelData.installed && !modelData.selected
                                        ? page.primaryColor
                                        : (modelData.selected ? page.accentColor : page.mutedColor)
                                    font.pixelSize: 9
                                    font.weight: Font.Bold
                                }
                                CheckBox {
                                    checked: modelData.selected
                                    enabled: config.ready && !config.applying
                                    onToggled: config.setOptionSelected("greeters", modelData.id, checked)
                                }
                            }
                        }
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        height: 1
                        color: page.borderColor
                        opacity: 0.6
                    }

                    Label {
                        text: "Default login greeter"
                        color: page.textColor
                        font.weight: Font.DemiBold
                    }
                    ComboBox {
                        Layout.fillWidth: true
                        model: page.sessionGreeterChoices()
                        textRole: "label"
                        valueRole: "id"
                        enabled: config.ready && !config.applying
                        currentIndex: {
                            var choices = page.sessionGreeterChoices()
                            for (var i = 0; i < choices.length; ++i) {
                                if (choices[i].id === config.defaultGreeter)
                                    return i
                            }
                            return 0
                        }
                        onActivated: config.setDefaultGreeter(currentValue)
                    }
                    Label {
                        Layout.fillWidth: true
                        text: config.mode === "install"
                            ? "The selector lists greeters selected above for installation."
                            : "The selector lists installed greeters and any new greeters selected above. Changing the default updates systemd's display-manager alias; it does not restart your current session."
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }

        }
    }

    Dialog {
        id: serviceDetailsDialog
        modal: true
        focus: true
        title: config.selectedService.unit || "Service details"
        width: Math.max(320, Math.min(page.width - 28, 940))
        height: Math.max(240, Math.min(page.height - 36, 760))
        anchors.centerIn: Overlay.overlay
        standardButtons: Dialog.Close
        padding: 14
        background: Rectangle {
            radius: 14
            color: "#171B2B"
            border.width: 1
            border.color: page.borderColor
        }

        contentItem: ColumnLayout {
            spacing: 10

            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    Layout.fillWidth: true
                    text: config.selectedService.name || config.selectedService.description || "System service"
                    color: page.textColor
                    font.pixelSize: 16
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Label {
                    text: (config.selectedService.active_state || "unknown").toUpperCase()
                    color: config.selectedService.is_failed ? page.primaryColor
                        : (config.selectedService.is_running ? page.accentColor : page.mutedColor)
                    font.pixelSize: 9
                    font.weight: Font.Bold
                }
            }

            Label {
                Layout.fillWidth: true
                visible: config.serviceDetailLoading
                text: "Reading unit properties, unit file and recent journal entries…"
                color: page.mutedColor
                font.pixelSize: 11
            }

            Label {
                Layout.fillWidth: true
                visible: !!config.selectedService.error
                text: config.selectedService.error || ""
                color: page.primaryColor
                wrapMode: Text.WordWrap
            }

            TabBar {
                id: serviceDetailsTabs
                Layout.fillWidth: true
                currentIndex: page.serviceDetailTabIndex
                onCurrentIndexChanged: page.serviceDetailTabIndex = currentIndex
                TabButton { text: "Overview" }
                TabButton { text: "Properties" }
                TabButton { text: "Unit file" }
                TabButton { text: "Journal" }
            }

            StackLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                currentIndex: serviceDetailsTabs.currentIndex

                ScrollView {
                    clip: true
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    ColumnLayout {
                        width: parent.width
                        spacing: 10

                        Label {
                            Layout.fillWidth: true
                            text: config.selectedService.description || "No unit description was provided."
                            color: page.textColor
                            wrapMode: Text.WordWrap
                        }

                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 12
                            rowSpacing: 7
                            Label { text: "Unit"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.unit || "—"; color: page.textColor; elide: Text.ElideMiddle }
                            Label { text: "Load state"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.load_state || "—"; color: page.textColor }
                            Label { text: "Active state"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: (config.selectedService.active_state || "—") + " / " + (config.selectedService.sub_state || "—"); color: page.textColor }
                            Label { text: "Unit file state"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.unit_file_state || "—"; color: page.textColor }
                            Label { text: "Fragment path"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.fragment_path || "—"; color: page.textColor; wrapMode: Text.WrapAnywhere }
                            Label { text: "Drop-ins"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.drop_in_paths || "—"; color: page.textColor; wrapMode: Text.WrapAnywhere }
                            Label { text: "Main PID"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.main_pid || "0"; color: page.textColor }
                            Label { text: "Result"; color: page.mutedColor }
                            Label { Layout.fillWidth: true; text: config.selectedService.result || "—"; color: page.textColor }
                        }
                    }
                }

                ScrollView {
                    clip: true
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    ColumnLayout {
                        width: parent.width
                        spacing: 5
                        Repeater {
                            model: Object.keys(config.selectedService.properties || {}).sort()
                            delegate: Rectangle {
                                Layout.fillWidth: true
                                implicitHeight: propertyRow.implicitHeight + 12
                                radius: 7
                                color: "#1D2233"
                                border.width: 1
                                border.color: "#30364B"
                                RowLayout {
                                    id: propertyRow
                                    anchors.fill: parent
                                    anchors.margins: 6
                                    spacing: 8
                                    Label {
                                        Layout.preferredWidth: 180
                                        text: modelData
                                        color: page.accentColor
                                        font.pixelSize: 10
                                        elide: Text.ElideRight
                                    }
                                    TextField {
                                        Layout.fillWidth: true
                                        text: String((config.selectedService.properties || {})[modelData] || "")
                                        readOnly: true
                                        selectByMouse: true
                                        font.pixelSize: 10
                                    }
                                }
                            }
                        }
                    }
                }

                ScrollView {
                    clip: true
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    TextArea {
                        width: parent.width
                        text: config.selectedService.unit_file || "Unit file contents are unavailable."
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.NoWrap
                        font.family: "monospace"
                        font.pixelSize: 10
                        color: page.textColor
                    }
                }

                ScrollView {
                    clip: true
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }
                    TextArea {
                        width: parent.width
                        text: config.selectedService.journal || "No journal output is available."
                        readOnly: true
                        selectByMouse: true
                        wrapMode: TextEdit.Wrap
                        font.family: "monospace"
                        font.pixelSize: 10
                        color: page.textColor
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 6
                Button {
                    visible: page.serviceCanToggle(config.selectedService)
                    text: page.serviceUnitIsEnabled(config.selectedService) ? "Disable" : "Enable"
                    enabled: !config.serviceActionRunning && !config.serviceDetailLoading
                    onClicked: page.requestServiceAction(
                        config.selectedService.unit,
                        page.serviceUnitIsEnabled(config.selectedService) ? "disable" : "enable")
                }
                Item { Layout.fillWidth: true }
                Button {
                    text: config.selectedService.active_state === "active" ? "Stop" : "Start"
                    enabled: !config.serviceActionRunning && !config.serviceDetailLoading
                        && config.selectedService.load_state === "loaded"
                    onClicked: page.requestServiceAction(
                        config.selectedService.unit,
                        config.selectedService.active_state === "active" ? "stop" : "start")
                }
                Button {
                    text: "Restart"
                    visible: config.selectedService.active_state === "active"
                    enabled: !config.serviceActionRunning && !config.serviceDetailLoading
                    onClicked: page.requestServiceAction(config.selectedService.unit, "restart")
                }
            }
        }
    }

    Dialog {
        id: serviceActionConfirm
        modal: true
        title: "Confirm service action"
        width: Math.max(320, Math.min(page.width - 44, 480))
        anchors.centerIn: Overlay.overlay
        standardButtons: Dialog.Yes | Dialog.Cancel
        background: Rectangle {
            radius: 12
            color: "#171B2B"
            border.width: 1
            border.color: page.borderColor
        }
        contentItem: Label {
            width: parent ? parent.width : 420
            text: page.pendingServiceAction === "disable"
                ? "Disable " + page.pendingServiceUnit + " so it no longer starts automatically? This does not stop a currently running service."
                : (page.pendingServiceAction === "enable"
                    ? "Enable " + page.pendingServiceUnit + " so it starts automatically at boot?"
                    : (page.pendingServiceAction.length > 0
                        ? page.pendingServiceAction.charAt(0).toUpperCase()
                            + page.pendingServiceAction.slice(1) + " " + page.pendingServiceUnit + "?"
                        : "Confirm this service action?"))
            color: page.textColor
            wrapMode: Text.WordWrap
        }
        onAccepted: page.confirmServiceAction()
        onRejected: {
            page.pendingServiceAction = ""
            page.pendingServiceUnit = ""
        }
    }

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - 40, 520)
        spacing: 12
        visible: config.pageId !== "advanced"
            && config.pageId !== "drivers"
            && config.pageId !== "updates"
            && config.pageId !== "environments"
            && config.pageId !== "power"
            && config.pageId !== "sessions"
            && config.pageId !== "swap"

        Label {
            Layout.fillWidth: true
            text: "This page is next in the build queue"
            color: page.textColor
            font.pixelSize: 21
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
        }

        Label {
            Layout.fillWidth: true
            text: "Its controls are intentionally unavailable until their backend behaviour and package mappings are ready."
            color: page.mutedColor
            font.pixelSize: 13
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
