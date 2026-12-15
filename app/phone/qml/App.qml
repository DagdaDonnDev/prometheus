// Prometheus on the phone: Chat (the Hub's AI), Walkie (texting the laptop, AI off),
// Settings. Colours come from the theme the phone picked (bridge.colors, written from
// the desktop's ui/theme.py). House rule: colour never on text — status is a dot.
import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts

ApplicationWindow {
    id: win
    width: 412
    height: 860
    visible: true
    title: "Prometheus"

    property QtObject bridge: null
    readonly property var c: bridge ? bridge.colors : ({})
    function col(name, fallback) { return c && c[name] ? c[name] : fallback }

    Material.theme: Material.Dark
    Material.accent: col("accent", "#f0a500")
    Material.background: col("bg", "#11131a")
    Material.foreground: col("text", "#eceef3")
    color: col("bg", "#11131a")

    // ── Status: a dot and plain words ─────────────────────────────────────
    header: Rectangle {
        height: 52
        color: col("surface", "#161922")
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: col("line", "#2b3040") }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 10
            Rectangle {
                objectName: "statusDot"
                width: 10; height: 10; radius: 5
                color: bridge && bridge.connected ? col("confirm", "#4cb36a") : col("line", "#2b3040")
                border.color: col("text_muted", "#aab0bd")
                border.width: bridge && bridge.connected ? 0 : 1
            }
            Label {
                objectName: "statusText"
                Layout.fillWidth: true
                text: bridge ? bridge.status : ""
                color: col("text", "#eceef3")
                elide: Text.ElideRight
                font.pixelSize: 15
            }
        }
    }

    // The page tabs: the chosen one has the accent BAR under it; labels stay in the text colour
    component PageTab: TabButton {
        contentItem: Label {
            text: parent.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: col("text", "#eceef3")
            font.pixelSize: 15
            font.bold: parent.checked
        }
    }
    footer: TabBar {
        id: tabs
        visible: !scanner.visible
        Material.background: col("surface", "#161922")
        PageTab { text: "Chat" }
        PageTab { text: "Walkie" }
        PageTab { text: "Settings" }
    }

    // ── The scanner: the whole screen over the pages ─────────────────────
    function openScanner() {
        var allowed = bridge.cameraAllowed()
        if (allowed === "ask") { bridge.askCamera(); return }      // cameraAnswered opens it
        if (allowed === "denied") {
            scanner.cameraWords = "The camera isn't allowed for Prometheus (Android Settings › Apps). Use a photo or screenshot of the code, or paste the Hub link instead."
        } else {
            scanner.cameraWords = ""
        }
        scanner.visible = true
        bridge.startScan()
    }
    Connections {
        target: bridge
        function onCameraAnswered(yes) {
            scanner.cameraWords = yes ? "" : "Without the camera: use a photo or screenshot of the code, or paste the Hub link."
            scanner.visible = true
            bridge.startScan()
        }
        function onLinked() { scanner.visible = false; tabs.currentIndex = 2 }
    }
    Loader {
        id: photoLoader
        source: "PhotoPicker.qml"
        onLoaded: item.bridge = Qt.binding(function () { return win.bridge })
    }

    StackLayout {
        anchors.fill: parent
        currentIndex: tabs.currentIndex

        // ── Chat ───────────────────────────────────────────────────────────
        Item {
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 12
                RowLayout {
                    Layout.fillWidth: true
                    ComboBox {
                        id: sectionBox
                        Layout.fillWidth: true
                        model: bridge ? bridge.sections : []
                        textRole: "name"
                        valueRole: "id"
                        currentIndex: {
                            if (!bridge) return 0
                            for (var i = 0; i < bridge.sections.length; i++)
                                if (bridge.sections[i].id === bridge.section) return i
                            return 0
                        }
                        onActivated: bridge.setSection(currentValue)
                    }
                    Button { text: "New chat"; flat: true; onClicked: bridge.newChat() }
                }
                ListView {
                    id: chatList
                    objectName: "chatList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 10
                    model: bridge ? bridge.messages : []
                    onCountChanged: positionViewAtEnd()
                    delegate: Item {
                        width: chatList.width
                        height: bubble.height
                        Rectangle {
                            id: bubble
                            readonly property bool mine: modelData.role === "user"
                            anchors.right: mine ? parent.right : undefined
                            width: mine ? Math.min(chatList.width * 0.8, said.implicitWidth + 24) : chatList.width
                            height: said.implicitHeight + (mine ? 20 : 8)
                            radius: 12
                            color: mine ? col("raised", "#262b39") : "transparent"
                            // a note (not an answer): a bar on the left, the words stay plain
                            Rectangle {
                                visible: !!modelData.note
                                width: 3; height: parent.height; color: col("warning", "#f07a3a")
                            }
                            Label {
                                id: said
                                x: bubble.mine ? 12 : (modelData.note ? 12 : 0)
                                y: bubble.mine ? 10 : 4
                                width: bubble.mine ? Math.min(chatList.width * 0.8 - 24, implicitWidth) : chatList.width - x
                                text: modelData.text === "" ? "…" : modelData.text
                                wrapMode: Text.Wrap
                                color: col("text", "#eceef3")
                                font.pixelSize: 16
                            }
                        }
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    TextField {
                        id: question
                        objectName: "question"
                        Layout.fillWidth: true
                        placeholderText: bridge && !bridge.aiOn ? "The AI is off on the Hub" : "Ask Prometheus…"
                        enabled: !(bridge && bridge.busy)
                        onAccepted: send.clicked()
                    }
                    Button {
                        id: send
                        text: bridge && bridge.busy ? "Stop" : "Send"
                        highlighted: true
                        onClicked: {
                            if (bridge.busy) { bridge.stop(); return }
                            bridge.ask(question.text); question.text = ""
                        }
                    }
                }
            }
        }

        // ── Walkie-talkie: a terminal, "[name]> text" ─────────────────────
        Item {
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 8
                Flickable {
                    id: walkieScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentHeight: walkieText.height
                    onContentHeightChanged: contentY = Math.max(0, contentHeight - height)
                    Label {
                        id: walkieText
                        objectName: "walkieLog"
                        width: walkieScroll.width
                        text: bridge ? bridge.walkieLog + (bridge.spinner ? "\n" + bridge.spinner : "") : ""
                        wrapMode: Text.Wrap
                        font.family: "monospace"
                        font.pixelSize: 15
                        color: col("text", "#eceef3")
                    }
                }
                Rectangle {
                    Layout.fillWidth: true
                    height: 48
                    radius: 10
                    color: col("card", "#1d212c")
                    border.color: col("line", "#2b3040")
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 12
                        anchors.rightMargin: 6
                        Label {
                            text: "[" + (bridge ? bridge.name : "phone") + "]>"
                            font.family: "monospace"
                            color: col("text_muted", "#aab0bd")
                        }
                        TextField {
                            id: walkieBox
                            objectName: "walkieBox"
                            Layout.fillWidth: true
                            font.family: "monospace"
                            background: Item {}
                            onTextEdited: bridge.typingNow()
                            onAccepted: { bridge.send(text); text = "" }
                        }
                    }
                }
            }
        }

        // ── Settings ─────────────────────────────────────────────────────────
        Flickable {
            contentHeight: settingsCol.implicitHeight + 32
            clip: true
            ColumnLayout {
                id: settingsCol
                x: 16; y: 16
                width: parent.width - 32
                spacing: 10
                Label { text: "The Hub"; font.pixelSize: 20 }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: col("text_muted", "#aab0bd")
                    text: "On the laptop: Settings › Phone and Hub shows a QR code. Scan it — or type the address, port and token below."
                }
                Button {
                    objectName: "scanButton"
                    Layout.fillWidth: true
                    text: "Scan the Hub's code"
                    highlighted: true
                    onClicked: win.openScanner()
                }
                RowLayout {
                    Layout.fillWidth: true
                    Button {
                        Layout.fillWidth: true
                        text: "From a photo"
                        flat: true
                        visible: photoLoader.status === Loader.Ready
                        onClicked: photoLoader.item.open()
                    }
                    Button {
                        objectName: "pasteButton"
                        Layout.fillWidth: true
                        text: "Paste the Hub link"
                        flat: true
                        onClicked: bridge.pasteLink()
                    }
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: col("text_muted", "#aab0bd")
                    text: "The Hub link is what the code says, written out (it starts prometheus://hub). On the laptop, Copy the Hub link and send it to yourself in any app; or let your phone's own camera read the code and copy what it shows. Then Paste the Hub link here."
                }
                Button {
                    objectName: "findButton"
                    Layout.fillWidth: true
                    text: "Find the Hub on this network"
                    flat: true
                    visible: bridge && bridge.token !== ""
                    onClicked: bridge.findHub()
                }
                Label {
                    objectName: "scanWords"
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    visible: text !== "" && !scanner.visible
                    text: bridge ? bridge.scanWords : ""
                    color: col("text_muted", "#aab0bd")
                }
                Label {
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    visible: bridge && bridge.addresses.length > 1
                    color: col("text_muted", "#aab0bd")
                    text: bridge ? "Ways to reach it: " + bridge.addresses.join(", ") + " — the phone uses whichever answers." : ""
                }
                Label { text: "Address" }
                TextField { id: hostBox; objectName: "hostBox"; Layout.fillWidth: true; text: bridge ? bridge.host : ""; placeholderText: "192.168.1.20"; inputMethodHints: Qt.ImhNoAutoUppercase }
                Label { text: "Port" }
                TextField { id: portBox; Layout.fillWidth: true; text: bridge ? String(bridge.port) : "8080"; inputMethodHints: Qt.ImhDigitsOnly }
                Label { text: "Token" }
                TextField { id: tokenBox; objectName: "tokenBox"; Layout.fillWidth: true; text: bridge ? bridge.token : ""; inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText }
                Label { text: "Your name (walkie-talkie)" }
                TextField { id: nameBox; Layout.fillWidth: true; text: bridge ? bridge.name : "phone" }
                Button {
                    objectName: "saveButton"
                    text: "Save and connect"
                    highlighted: true
                    onClicked: bridge.save(hostBox.text, parseInt(portBox.text) || 8080, tokenBox.text, nameBox.text)
                }
                Label {
                    Layout.fillWidth: true
                    Layout.topMargin: 8
                    wrapMode: Text.Wrap
                    color: col("text_muted", "#aab0bd")
                    text: "On another network (this phone's hotspot, a friend's WiFi) the laptop gets a new address; the phone looks for it by itself when the saved ones don't answer. Away from home: install Tailscale (free) on the laptop and this phone, signed in to the same account. The laptop's code then carries its Tailscale address too, and the phone switches to it when the WiFi one doesn't answer."
                }
                Label { text: "Theme"; font.pixelSize: 20; Layout.topMargin: 16 }
                ComboBox {
                    Layout.fillWidth: true
                    model: bridge ? bridge.themeLabels : []
                    currentIndex: bridge ? bridge.themeKeys.indexOf(bridge.theme) : 0
                    onActivated: bridge.setTheme(bridge.themeKeys[currentIndex])
                }
            }
        }
    }

    Rectangle {
        id: scanner
        objectName: "scanner"
        property string cameraWords: ""
        anchors.fill: parent
        visible: false
        color: "black"
        z: 10
        Loader {
            id: cameraLoader
            objectName: "cameraLoader"
            anchors.fill: parent
            active: scanner.visible && scanner.cameraWords === ""
            source: "Scanner.qml"
            onLoaded: {
                item.bridge = Qt.binding(function () { return win.bridge })
                item.running = Qt.binding(function () { return scanner.visible })
                bridge.watchSink(item.videoSink)
            }
            onActiveChanged: if (!active && bridge) bridge.stopScan()
        }
        // the words: what to do, or why the camera can't be used
        Rectangle {
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            height: scanCol.implicitHeight + 32
            color: col("surface", "#161922")
            ColumnLayout {
                id: scanCol
                x: 16; y: 16
                width: parent.width - 32
                spacing: 10
                Label {
                    objectName: "scannerWords"
                    Layout.fillWidth: true
                    wrapMode: Text.Wrap
                    color: col("text", "#eceef3")
                    text: {
                        if (scanner.cameraWords !== "") return scanner.cameraWords
                        if (cameraLoader.status === Loader.Error)
                            return "The camera can't be used in this copy of the app. Use a photo or screenshot of the code, or paste the Hub link."
                        if (cameraLoader.item && !cameraLoader.item.hasCamera)
                            return "This phone has no camera Prometheus can use. Use a photo or screenshot of the code, or paste the Hub link."
                        if (cameraLoader.item && cameraLoader.item.problem !== "")
                            return "Camera problem: " + cameraLoader.item.problem
                        return bridge ? bridge.scanWords : ""
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    Button {
                        Layout.fillWidth: true
                        text: "From a photo"
                        flat: true
                        visible: photoLoader.status === Loader.Ready
                        onClicked: photoLoader.item.open()
                    }
                    Button { Layout.fillWidth: true; text: "Paste the Hub link"; flat: true; onClicked: bridge.pasteLink() }
                    Button { objectName: "scanClose"; Layout.fillWidth: true; text: "Close"; onClicked: scanner.visible = false }
                }
            }
        }
    }
}
