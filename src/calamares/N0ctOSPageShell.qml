import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Item {
    id: root

    property string title: ""
    property string subtitle: ""
    property string iconText: "◈"

    readonly property color backgroundColor: "#0B0D17"
    readonly property color surfaceColor: "#131626"
    readonly property color primaryColor: "#F25CFF"
    readonly property color secondaryColor: "#8C42FF"
    readonly property color accentColor: "#00E5FF"
    readonly property color textColor: "#E6EAF8"
    readonly property color mutedColor: "#A5AEC7"
    readonly property color highlightColor: "#2A85FF"
    readonly property color highlightTextColor: "#080A15"
    readonly property color borderColor: "#34304D"

    default property alias contentData: contentHost.data

    implicitWidth: 900
    implicitHeight: 640

    Rectangle {
        anchors.fill: parent
        color: root.backgroundColor
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 2
        spacing: 14

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 104
            radius: 18
            color: root.surfaceColor
            border.width: 1
            border.color: root.borderColor

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 20
                anchors.rightMargin: 22
                spacing: 18

                Rectangle {
                    Layout.preferredWidth: 66
                    Layout.preferredHeight: 66
                    radius: 17
                    color: "#25213A"
                    border.width: 1
                    border.color: root.secondaryColor

                    Label {
                        anchors.centerIn: parent
                        text: root.iconText
                        color: root.accentColor
                        font.pixelSize: 30
                        font.weight: Font.DemiBold
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 5

                    Label {
                        Layout.fillWidth: true
                        text: root.title
                        color: root.textColor
                        font.pixelSize: 25
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }

                    Label {
                        Layout.fillWidth: true
                        text: root.subtitle
                        color: root.mutedColor
                        font.pixelSize: 13
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                }
            }
        }

        Rectangle {
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 18
            color: root.surfaceColor
            border.width: 1
            border.color: root.borderColor
            clip: true

            Item {
                id: contentHost
                anchors.fill: parent
                anchors.margins: 18
                clip: true
            }
        }
    }
}
