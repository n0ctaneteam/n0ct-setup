import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import "qrc:/n0ctos" as N0ctUI

N0ctUI.PageShell {
    id: page
    title: config.pageTitle
    subtitle: config.pageSubtitle
    iconText: config.pageIcon
    progressVisible: config.applying || !config.ready
    progressText: config.statusMessage
    statusVisible: true
    actionVisible: config.pageId === "apps"
    actionBusy: config.applying
    actionText: config.applying
        ? "Applying…"
        : (config.preferencesHaveChanges ? "Apply changes" : "Applied")
    actionEnabled: config.ready && !config.applying && config.preferencesHaveChanges
    actionStatus: config.applying
        ? config.statusMessage
        : (config.pageId === "apps" && config.preferencesHaveChanges
            ? "Unapplied changes"
            : (localStatusMessage.length > 0 ? localStatusMessage : config.statusMessage))
    errorText: config.errorMessage
    onApplyRequested: {
        if (config.pageId === "apps")
            config.applyPreferences()
    }

    property bool loadingAccountFields: false
    property string localStatusMessage: ""

    function loadAccountFields() {
        loadingAccountFields = true
        const account = config.selectedAccount
        accountNameField.text = account.fullName || ""
        accountPasswordField.text = ""
        accountShellSelector.currentIndex = -1
        for (let i = 0; i < config.availableShells.length; ++i) {
            if (config.availableShells[i].path === account.shell) {
                accountShellSelector.currentIndex = i
                break
            }
        }
        adminToggle.checked = !!account.isAdministrator
        loadingAccountFields = false
    }

    function queueNewAccount() {
        if (newPasswordField.text !== confirmPasswordField.text) {
            page.localStatusMessage = "The passwords do not match."
            return
        }
        const queued = config.queueAccountCreation(
            newUsernameField.text.trim(),
            newFullNameField.text.trim(),
            newShellSelector.currentValue,
            newPasswordField.text,
            newAdministratorToggle.checked
        )
        if (queued) {
            newPasswordField.text = ""
            confirmPasswordField.text = ""
            page.localStatusMessage = config.statusMessage
        } else {
            page.localStatusMessage = config.statusMessage
        }
    }

    ScrollView {
        id: pageScroll
        anchors.fill: parent
        clip: true
        contentWidth: availableWidth
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        ScrollBar.horizontal: ScrollBar {
            policy: ScrollBar.AlwaysOff
        }
        background: Rectangle { color: "transparent" }

        ColumnLayout {
            width: pageScroll.availableWidth
            spacing: 14

            // -----------------------------------------------------------------
            // Accounts — primary account creation during Install
            // -----------------------------------------------------------------
            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "accounts" && config.installMode
                implicitHeight: installAccountLayout.implicitHeight + 32
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: installAccountLayout
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 11

                    Label {
                        text: "Primary account"
                        color: page.textColor
                        font.pixelSize: 17
                        font.weight: Font.DemiBold
                    }
                    Label {
                        Layout.fillWidth: true
                        text: "Create the first local user for this installation. This account can be granted administrator access."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 12
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: 8

                        Label { text: "Username"; color: page.mutedColor }
                        TextField {
                            id: newUsernameField
                            Layout.fillWidth: true
                            placeholderText: "e.g. shlok"
                            selectByMouse: true
                        }

                        Label { text: "Full name"; color: page.mutedColor }
                        TextField {
                            id: newFullNameField
                            Layout.fillWidth: true
                            placeholderText: "Your name"
                            selectByMouse: true
                        }

                        Label { text: "Login shell"; color: page.mutedColor }
                        ComboBox {
                            id: newShellSelector
                            Layout.fillWidth: true
                            model: config.availableShells
                            textRole: "name"
                            valueRole: "path"
                            enabled: config.availableShells.length > 0
                        }

                        Label { text: "Password"; color: page.mutedColor }
                        TextField {
                            id: newPasswordField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "At least 8 characters"
                        }

                        Label { text: "Confirm password"; color: page.mutedColor }
                        TextField {
                            id: confirmPasswordField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "Re-enter password"
                        }
                    }

                    CheckBox {
                        id: newAdministratorToggle
                        text: "Make this account an administrator"
                        checked: true
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        Item { Layout.fillWidth: true }
                        Button {
                            text: config.accountCreationPending ? "Account queued" : "Create account"
                            enabled: !config.accountCreationPending && config.availableShells.length > 0
                            onClicked: page.queueNewAccount()
                        }
                    }
                }
            }

            // -----------------------------------------------------------------
            // Accounts — modify existing accounts
            // -----------------------------------------------------------------
            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "accounts" && !config.installMode
                implicitHeight: accountEditorLayout.implicitHeight + 32
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: accountEditorLayout
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 11

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Local accounts"
                            color: page.textColor
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                        }
                        ComboBox {
                            id: accountSelector
                            visible: config.canManageOthers && config.accounts.length > 1
                            Layout.preferredWidth: 260
                            model: config.accounts
                            textRole: "label"
                            valueRole: "uid"
                            currentIndex: config.selectedAccountIndex
                            onActivated: config.selectAccount(currentValue)
                        }
                        Label {
                            visible: config.selectedAccount.username !== undefined
                            text: config.selectedAccount.isCurrent ? "CURRENT" : ""
                            color: page.accentColor
                            font.pixelSize: 10
                            font.weight: Font.Bold
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.accounts.length === 0
                        text: "No eligible local accounts were found."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        visible: config.selectedAccount.username !== undefined
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: 8

                        Label { text: "Username"; color: page.mutedColor }
                        Label {
                            Layout.fillWidth: true
                            text: config.selectedAccount.username || ""
                            color: page.textColor
                        }

                        Label { text: "Full name"; color: page.mutedColor }
                        TextField {
                            id: accountNameField
                            Layout.fillWidth: true
                            selectByMouse: true
                            placeholderText: "Full name"
                        }

                        Label { text: "Login shell"; color: page.mutedColor }
                        ComboBox {
                            id: accountShellSelector
                            Layout.fillWidth: true
                            model: config.availableShells
                            textRole: "name"
                            valueRole: "path"
                            enabled: config.availableShells.length > 0
                        }

                        Label { text: "New password"; color: page.mutedColor }
                        TextField {
                            id: accountPasswordField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "Leave blank to keep the current password"
                        }
                    }

                    CheckBox {
                        id: adminToggle
                        visible: config.canManageOthers && config.selectedAccount.username !== undefined
                        text: "Administrator (wheel/sudo access)"
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        visible: config.selectedAccount.username !== undefined
                        spacing: 8

                        Button {
                            text: "Apply changes"
                            enabled: config.ready
                            onClicked: {
                                if (page.loadingAccountFields)
                                    return
                                config.applyAccountChanges(
                                    accountNameField.text,
                                    accountShellSelector.currentValue,
                                    accountPasswordField.text,
                                    adminToggle.checked
                                )
                                accountPasswordField.text = ""
                            }
                        }
                        Item { Layout.fillWidth: true }
                        Button {
                            visible: config.canManageOthers && !config.selectedAccount.isCurrent
                            text: "Remove account"
                            onClicked: deleteAccountDialog.open()
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: config.canManageOthers
                            ? "Administrators can manage eligible local accounts. Standard users can edit only their own details."
                            : "You can update your own full name, login shell and password. Administrator privileges cannot be changed here."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 11
                    }
                }
            }

            // -----------------------------------------------------------------
            // Accounts — create another user in Modify mode
            // -----------------------------------------------------------------
            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "accounts" && !config.installMode && config.canManageOthers
                implicitHeight: createAccountLayout.implicitHeight + 32
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: createAccountLayout
                    anchors.fill: parent
                    anchors.margins: 16
                    spacing: 10

                    Label {
                        text: "Add another account"
                        color: page.textColor
                        font.pixelSize: 16
                        font.weight: Font.DemiBold
                    }

                    GridLayout {
                        Layout.fillWidth: true
                        columns: 2
                        columnSpacing: 12
                        rowSpacing: 8

                        Label { text: "Username"; color: page.mutedColor }
                        TextField {
                            id: addUsernameField
                            Layout.fillWidth: true
                            placeholderText: "lowercase username"
                        }

                        Label { text: "Full name"; color: page.mutedColor }
                        TextField {
                            id: addFullNameField
                            Layout.fillWidth: true
                            placeholderText: "Full name"
                        }

                        Label { text: "Login shell"; color: page.mutedColor }
                        ComboBox {
                            id: addShellSelector
                            Layout.fillWidth: true
                            model: config.availableShells
                            textRole: "name"
                            valueRole: "path"
                        }

                        Label { text: "Password"; color: page.mutedColor }
                        TextField {
                            id: addPasswordField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "At least 8 characters"
                        }

                        Label { text: "Confirm password"; color: page.mutedColor }
                        TextField {
                            id: addConfirmPasswordField
                            Layout.fillWidth: true
                            echoMode: TextInput.Password
                            placeholderText: "Re-enter password"
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        CheckBox {
                            id: addAdministratorToggle
                            text: "Administrator"
                        }
                        Item { Layout.fillWidth: true }
                        Button {
                            text: config.accountCreationPending ? "Account queued" : "Queue account"
                            enabled: !config.accountCreationPending && config.availableShells.length > 0
                            onClicked: {
                                if (addPasswordField.text !== addConfirmPasswordField.text) {
                                    page.localStatusMessage = "The passwords do not match."
                                    return
                                }
                                config.queueAccountCreation(
                                    addUsernameField.text.trim(),
                                    addFullNameField.text.trim(),
                                    addShellSelector.currentValue,
                                    addPasswordField.text,
                                    addAdministratorToggle.checked
                                )
                                addPasswordField.text = ""
                                addConfirmPasswordField.text = ""
                                page.localStatusMessage = config.statusMessage
                            }
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        text: "New accounts are created when you continue to the execution phase."
                        color: page.mutedColor
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // -----------------------------------------------------------------
            // Apps — manager and default application choices
            // -----------------------------------------------------------------
            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "apps"
                implicitHeight: managerLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                RowLayout {
                    id: managerLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 14

                    Rectangle {
                        Layout.preferredWidth: 42
                        Layout.preferredHeight: 42
                        radius: 11
                        color: "#211D34"
                        border.color: "#51416B"
                        border.width: 1
                        Label {
                            anchors.centerIn: parent
                            text: "▦"
                            color: page.accentColor
                            font.pixelSize: 20
                        }
                    }

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 3
                        Label {
                            text: "N0ctOS app manager"
                            color: page.textColor
                            font.pixelSize: 15
                            font.weight: Font.DemiBold
                        }
                        Label {
                            Layout.fillWidth: true
                            text: "Open the configured graphical package manager to install or remove applications."
                            color: page.mutedColor
                            wrapMode: Text.WordWrap
                            font.pixelSize: 11
                        }
                    }

                    Button {
                        text: "Open manager"
                        onClicked: config.openAppManager()
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "apps"
                implicitHeight: preferencesLayout.implicitHeight + 30
                radius: 14
                color: "#171B2B"
                border.width: 1
                border.color: page.borderColor

                ColumnLayout {
                    id: preferencesLayout
                    anchors.fill: parent
                    anchors.margins: 15
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        Label {
                            Layout.fillWidth: true
                            text: "Default applications"
                            color: page.textColor
                            font.pixelSize: 16
                            font.weight: Font.DemiBold
                        }
                    }

                    Label {
                        Layout.fillWidth: true
                        visible: config.installMode
                        text: config.installUsername.length > 0
                            ? "Defaults will be assigned to " + config.installUsername + "."
                            : "Create the primary account in Accounts before applying defaults."
                        color: page.mutedColor
                        wrapMode: Text.WordWrap
                        font.pixelSize: 11
                    }

                    Repeater {
                        model: config.preferenceRows

                        delegate: Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 62
                            radius: 10
                            color: "#1B2032"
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
                                        text: modelData.mimeType
                                        color: page.mutedColor
                                        font.pixelSize: 10
                                    }
                                }

                                ComboBox {
                                    Layout.alignment: Qt.AlignRight | Qt.AlignVCenter
                                    Layout.preferredWidth: 260
                                    Layout.minimumWidth: 220
                                    Layout.maximumWidth: 260
                                    model: config.availableApplications
                                    textRole: "name"
                                    valueRole: "desktopId"
                                    currentIndex: {
                                        for (let i = 0; i < config.availableApplications.length; ++i) {
                                            if (config.availableApplications[i].desktopId === modelData.desktopId)
                                                return i
                                        }
                                        return 0
                                    }
                                    onActivated: config.setDefaultApplication(modelData.mimeType, currentValue)
                                }
                            }
                        }
                    }
                }
            }

            Rectangle {
                Layout.fillWidth: true
                visible: config.pageId === "apps"
                implicitHeight: managerNote.implicitHeight + 28
                radius: 12
                color: "#191E31"
                border.width: 1
                border.color: page.borderColor
                Label {
                    id: managerNote
                    anchors.fill: parent
                    anchors.margins: 13
                    text: "The app manager selection is an XDG default. Select the Package manager entry above to prefer a different frontend."
                    color: page.mutedColor
                    wrapMode: Text.WordWrap
                    font.pixelSize: 11
                }
            }

        }
    }

    Dialog {
        id: deleteAccountDialog
        modal: true
        title: "Remove local account?"
        standardButtons: Dialog.Yes | Dialog.No
        anchors.centerIn: Overlay.overlay

        Label {
            width: 340
            text: "This removes the selected account and its home directory. This action cannot be undone."
            color: page.textColor
            wrapMode: Text.WordWrap
        }

        onAccepted: config.deleteSelectedAccount()
    }

    Connections {
        target: config
        function onSelectedAccountChanged() {
            page.localStatusMessage = ""
            page.loadAccountFields()
        }
    }

    Component.onCompleted: loadAccountFields()
}
