/* N0ctOS shared system settings page. The catalogue supplies package choices;
 * this view never invents package names or patch-file mappings.
 */

import io.n0ctos.setup.core 1.0
import io.n0ctos.setup.ui 1.0

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    implicitWidth: 900
    implicitHeight: 640

    readonly property color textColor: "#f0edff"
    readonly property color mutedColor: "#b7b0d0"
    readonly property color cyan: "#00d6e6"
    readonly property color pink: "#ff3fa9"
    readonly property color cardColor: "#bf0f0529"

    Rectangle {
        anchors.fill: parent
        color: "transparent"
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AsNeeded

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 16

            ColumnLayout {
                Layout.fillWidth: true
                spacing: 5

                Label {
                    text: "Configure N0ctOS"
                    color: root.textColor
                    font.pixelSize: 26
                    font.weight: Font.DemiBold
                }
                Label {
                    Layout.fillWidth: true
                    text: config.mode === "modify"
                        ? "Review the same system configuration used by a fresh installation. Changes are applied to this N0ctOS system."
                        : "Choose the recommended N0ctOS setup or open advanced controls. The same configuration page is used in Modify mode."
                    color: root.mutedColor
                    wrapMode: Text.WordWrap
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: profileLayout.implicitHeight + 28
                radius: 14
                color: root.cardColor
                border.width: 1
                border.color: root.cyan

                ColumnLayout {
                    id: profileLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Setup profile"
                        color: root.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Button {
                            Layout.fillWidth: true
                            text: "Recommended"
                            checkable: true
                            checked: config.profile === "recommended"
                            onClicked: config.profile = "recommended"
                        }
                        Button {
                            Layout.fillWidth: true
                            text: "Advanced"
                            checkable: true
                            checked: config.profile === "advanced"
                            onClicked: config.profile = "advanced"
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: config.profile === "advanced"
                            ? "Advanced settings are visible. Only options registered in the N0ctOS component catalogue can be selected for deployment."
                            : "Recommended mode keeps the standard N0ctOS defaults and hides expert-only controls."
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: coreLayout.implicitHeight + 28
                radius: 14
                color: root.cardColor
                border.width: 1
                border.color: root.pink

                ColumnLayout {
                    id: coreLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Core system stack"
                        color: root.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        Repeater {
                            model: [
                                { name: "PipeWire", detail: "Audio and multimedia" },
                                { name: "BlueZ", detail: "Bluetooth support" },
                                { name: "NetworkManager + iwd", detail: "Network and Wi-Fi" }
                            ]
                            delegate: Rectangle {
                                Layout.fillWidth: true
                                Layout.minimumWidth: 0
                                implicitHeight: coreText.implicitHeight + 20
                                radius: 10
                                color: "#70101430"
                                border.color: "#8060c9d6"
                                ColumnLayout {
                                    id: coreText
                                    anchors.fill: parent
                                    anchors.margins: 10
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.name
                                        color: root.cyan
                                        font.weight: Font.DemiBold
                                        wrapMode: Text.WordWrap
                                    }
                                    Label {
                                        Layout.fillWidth: true
                                        text: modelData.detail
                                        color: root.mutedColor
                                        font.pixelSize: 12
                                        wrapMode: Text.WordWrap
                                    }
                                }
                            }
                        }
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "These components are fixed by the N0ctOS platform profile and are not independently selectable."
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: hardwareLayout.implicitHeight + 28
                radius: 14
                color: root.cardColor
                border.width: 1
                border.color: root.cyan

                ColumnLayout {
                    id: hardwareLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    Label {
                        text: "Hardware and drivers"
                        color: root.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }

                    Label {
                        Layout.fillWidth: true
                        text: {
                            var cpu = config.hardwareSummary.cpu || {}
                            var virt = config.hardwareSummary.virtualization || {}
                            var label = cpu.brand || "CPU information unavailable"
                            if (virt.type && virt.type !== "none")
                                label += " · Virtualization: " + virt.type
                            return label
                        }
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12
                        RadioButton {
                            text: "Automatic detection"
                            checked: config.hardwareMode === "auto"
                            onToggled: if (checked) config.hardwareMode = "auto"
                        }
                        RadioButton {
                            visible: config.profile === "advanced"
                            text: "Manual review"
                            checked: config.hardwareMode === "manual"
                            onToggled: if (checked) config.hardwareMode = "manual"
                        }
                    }

                    Repeater {
                        model: config.hardwareDevices
                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: deviceLabel.implicitHeight + 14
                            radius: 8
                            color: "#55100b2a"
                            border.color: "#6649b9c8"
                            Label {
                                id: deviceLabel
                                anchors.fill: parent
                                anchors.margins: 8
                                color: root.textColor
                                wrapMode: Text.WordWrap
                                text: modelData.type.toUpperCase() + " · " + modelData.vendor
                                    + (modelData.deviceId ? " (" + modelData.deviceId + ")" : "")
                                    + (modelData.driver ? " · Driver: " + modelData.driver : " · No driver bound")
                            }
                        }
                    }

                    Repeater {
                        model: config.hardwareRecommendations
                        delegate: Label {
                            Layout.fillWidth: true
                            text: modelData.profile + " · " + modelData.reason
                            color: modelData.manual_review_required ? root.pink : root.cyan
                            wrapMode: Text.WordWrap
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: {
                            var microcode = config.hardwareSummary.microcodeRecommendation || {}
                            return microcode.package
                                ? "CPU microcode recommendation: " + microcode.package
                                : "No CPU microcode recommendation could be determined."
                        }
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        Layout.fillWidth: true
                        text: config.hardwareMode === "auto"
                            ? "Detected hardware and driver recommendations are shown for review. A driver is only installed when a matching N0ctOS catalogue option and patch mapping are available."
                            : "Manual mode exposes advanced hardware choices when N0ctOS publishes the matching driver options."
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: kernelLayout.implicitHeight + 28
                radius: 14
                color: root.cardColor
                border.width: 1
                border.color: root.pink

                ColumnLayout {
                    id: kernelLayout
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 9

                    Label {
                        text: "Linux kernels"
                        color: root.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        visible: config.profile !== "advanced"
                        text: {
                            var selected = config.kernels.filter(function(kernel) {
                                return kernel.selected
                            }).map(function(kernel) {
                                return kernel.label
                            })
                            if (config.mode === "modify")
                                return "Recommended mode preserves the installed kernel selection: " + (selected.join(", ") || "no known kernel profile detected") + "."
                            return "Recommended mode uses " + (selected.join(", ") || "linux-zen") + " for the new system."
                        }
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.profile === "advanced"
                        text: config.mode === "modify"
                            ? "Installed kernels are preserved by default. Select additional profiles or unselect a known profile to request a change."
                            : "The fresh-install default is linux-zen. Select another supported kernel profile as needed."
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    Repeater {
                        visible: config.profile === "advanced"
                        model: config.kernels
                        delegate: RowLayout {
                            Layout.fillWidth: true
                            spacing: 10
                            CheckBox {
                                Layout.fillWidth: true
                                text: modelData.label + " (" + modelData.package + ")"
                                checked: modelData.selected
                                onToggled: config.setKernelSelected(modelData.id, checked)
                            }
                            CheckBox {
                                text: "Headers"
                                checked: modelData.headersSelected
                                enabled: modelData.selected
                                onToggled: config.setKernelHeaders(modelData.id, checked)
                            }
                            Label {
                                text: modelData.running ? "Running" : (modelData.installed ? "Installed" : "")
                                color: root.cyan
                                font.pixelSize: 11
                            }
                        }
                    }

                    Repeater {
                        visible: config.profile === "advanced"
                        model: config.customKernels
                        delegate: Label {
                            Layout.fillWidth: true
                            text: "Preserved custom kernel: " + modelData
                            color: root.cyan
                            wrapMode: Text.WordWrap
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "Kernel selections are saved as setup intent. Package installation/removal requires reviewed kernel patch mappings from N0ctOS; this page will not guess package operations."
                        color: root.mutedColor
                        wrapMode: Text.WordWrap
                    }
                }
            }

            Repeater {
                model: config.domains
                delegate: Rectangle {
                    id: domainCard
                    property var domainInfo: modelData
                    visible: !domainInfo.advanced || config.profile === "advanced"
                    Layout.fillWidth: true
                    implicitHeight: domainLayout.implicitHeight + 28
                    radius: 14
                    color: root.cardColor
                    border.width: 1
                    border.color: domainInfo.advanced ? root.pink : root.cyan

                    ColumnLayout {
                        id: domainLayout
                        anchors.fill: parent
                        anchors.margins: 14
                        spacing: 8

                        RowLayout {
                            Layout.fillWidth: true
                            Label {
                                Layout.fillWidth: true
                                text: domainCard.domainInfo.label
                                color: root.textColor
                                font.pixelSize: 17
                                font.weight: Font.DemiBold
                            }
                            Label {
                                visible: domainCard.domainInfo.advanced
                                text: "ADVANCED"
                                color: root.pink
                                font.pixelSize: 10
                                font.weight: Font.Bold
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: domainCard.domainInfo.description.length > 0
                            text: domainCard.domainInfo.description
                            color: root.mutedColor
                            wrapMode: Text.WordWrap
                        }

                        Repeater {
                            model: domainCard.domainInfo.options
                            delegate: CheckBox {
                                Layout.fillWidth: true
                                text: modelData.label
                                checked: modelData.selected
                                onToggled: config.setOptionSelected(domainCard.domainInfo.id, modelData.id, checked)
                            }
                        }

                        Label {
                            Layout.fillWidth: true
                            visible: domainCard.domainInfo.options.length === 0
                            text: "No reviewed options are registered for this category yet. N0ctOS must provide the option definitions and patch mappings before this setting can make system changes."
                            color: root.mutedColor
                            wrapMode: Text.WordWrap
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: noticeLayout.implicitHeight + 26
                radius: 12
                color: "#70100b2a"
                border.width: 1
                border.color: root.pink

                ColumnLayout {
                    id: noticeLayout
                    anchors.fill: parent
                    anchors.margins: 13
                    spacing: 5
                    Label {
                        text: "Before you continue"
                        color: root.pink
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Audio, Bluetooth and networking follow the fixed N0ctOS core stack. Package, service, security and driver changes are only applied when the N0ctOS catalogue supplies reviewed options and their n0ct-patch mappings."
                        color: root.textColor
                        wrapMode: Text.WordWrap
                    }
                    Label {
                        Layout.fillWidth: true
                        text: config.statusMessage
                        color: config.ready ? root.cyan : root.pink
                        wrapMode: Text.WordWrap
                    }
                }
            }
        }
    }
}
