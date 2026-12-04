/* === This file is part of N0ctOS - <https://n0ctaneteam.github.io> ===
 *
 *   SPDX-License-Identifier: GPL-3.0-or-later
 *
 */

import io.n0ctos.setup.ui 1.0

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.3

Item {
    width: parent.width
    height: parent.height

    Rectangle {
        anchors.fill: parent
        color: "transparent"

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
                color: "#cc0f0529"
                border.color: "#009cad"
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

            Rectangle {
                visible: config.canManageOthers
                Layout.fillWidth: true
                radius: 10
                color: "#191d2d"
                border.color: "#30364d"
                implicitHeight: accountManagement.implicitHeight + 24

                ColumnLayout {
                    id: accountManagement
                    anchors.fill: parent
                    anchors.margins: 12
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2

                            Label {
                                text: qsTr("Manage local accounts")
                                color: "#f3f4fa"
                                font.pixelSize: 15
                                font.bold: true
                            }

                            Label {
                                text: qsTr("Create an additional local account. Existing accounts are not changed.")
                                color: "#9ba5c0"
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }

                        Button {
                            text: createAccountForm.visible
                                ? qsTr("Close")
                                : qsTr("Add account")
                            enabled: config.availableShells.length > 0 && !config.accountCreationPending
                            onClicked: createAccountForm.visible = !createAccountForm.visible
                        }
                    }

                    GridLayout {
                        id: createAccountForm
                        visible: false
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: 8

                        Label {
                            text: qsTr("Username")
                            color: "#dce2f5"
                        }

                        TextField {
                            id: newUsername
                            Layout.fillWidth: true
                            placeholderText: qsTr("e.g. alex")
                            inputMethodHints: Qt.ImhNoAutoUppercase
                        }

                        Label {
                            text: qsTr("Full name")
                            color: "#dce2f5"
                        }

                        TextField {
                            id: newFullName
                            Layout.fillWidth: true
                            placeholderText: qsTr("Display name")
                        }

                        Label {
                            text: qsTr("Login shell")
                            color: "#dce2f5"
                        }

                        ComboBox {
                            id: newShell
                            Layout.fillWidth: true
                            model: config.availableShells
                            textRole: "name"
                            valueRole: "path"
                            Component.onCompleted: currentIndex = config.availableShells.length > 0 ? 0 : -1
                        }

                        Label {
                            text: qsTr("Password")
                            color: "#dce2f5"
                        }

                        TextField {
                            id: newPassword
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: qsTr("At least 8 characters")
                            passwordMaskDelay: 0
                        }

                        Label {
                            text: qsTr("Confirm password")
                            color: "#dce2f5"
                        }

                        TextField {
                            id: confirmPassword
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            passwordMaskDelay: 0
                            placeholderText: qsTr("Enter the password again")
                        }

                        Item {
                            Layout.columnSpan: 2
                            Layout.fillWidth: true
                            implicitHeight: 1
                        }

                        CheckBox {
                            id: newAdministrator
                            Layout.columnSpan: 2
                            text: qsTr("Administrator account (wheel group)")
                        }

                        Label {
                            Layout.columnSpan: 2
                            Layout.fillWidth: true
                            visible: newPassword.text.length > 0
                                && confirmPassword.text.length > 0
                                && newPassword.text !== confirmPassword.text
                            text: qsTr("The passwords do not match.")
                            color: "#ff9c9c"
                            wrapMode: Text.WordWrap
                        }

                        Button {
                            Layout.columnSpan: 2
                            Layout.alignment: Qt.AlignRight
                            text: qsTr("Queue account creation")
                            enabled: newUsername.text.length > 0
                                && newFullName.text.trim().length > 0
                                && newPassword.text.length >= 8
                                && newPassword.text === confirmPassword.text
                                && newShell.currentIndex >= 0
                                && !config.accountCreationPending

                            onClicked: {
                                var queued = config.queueAccountCreation(
                                    newUsername.text,
                                    newFullName.text,
                                    newShell.currentValue,
                                    newPassword.text,
                                    newAdministrator.checked
                                )
                                if (queued) {
                                    newUsername.clear()
                                    newFullName.clear()
                                    newPassword.clear()
                                    confirmPassword.clear()
                                    newAdministrator.checked = false
                                    createAccountForm.visible = false
                                }
                            }
                        }
                    }

                    Label {
                        visible: config.accountCreationPending
                        Layout.fillWidth: true
                        text: qsTr("One new account is queued. It will be created when you continue.")
                        color: "#9ba9c9"
                        wrapMode: Text.WordWrap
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
                            color: "#b3190b35"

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
