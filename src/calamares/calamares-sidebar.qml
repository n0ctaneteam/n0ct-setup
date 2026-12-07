/* N0ctOS sidebar navigation. The navigation list scrolls without a visible bar. */
import io.n0ctos.setup.ui 1.0
import io.n0ctos.setup.core 1.0

import QtQuick 2.15
import QtQuick.Layouts 1.15
import QtQuick.Controls 2.15

Rectangle {
    id: sideBar
    color: Branding.styleString(Branding.SidebarBackground)
    anchors.fill: parent

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        Image {
            id: logo
            Layout.topMargin: 12
            Layout.bottomMargin: 10
            Layout.alignment: Qt.AlignHCenter | Qt.AlignTop
            Layout.preferredWidth: 80
            Layout.preferredHeight: 80
            source: "file:/" + Branding.imagePath(Branding.ProductLogo)
            sourceSize.width: 80
            sourceSize.height: 80
            fillMode: Image.PreserveAspectFit
        }

        Flickable {
            id: navigationFlick
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            contentWidth: width
            contentHeight: navigationColumn.implicitHeight
            flickableDirection: Flickable.VerticalFlick
            boundsBehavior: Flickable.StopAtBounds
            interactive: contentHeight > height

            ScrollBar.vertical: ScrollBar {
                policy: ScrollBar.AlwaysOff
            }
            ScrollBar.horizontal: ScrollBar {
                policy: ScrollBar.AlwaysOff
            }

            Column {
                id: navigationColumn
                width: navigationFlick.width
                spacing: 5

                Repeater {
                    model: ViewManager

                    delegate: Rectangle {
                        id: stepItem
                        property bool current: index === ViewManager.currentStepIndex
                        x: 6
                        width: navigationColumn.width - 12
                        height: 35
                        radius: 7
                        color: current
                            ? Branding.styleString(Branding.SidebarBackgroundCurrent)
                            : "transparent"
                        border.width: current ? 1 : 0
                        border.color: "#51416B"

                        Rectangle {
                            visible: stepItem.current
                            width: 3
                            radius: 2
                            anchors.left: parent.left
                            anchors.top: parent.top
                            anchors.bottom: parent.bottom
                            color: "#F25CFF"
                        }

                        Text {
                            anchors.fill: parent
                            anchors.leftMargin: 10
                            anchors.rightMargin: 8
                            verticalAlignment: Text.AlignVCenter
                            horizontalAlignment: Text.AlignHCenter
                            color: Branding.styleString(
                                stepItem.current ? Branding.SidebarTextCurrent : Branding.SidebarText)
                            text: display
                            elide: Text.ElideRight
                            font.pixelSize: 12
                            font.weight: stepItem.current ? Font.DemiBold : Font.Normal
                        }

                        MouseArea {
                            anchors.fill: parent
                            enabled: {
                                var revision = ViewManager.navigationRevision
                                return ViewManager.canNavigateToStep(index)
                            }
                            cursorShape: enabled ? Qt.PointingHandCursor : Qt.ArrowCursor
                            onClicked: ViewManager.navigateToStep(index)
                        }
                    }
                }
            }
        }

        RowLayout {
            id: metaArea
            Layout.fillWidth: true
            Layout.preferredHeight: 36
            Layout.leftMargin: 8
            Layout.rightMargin: 8
            Layout.bottomMargin: 6
            spacing: 0

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                Text {
                    id: aboutText
                    anchors.centerIn: parent
                    text: qsTr("About")
                    color: aboutMouse.containsMouse ? "#00E5FF" : Branding.styleString(Branding.SidebarText)
                    font.pointSize: 9
                }

                MouseArea {
                    id: aboutMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: debug.about()
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true
                visible: debug.enabled

                Text {
                    id: debugText
                    anchors.centerIn: parent
                    text: qsTr("Debug")
                    color: debugMouse.containsMouse ? "#00E5FF" : Branding.styleString(Branding.SidebarText)
                    font.pointSize: 9
                }

                MouseArea {
                    id: debugMouse
                    anchors.fill: parent
                    hoverEnabled: true
                    cursorShape: Qt.PointingHandCursor
                    onClicked: debug.toggle()
                }
            }
        }
    }
}
