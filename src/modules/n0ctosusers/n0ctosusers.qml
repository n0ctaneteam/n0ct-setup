/* === This file is part of N0ctOS - <https://n0ctaneteam.github.io> ===
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 */

import io.calamares.ui 1.0

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.3

Item {
    width: parent.width
    height: parent.height

    Rectangle {
        anchors.fill: parent
        color: "#10121d"

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 28
            spacing: 18

            ColumnLayout {
                spacing: 5
                Layout.fillWidth: true

                Label {
                    text: qsTr("Accounts & application defaults")
                    color: "#f3f4fa"
                    font.pixelSize: 23
                    font.bold: true
                }

                Label {
                    Layout.fillWidth: true
                    text: config.canManageOthers
                        ? qsTr("Choose a local account and configure its default applications.")
                        : qsTr("Configure the default applications for your account.")
                    color: "#aeb4c8"
                    wrapMode: Text.WordWrap
                }
            }

            Rectangle {
                Layout.fillWidth: true
                radius: 10
                color: "#191d2d"
                border.color: "#30364d"
                implicitHeight: accountRow.implicitHeight + 24

                RowLayout {
                    id: accountRow
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 14

                    Label {
                        text: qsTr("Account")
                        color: "#dfe4f5"
                        Layout.preferredWidth: 90
                    }

                    ComboBox {
                        id: accountSelector
                        Layout.fillWidth: true
                        model: config.accounts
                        textRole: "label"
                        valueRole: "uid"
                        currentIndex: config.selectedAccountIndex
                        enabled: config.canManageOthers && config.accounts.length > 1
                        onActivated: config.selectAccount(currentValue)
                    }
                }
            }

            Label {
                Layout.fillWidth: true
                text: config.statusMessage
                color: config.ready ? "#9ba9c9" : "#ffb3b3"
                wrapMode: Text.WordWrap
            }

            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                radius: 10
                color: "#191d2d"
                border.color: "#30364d"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true

                        Label {
                            text: qsTr("Default application")
                            color: "#f3f4fa"
                            font.pixelSize: 16
                            font.bold: true
                        }

                        Item { Layout.fillWidth: true }

                        Label {
                            text: qsTr("Applies when you continue")
                            color: "#8e98b5"
                            font.pixelSize: 11
                        }
                    }

                    ListView {
                        id: defaultsList
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        clip: true
                        spacing: 5
                        model: config.preferenceRows

                        delegate: Rectangle {
                            required property var modelData
                            width: defaultsList.width
                            height: 46
                            radius: 7
                            color: "#20263a"

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 12
                                anchors.rightMargin: 12
                                spacing: 12

                                Label {
                                    Layout.fillWidth: true
                                    text: modelData.label
                                    color: "#dce2f5"
                                    elide: Text.ElideRight
                                }

                                ComboBox {
                                    id: handlerSelector
                                    Layout.preferredWidth: Math.min(340, defaultsList.width * 0.55)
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
