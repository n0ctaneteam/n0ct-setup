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

    ScrollView {
        id: advancedScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "advanced"
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AlwaysOff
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

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: statusLabel.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: page.secondaryColor

                Label {
                    id: statusLabel
                    anchors.fill: parent
                    anchors.margins: 14
                    text: config.statusMessage
                    color: config.ready ? page.accentColor : page.primaryColor
                    wrapMode: Text.WordWrap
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
        ScrollBar.vertical.policy: ScrollBar.AlwaysOff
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

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: driverStatus.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: page.borderColor
                Label {
                    id: driverStatus
                    anchors.fill: parent
                    anchors.margins: 14
                    text: config.statusMessage
                    color: config.ready ? page.accentColor : page.primaryColor
                    wrapMode: Text.WordWrap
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
        ScrollBar.vertical.policy: ScrollBar.AlwaysOff
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: updatesScroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: updateIntro.implicitHeight + 32
                radius: 14
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: updateIntro
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 8

                    Label {
                        text: "Update policy"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Choose a reviewed N0ctOS update policy. Available choices are supplied by the system catalogue and applied through N0ctOS-owned patch rules."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                    }
                }
            }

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

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: updatesStatus.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: page.borderColor
                Label {
                    id: updatesStatus
                    anchors.fill: parent
                    anchors.margins: 14
                    text: config.statusMessage
                    color: config.ready ? page.accentColor : page.primaryColor
                    wrapMode: Text.WordWrap
                    font.pixelSize: 11
                }
            }
        }
    }

    // ---------------------------------------------------------------------
    // Environments — curated desktop environment profiles
    // ---------------------------------------------------------------------
    ScrollView {
        id: environmentsScroll
        anchors.fill: parent
        clip: true
        visible: config.pageId === "environments"
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AlwaysOff
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: environmentsScroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: environmentIntro.implicitHeight + 32
                radius: 14
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: environmentIntro
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 8

                    Label {
                        text: "Desktop environments"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Select curated N0ctOS environment profiles. Dependencies, conflicts, package operations and file changes are resolved by the backend and executed through N0ctOS patch files."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                    }
                }
            }

            Repeater {
                model: config.domains

                delegate: Rectangle {
                    property var domainInfo: modelData
                    visible: domainInfo.id === "environments"
                    Layout.fillWidth: true
                    implicitHeight: environmentListLayout.implicitHeight + 32
                    radius: 14
                    color: page.surfaceColor
                    border.width: 1
                    border.color: page.secondaryColor

                    ColumnLayout {
                        id: environmentListLayout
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

                        Repeater {
                            model: domainInfo.options

                            delegate: ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3

                                CheckBox {
                                    Layout.fillWidth: true
                                    text: modelData.label
                                    checked: config.optionSelected(domainInfo.id, modelData.id)
                                    onToggled: config.setOptionSelected(domainInfo.id, modelData.id, checked)
                                }
                                Label {
                                    Layout.fillWidth: true
                                    visible: modelData.description.length > 0
                                    text: modelData.description
                                    color: page.mutedColor
                                    wrapMode: Text.WordWrap
                                    font.pixelSize: 10
                                    leftPadding: 28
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
                            visible: domainInfo.options.length === 0
                            text: "No reviewed desktop-environment profiles are published yet. N0ctOS must provide a tested profile and its patch mapping before any environment can be installed from this page."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            font.pixelSize: 12
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: environmentsStatus.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: page.borderColor
                Label {
                    id: environmentsStatus
                    anchors.fill: parent
                    anchors.margins: 14
                    text: config.statusMessage
                    color: config.ready ? page.accentColor : page.primaryColor
                    wrapMode: Text.WordWrap
                    font.pixelSize: 11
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
