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
        else if (config.pageId === "swap") {
            if (config.mode === "modify")
                zramApplyDialog.open()
            else
                config.applyZramChanges(false)
        }
    }

    Dialog {
        id: zramApplyDialog
        modal: true
        title: "Apply ZRAM changes"
        standardButtons: Dialog.NoButton
        anchors.centerIn: Overlay.overlay
        width: 420

        background: Rectangle {
            color: page.surfaceColor
            border.width: 1
            border.color: page.borderColor
            radius: 12
        }

        header: Rectangle {
            implicitHeight: 52
            color: page.surfaceColor
            radius: 12

            Label {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 20
                text: zramApplyDialog.title
                color: page.textColor
                font.pixelSize: 17
                font.weight: Font.DemiBold
                verticalAlignment: Text.AlignVCenter
            }
        }

        contentItem: ColumnLayout {
            spacing: 14
            anchors.margins: 18
            width: 380

            Label {
                Layout.fillWidth: true
                text: "Apply now only attempts setup when no ZRAM block device exists. Any existing device is left untouched, and the new configuration waits for reboot."
                color: page.mutedColor
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                Button {
                    Layout.fillWidth: true
                    text: "Apply now"
                    highlighted: true
                    onClicked: {
                        zramApplyDialog.close()
                        config.applyZramChanges(true)
                    }
                }
                Button {
                    Layout.fillWidth: true
                    text: "After reboot"
                    onClicked: {
                        zramApplyDialog.close()
                        config.applyZramChanges(false)
                    }
                }
            }

            Button {
                Layout.alignment: Qt.AlignRight
                text: "Cancel"
                onClicked: zramApplyDialog.close()
            }
        }
    }

    property string environmentCategory: "all"
    // Keep independent card expansion state across backend model refreshes.
    property var expandedEnvironmentProfileIds: []

    function visibleEnvironmentProfiles() {
        var profiles = config.environmentProfiles || []
        if (environmentCategory === "all")
            return profiles
        var filtered = []
        for (var i = 0; i < profiles.length; ++i) {
            if (profiles[i].category === environmentCategory)
                filtered.push(profiles[i])
        }
        return filtered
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

    function environmentSourceLabel(source) {
        if (source === "pacman")
            return "Arch repository"
        if (source === "aur")
            return "AUR package"
        if (source === "official-upstream")
            return "Official upstream installer"
        if (source === "official-download")
            return "Official vendor download"
        return source || "Catalogue source"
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: advancedScroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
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


    ScrollView {
        id: driversScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "drivers"
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: driversScroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: cpuLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: cpuLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Processor"
                            color: page.textColor
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Label {
                            text: config.hardwareSummary.cpu.confidence === "high" ? "DETECTED" : "PARTIAL"
                            color: config.hardwareSummary.cpu.confidence === "high" ? page.accentColor : page.primaryColor
                            font.pixelSize: 10
                            font.weight: Font.Bold
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: config.hardwareSummary.cpu.brand || "CPU model unavailable"
                        color: page.textColor
                        font.pixelSize: 14
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        Layout.fillWidth: true
                        text: (config.hardwareSummary.cpu.architecture || "Unknown architecture")
                              + "  •  "
                              + (config.hardwareSummary.cpu.logical_cores || "—")
                              + " logical cores"
                        color: page.mutedColor
                        font.pixelSize: 11
                    }

                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: microcodeLayout.implicitHeight + 20
                        radius: 9
                        color: "#1B2032"
                        border.width: 1
                        border.color: page.borderColor
                        RowLayout {
                            id: microcodeLayout
                            anchors.fill: parent
                            anchors.margins: 10
                            Label {
                                Layout.fillWidth: true
                                text: "CPU microcode recommendation"
                                color: page.mutedColor
                                font.pixelSize: 11
                            }
                            Label {
                                text: config.hardwareSummary.microcodeRecommendation.package || "No vendor package detected"
                                color: page.accentColor
                                font.pixelSize: 11
                                font.weight: Font.DemiBold
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: deviceLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: deviceLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 10

                    Label {
                        text: "Detected devices"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.hardwareDevices.length === 0
                        text: "No supported PCI display, network or audio devices were found."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        model: config.hardwareDevices
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: deviceInfo.implicitHeight + 20
                            radius: 9
                            color: "#1B2032"
                            border.width: 1
                            border.color: page.borderColor

                            RowLayout {
                                id: deviceInfo
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 12

                                Rectangle {
                                    Layout.preferredWidth: 34
                                    Layout.preferredHeight: 34
                                    radius: 9
                                    color: "#211D34"
                                    Label {
                                        anchors.centerIn: parent
                                        text: modelData.type === "display" ? "◈"
                                            : modelData.type === "network" ? "⌁" : "♫"
                                        color: page.accentColor
                                        font.pixelSize: 17
                                    }
                                }

                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 2
                                    Label {
                                        text: modelData.vendor + " " + modelData.type
                                        color: page.textColor
                                        font.weight: Font.DemiBold
                                    }
                                    Label {
                                        text: modelData.address + "  •  " + (modelData.driver || "No driver bound")
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                    }
                                }
                                Label {
                                    text: modelData.driver ? "DRIVER BOUND" : "UNBOUND"
                                    color: modelData.driver ? page.accentColor : page.primaryColor
                                    font.pixelSize: 9
                                    font.weight: Font.Bold
                                }
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "Graphics adapters: " + (config.hardwareSummary.summary.display_adapter_count || 0)
                              + "  •  Network adapters: " + (config.hardwareSummary.summary.network_adapter_count || 0)
                              + "  •  Audio controllers: " + (config.hardwareSummary.summary.audio_controller_count || 0)
                        color: page.mutedColor
                        font.pixelSize: 10
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: recommendationsLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: recommendationsLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 10

                    Label {
                        text: "Graphics recommendations"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }

                    Repeater {
                        model: config.hardwareRecommendations
                        delegate: ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 4

                            RowLayout {
                                Layout.fillWidth: true
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.profile
                                    color: page.accentColor
                                    font.weight: Font.DemiBold
                                }
                                Label {
                                    text: modelData.manual_review_required ? "MANUAL REVIEW" : "RECOMMENDED"
                                    color: modelData.manual_review_required ? page.primaryColor : page.accentColor
                                    font.pixelSize: 9
                                    font.weight: Font.Bold
                                }
                            }
                            Label {
                                Layout.fillWidth: true
                                text: modelData.reason
                                color: page.mutedColor
                                wrapMode: Text.WordWrap
                                font.pixelSize: 11
                            }
                            Rectangle {
                                Layout.fillWidth: true
                                height: 1
                                color: page.borderColor
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.hardwareRecommendations.length === 0
                        text: "No graphics-specific recommendation is available for the detected hardware."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: policyLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: policyLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 8

                    Label {
                        text: "Driver selection policy"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }

                    RadioButton {
                        text: "Automatic recommendations"
                        checked: config.hardwareMode === "auto"
                        onToggled: if (checked) config.setHardwareMode("auto")
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Use the detected CPU/GPU vendor to select the reviewed driver profile when N0ctOS driver mappings are available."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 11
                    }

                    RadioButton {
                        text: "Manual review"
                        checked: config.hardwareMode === "manual"
                        onToggled: if (checked) config.setHardwareMode("manual")
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Do not automatically choose vendor driver packages. Review each device and compatible kernel manually."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 11
                    }
                }
            }


            Label {
                Layout.fillWidth: true
                text: "This page detects hardware and records the driver-selection policy. It is written by the final system-settings apply job. Driver installation, removal and update actions remain disabled until N0ctOS ships reviewed n0ct-patch mappings for each supported device and kernel."
                color: page.mutedColor
                font.pixelSize: 10
                wrapMode: Text.WordWrap
            }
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: environmentsScroll.availableWidth
            spacing: 14


            TabBar {
                id: environmentTabs
                Layout.fillWidth: true
                currentIndex: 0
                onCurrentIndexChanged: {
                    if (currentIndex === 0)
                        page.environmentCategory = "all"
                    else if (currentIndex === 1)
                        page.environmentCategory = "gaming"
                    else if (currentIndex === 2)
                        page.environmentCategory = "development"
                    else
                        page.environmentCategory = "professional"
                }

                TabButton {
                    id: allEnvironmentTab
                    text: "All"
                    contentItem: RowLayout {
                        spacing: 5
                        Label {
                            Layout.fillWidth: true
                            text: allEnvironmentTab.text
                            color: allEnvironmentTab.checked ? page.textColor : page.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            font.weight: allEnvironmentTab.checked ? Font.DemiBold : Font.Normal
                        }
                        Label {
                            visible: page.environmentCategoryHasPending("all")
                            text: "⚠"
                            color: page.primaryColor
                            font.pixelSize: 12
                        }
                    }
                }

                TabButton {
                    id: gamingEnvironmentTab
                    text: "Gaming"
                    contentItem: RowLayout {
                        spacing: 5
                        Label {
                            Layout.fillWidth: true
                            text: gamingEnvironmentTab.text
                            color: gamingEnvironmentTab.checked ? page.textColor : page.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            font.weight: gamingEnvironmentTab.checked ? Font.DemiBold : Font.Normal
                        }
                        Label {
                            visible: page.environmentCategoryHasPending("gaming")
                            text: "⚠"
                            color: page.primaryColor
                            font.pixelSize: 12
                        }
                    }
                }

                TabButton {
                    id: developmentEnvironmentTab
                    text: "Development"
                    contentItem: RowLayout {
                        spacing: 5
                        Label {
                            Layout.fillWidth: true
                            text: developmentEnvironmentTab.text
                            color: developmentEnvironmentTab.checked ? page.textColor : page.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            font.weight: developmentEnvironmentTab.checked ? Font.DemiBold : Font.Normal
                        }
                        Label {
                            visible: page.environmentCategoryHasPending("development")
                            text: "⚠"
                            color: page.primaryColor
                            font.pixelSize: 12
                        }
                    }
                }

                TabButton {
                    id: professionalEnvironmentTab
                    text: "Professional"
                    contentItem: RowLayout {
                        spacing: 5
                        Label {
                            Layout.fillWidth: true
                            text: professionalEnvironmentTab.text
                            color: professionalEnvironmentTab.checked ? page.textColor : page.mutedColor
                            horizontalAlignment: Text.AlignHCenter
                            font.weight: professionalEnvironmentTab.checked ? Font.DemiBold : Font.Normal
                        }
                        Label {
                            visible: page.environmentCategoryHasPending("professional")
                            text: "⚠"
                            color: page.primaryColor
                            font.pixelSize: 12
                        }
                    }
                }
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
                                        model: groupInfo.items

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
                                                text: componentInfo.packages.length > 0
                                                    ? "Packages: " + componentInfo.packages.join(", ")
                                                    : "Downloads an installer from the official upstream source"
                                                color: page.mutedColor
                                                font.pixelSize: 9
                                                leftPadding: 32
                                                wrapMode: Text.WordWrap
                                            }

                                            Label {
                                                Layout.fillWidth: true
                                                text: "Source: " + page.environmentSourceLabel(componentInfo.source)
                                                color: page.mutedColor
                                                font.pixelSize: 9
                                                leftPadding: 32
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded
        ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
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
