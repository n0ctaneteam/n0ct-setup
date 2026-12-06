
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
