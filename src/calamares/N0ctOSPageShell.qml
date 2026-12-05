import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15

Control {
    id: root

    property string title: ""
    property string subtitle: ""
    property string iconText: "◈"
    property bool progressVisible: false
    property string progressText: ""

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
    padding: 0

    palette.window: backgroundColor
    palette.windowText: textColor
    palette.base: surfaceColor
    palette.alternateBase: "#191E31"
    palette.text: textColor
    palette.button: "#191E31"
    palette.buttonText: textColor
    palette.highlight: highlightColor
    palette.highlightedText: highlightTextColor
    palette.brightText: primaryColor
    palette.placeholderText: "#77819B"
    palette.link: accentColor
    palette.linkVisited: secondaryColor
    palette.light: "#3D3556"
    palette.midlight: "#25213A"
    palette.mid: "#302B45"
    palette.dark: backgroundColor
    palette.shadow: backgroundColor
    palette.toolTipBase: "#191E31"
    palette.toolTipText: textColor

    background: Rectangle {
        color: root.backgroundColor
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 2
        spacing: 10

        Rectangle {
            Layout.fillWidth: true
            Layout.preferredHeight: 78
            radius: 14
            color: root.surfaceColor
            border.width: 1
            border.color: root.borderColor

            RowLayout {
                anchors.fill: parent
                anchors.leftMargin: 16
                anchors.rightMargin: 18
                spacing: 13

                Rectangle {
                    Layout.preferredWidth: 48
                    Layout.preferredHeight: 48
                    radius: 13
                    color: "#211D34"
                    border.width: 1
                    border.color: "#51416B"

                    Label {
                        anchors.centerIn: parent
                        text: root.iconText
                        color: root.accentColor
                        font.pixelSize: 23
                        font.weight: Font.DemiBold
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 3

                    Label {
                        Layout.fillWidth: true
                        text: root.title
                        color: root.textColor
                        font.pixelSize: 21
                        font.weight: Font.DemiBold
                        elide: Text.ElideRight
                    }

                    Label {
                        Layout.fillWidth: true
                        text: root.subtitle
                        color: root.mutedColor
                        font.pixelSize: 11
                        wrapMode: Text.WordWrap
                        maximumLineCount: 2
                        elide: Text.ElideRight
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            visible: root.progressVisible
            spacing: 3
            ProgressBar {
                Layout.fillWidth: true
                indeterminate: true
                implicitHeight: 6
            }
            Label {
                Layout.fillWidth: true
                text: root.progressText
                color: root.mutedColor
                font.pixelSize: 10
                elide: Text.ElideRight
            }
        }

        Rectangle {
            id: contentSurface
            Layout.fillWidth: true
            Layout.fillHeight: true
            radius: 16
            color: root.surfaceColor
            border.width: 1
            border.color: "#51416B"
            clip: true

            Canvas {
                id: radialGlow
                anchors.fill: parent
                onPaint: {
                    const ctx = getContext("2d")
                    ctx.reset()
                    const cx = width * 0.5
                    const cy = height * 0.5
                    const radius = Math.max(width, height) * 0.82
                    const gradient = ctx.createRadialGradient(cx, cy, 0, cx, cy, radius)
                    gradient.addColorStop(0, "rgba(242, 92, 255, 0)")
                    gradient.addColorStop(1, "rgba(242, 92, 255, 0.2)")
                    ctx.fillStyle = gradient
                    ctx.fillRect(0, 0, width, height)
                }
            }

            Item {
                id: contentHost
                anchors.fill: parent
                anchors.margins: 15
                clip: true
            }
        }
    }

    onWidthChanged: radialGlow.requestPaint()
    onHeightChanged: radialGlow.requestPaint()
}
