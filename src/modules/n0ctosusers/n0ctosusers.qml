/* N0ctOS Apps defaults and package-manager launcher. */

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
        id: scroll
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.vertical.policy: ScrollBar.AsNeeded

        ColumnLayout {
            width: scroll.availableWidth
            spacing: 14

            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "apps" && !config.installMode
                    && config.canManageOthers && config.accounts.length > 1
                implicitHeight: accountRow.implicitHeight + 28
                radius: 14
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                RowLayout {
                    id: accountRow
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 12

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3
                        Label {
                            text: "Account"
                            color: page.textColor
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            text: "Choose whose application defaults you are editing."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            font.pixelSize: 12
                        }
                    }

                    ComboBox {
                        id: accountSelector
                        Layout.preferredWidth: Math.min(340, scroll.availableWidth * 0.46)
                        model: config.accounts
                        textRole: "label"
                        valueRole: "uid"
                        currentIndex: config.selectedAccountIndex
                        onActivated: config.selectAccount(currentValue)
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "apps"
                implicitHeight: managerRow.implicitHeight + 32
                radius: 14
                color: "#1A1D35"
                border.width: 1
                border.color: page.secondaryColor

                RowLayout {
                    id: managerRow
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 16

                    Rectangle {
                        Layout.preferredWidth: 54
                        Layout.preferredHeight: 54
                        radius: 15
                        color: "#27203C"
                        border.color: page.primaryColor
                        Label {
                            anchors.centerIn: parent
                            text: "▦"
                            color: page.accentColor
                            font.pixelSize: 25
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Label {
                            text: "N0ctOS app manager"
                            color: page.textColor
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            text: "Browse, install and remove applications with the N0ctOS package manager."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                        }
                    }

                    Button {
                        text: "Open manager  ↗"
                        onClicked: config.openAppManager()
                    }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                visible: config.pageId === "apps"
                spacing: 8

                RowLayout {
                    Layout.fillWidth: true
                    Label {
                        Layout.fillWidth: true
                        text: "Default applications"
                        color: page.textColor
                        font.pixelSize: 18
                        font.weight: Font.DemiBold
                    }
                    Label {
                        text: "SAVED ON NEXT"
                        color: page.accentColor
                        font.pixelSize: 10
                        font.weight: Font.Bold
                    }
                }

                Label {
                    Layout.fillWidth: true
                    text: config.installMode
                        ? "These defaults will be written to " + config.installUsername + "'s profile after the account is created."
                        : "Choose which installed application should open each type of file or link."
                    color: page.mutedColor
                    wrapMode: Text.WordWrap
                }

                Repeater {
                    model: config.preferenceRows

                    delegate: Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 66
                        radius: 11
                        color: "#191E31"
                        border.width: 1
                        border.color: page.borderColor

                        RowLayout {
                            anchors.fill: parent
                            anchors.leftMargin: 14
                            anchors.rightMargin: 14
                            spacing: 14

                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 3
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.label
                                    color: page.textColor
                                    font.weight: Font.DemiBold
                                    elide: Text.ElideRight
                                }
                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.mimeType
                                    color: page.mutedColor
                                    font.pixelSize: 10
                                    elide: Text.ElideRight
                                }
                            }

                            ComboBox {
                                id: handlerSelector
                                Layout.preferredWidth: Math.min(360, scroll.availableWidth * 0.50)
                                model: config.availableApplications
                                textRole: "name"
                                valueRole: "desktopId"

                                Component.onCompleted: {
                                    var wanted = modelData.desktopId || ""
                                    var found = 0
                                    for (var i = 0; i < config.availableApplications.length; ++i) {
                                        if (config.availableApplications[i].desktopId === wanted) {
                                            found = i
                                            break
                                        }
                                    }
                                    currentIndex = found
                                }

                                onActivated: config.setDefaultApplication(modelData.mimeType, currentValue)
                            }
                        }
                    }
                }

                Label {
                    Layout.fillWidth: true
                    visible: config.availableApplications.length <= 1
                    text: "No desktop applications were found in the target system yet. Once N0ctOS installs applications, their desktop entries will appear here."
                    color: page.mutedColor
                    wrapMode: Text.WordWrap
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "accounts"
                implicitHeight: accountsPlaceholder.implicitHeight + 32
                radius: 14
                color: page.surfaceColor
                border.width: 1
                border.color: page.borderColor

                Label {
                    id: accountsPlaceholder
                    anchors.fill: parent
                    anchors.margins: 18
                    text: "To be added"
                    color: page.mutedColor
                    horizontalAlignment: Text.AlignHCenter
                    verticalAlignment: Text.AlignVCenter
                }
            }

            Rectangle {
                Layout.fillWidth: true
                implicitHeight: statusText.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: config.ready ? page.borderColor : page.primaryColor

                Label {
                    id: statusText
                    anchors.fill: parent
                    anchors.margins: 14
                    text: config.statusMessage
                    color: config.ready ? page.accentColor : page.primaryColor
                    wrapMode: Text.WordWrap
                }
            }
        }
    }

    Connections {
        target: config
        function onSelectedAccountChanged() {
            accountSelector.currentIndex = config.selectedAccountIndex
        }
    }
}
