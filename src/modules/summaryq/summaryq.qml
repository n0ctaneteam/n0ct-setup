/* N0ctOS Setup summary: transparent, responsive and focused on pending changes. */

import io.n0ctos.setup.core 1.0
import io.n0ctos.setup.ui 1.0

import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root
    implicitWidth: 900
    implicitHeight: 640

    readonly property color foreground: "#f0edff"
    readonly property color muted: "#b7b0d0"
    readonly property color cyan: "#00d6e6"
    readonly property color pink: "#ff3fa9"

    Rectangle {
        anchors.fill: parent
        color: "transparent"
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 14

        ColumnLayout {
            Layout.fillWidth: true
            spacing: 5

            Label {
                Layout.fillWidth: true
                text: config.title
                color: root.foreground
                font.pixelSize: 25
                font.weight: Font.DemiBold
            }

            Label {
                Layout.fillWidth: true
                text: config.message
                color: root.muted
                wrapMode: Text.WordWrap
            }

            Label {
                Layout.fillWidth: true
                text: "Review each section below. These are the changes queued for the next step."
                color: root.cyan
                wrapMode: Text.WordWrap
            }
        }

        ListView {
            id: summaryList
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: 12
            model: config.summaryModel
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

            delegate: Rectangle {
                required property string title
                required property string message
                required property int index

                width: summaryList.width
                implicitHeight: summaryContent.implicitHeight + 28
                radius: 13
                color: "#b30f0529"
                border.width: 1
                border.color: index % 2 === 0 ? root.cyan : root.pink

                ColumnLayout {
                    id: summaryContent
                    anchors.fill: parent
                    anchors.margins: 14
                    spacing: 8

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 10

                        Rectangle {
                            Layout.preferredWidth: 4
                            Layout.fillHeight: true
                            radius: 2
                            color: index % 2 === 0 ? root.cyan : root.pink
                        }

                        Label {
                            Layout.fillWidth: true
                            text: title
                            color: root.foreground
                            font.pixelSize: 17
                            font.weight: Font.DemiBold
                            wrapMode: Text.WordWrap
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: message
                        textFormat: Text.RichText
                        color: root.muted
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        onLinkActivated: function(link) { Qt.openUrlExternally(link) }
                    }
                }
            }

        }

        Label {
            Layout.fillWidth: true
            visible: summaryList.count === 0
            text: "No setup steps have reported pending changes. Return to the previous pages and review your selections."
            color: root.muted
            wrapMode: Text.WordWrap
            horizontalAlignment: Text.AlignHCenter
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: 12

            Label {
                Layout.fillWidth: true
                text: config.applyStatus
                color: root.muted
                wrapMode: Text.WordWrap
                visible: text.length > 0
            }

            Button {
                text: config.applying ? "Applying…" : "Apply all pending changes"
                enabled: !config.applying
                highlighted: true
                onClicked: config.applyPendingChanges()
            }
        }
    }
}
