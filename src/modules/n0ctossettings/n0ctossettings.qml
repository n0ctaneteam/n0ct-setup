/* Individual N0ctOS settings page. Each Calamares module instance
 * supplies its own page ID; Advanced is the first wired settings section.
 */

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
        ScrollBar.vertical.policy: ScrollBar.AsNeeded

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

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - 40, 520)
        spacing: 12
        visible: config.pageId !== "advanced"

        Label {
            Layout.fillWidth: true
            text: "To be added"
            color: page.textColor
            font.pixelSize: 24
            font.weight: Font.DemiBold
            horizontalAlignment: Text.AlignHCenter
        }

        Label {
            Layout.fillWidth: true
            text: "This section is being built as a separate settings page. Its controls will appear here when its implementation is ready."
            color: page.mutedColor
            font.pixelSize: 14
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }
    }
}
