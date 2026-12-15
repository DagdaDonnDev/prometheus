// Prometheus on the phone: Chat (the Hub's AI), Walkie (texting the laptop, AI off),
// Settings. Colours come from the theme the phone picked (bridge.colors, written from
// the desktop's ui/theme.py). House rules: colour never on text (status is a dot, notes
// get a bar), no pills, plain short words, touch targets at least 48 high.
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
    // a light theme (light, contrast light, cassette) gets Material's light menus and dialogs
    function isLight(hex) {
        if (!hex || hex.length < 7) return false
        var r = parseInt(hex.substr(1, 2), 16), g = parseInt(hex.substr(3, 2), 16), b = parseInt(hex.substr(5, 2), 16)
        return (0.299 * r + 0.587 * g + 0.114 * b) > 150
    }
    readonly property bool light: isLight(col("bg", "#11131a"))

    Material.theme: light ? Material.Light : Material.Dark
    Material.accent: col("accent", "#f0a500")
    Material.background: col("bg", "#11131a")
    Material.foreground: col("text", "#eceef3")
    Material.primary: col("surface", "#161922")
    color: col("bg", "#11131a")

    // ── Android's back button: close the scanner, then go back to Chat, then leave ──
    onClosing: function (close) {
        if (Qt.platform.os !== "android") return
        if (scanner.visible) { scanner.visible = false; close.accepted = false }
        else if (tabs.currentIndex !== 0) { tabs.currentIndex = 0; close.accepted = false }
    }

    // ── Pieces used on every page ─────────────────────────────────────────
    // A card: the page's raised box with a thin line round it
    component Card: Rectangle {
        default property alias content: inner.data
        property alias spacing: inner.spacing
        Layout.fillWidth: true
        implicitHeight: inner.implicitHeight + 28
        radius: 12
        color: col("card", "#1d212c")
        border.color: col("line", "#2b3040")
        ColumnLayout {
            id: inner
            x: 14; y: 14
            width: parent.width - 28
            spacing: 10
        }
    }
    // A note: plain words with a bar on the left (warning colour on the bar, never the words)
    component Note: Rectangle {
        property alias text: words.text
        property string tone: "warning"
        Layout.fillWidth: true
        implicitHeight: words.implicitHeight + 20
        radius: 8
        color: col("card", "#1d212c")
        border.color: col("line", "#2b3040")
        Rectangle { width: 3; height: parent.height - 12; y: 6; x: 0; radius: 2; color: col(tone, "#f07a3a") }
        Label {
            id: words
            x: 14; y: 10
            width: parent.width - 24
            wrapMode: Text.Wrap
            color: col("text", "#eceef3")
            font.pixelSize: 14
        }
    }
    // The main button on a screen: drawn here (accent fill, its own text colour) so it
    // looks the same in every theme and on every phone
    component Primary: Button {
        id: pb
        implicitHeight: 52
        font.pixelSize: 16
        font.bold: true
        contentItem: Label {
            text: pb.text
            font: pb.font
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            color: pb.enabled ? col("on_accent", "#10121a") : col("text_muted", "#aab0bd")
        }
        background: Rectangle {
            radius: 12
            color: !pb.enabled ? col("line", "#2b3040")
                   : pb.down ? Qt.darker(col("accent_fill", "#f0a500"), 1.15) : col("accent_fill", "#f0a500")
        }
    }
    component Heading: Label {
        font.pixelSize: 17
        font.bold: true
        color: col("text", "#eceef3")
        Layout.topMargin: 6
    }
    component Hint: Label {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        color: col("text_muted", "#aab0bd")
        font.pixelSize: 13
    }
    // The page tabs: the chosen one has the accent BAR under it; labels stay in the text colour
    component PageTab: TabButton {
        id: tab
        property bool dot: false
        implicitHeight: 56
        contentItem: Item {
            Label {
                id: tabWords
                anchors.centerIn: parent
                text: tab.text
                color: col("text", "#eceef3")
                font.pixelSize: 15
                font.bold: tab.checked
            }
            Rectangle {                          // something new on this page
                visible: tab.dot
                width: 8; height: 8; radius: 4
                color: col("accent", "#f0a500")
                anchors.left: tabWords.right; anchors.leftMargin: 6
                anchors.verticalCenter: tabWords.verticalCenter
            }
        }
    }
    // The box you type in, with its send button (Chat and Walkie)
    component Composer: Rectangle {
        id: comp
        property alias field: box
        property alias buttonText: go.text
        property bool mono: false
        property string prompt: ""
        property string placeholder: ""
        signal sent(string text)
        signal edited()
        Layout.fillWidth: true
        implicitHeight: Math.max(56, box.implicitHeight + 16)
        radius: 14
        color: col("card", "#1d212c")
        border.color: box.activeFocus ? col("line_strong", "#3a4052") : col("line", "#2b3040")
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 6
            spacing: 8
            Label {
                visible: comp.prompt !== ""
                text: comp.prompt
                font.family: "monospace"
                color: col("text_muted", "#aab0bd")
                font.pixelSize: 15
            }
            TextArea {
                id: box
                Layout.fillWidth: true
                Layout.maximumHeight: 120
                wrapMode: TextArea.Wrap
                font.pixelSize: 16
                font.family: comp.mono ? "monospace" : font.family
                color: col("text", "#eceef3")
                background: Item {}
                topPadding: 14; bottomPadding: 14
                onTextChanged: comp.edited()
                // Enter sends; Shift+Enter is a new line (a phone keyboard's return also sends)
                Keys.onReturnPressed: function (e) {
                    if (e.modifiers & Qt.ShiftModifier) { e.accepted = false; return }
                    comp.sent(box.text)
                }
                Keys.onEnterPressed: comp.sent(box.text)
            }
            Primary {
                id: go
                implicitHeight: 44
                implicitWidth: Math.max(76, contentItem.implicitWidth + 28)
                onClicked: comp.sent(box.text)
            }
        }
        Label {                                   // the placeholder, where the words start
            parent: box
            visible: box.text === "" && !box.activeFocus
            text: comp.placeholder
            x: box.leftPadding
            y: box.topPadding
            color: col("text_muted", "#aab0bd")
            font.pixelSize: 16
        }
    }

    // ── Top: who it's talking to, and how ─────────────────────────────────
    header: Rectangle {
        height: 60
        color: col("surface", "#161922")
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: col("line", "#2b3040") }
        MouseArea {                              // tap: ask the Hub again now
            anchors.fill: parent
            onClicked: if (bridge) bridge.check()
        }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 12
            Rectangle {
                objectName: "statusDot"
                width: 12; height: 12; radius: 6
                color: bridge && bridge.connected ? col("confirm", "#4cb36a") : "transparent"
                border.color: bridge && bridge.connected ? col("confirm", "#4cb36a") : col("text_muted", "#aab0bd")
                border.width: 2
            }
            ColumnLayout {
                Layout.fillWidth: true
                spacing: 0
                Label {
                    text: bridge && bridge.connected && bridge.hubName ? bridge.hubName : "Prometheus"
                    font.pixelSize: 17
                    font.bold: true
                    color: col("text", "#eceef3")
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
                Label {
                    objectName: "statusText"
                    Layout.fillWidth: true
                    text: bridge ? bridge.status : ""
                    color: col("text_muted", "#aab0bd")
                    elide: Text.ElideRight
                    font.pixelSize: 13
                }
            }
            BusyIndicator {
                running: bridge && bridge.busy
                visible: running
                implicitWidth: 28; implicitHeight: 28
            }
        }
    }

    footer: TabBar {
        id: tabs
        objectName: "tabs"
        visible: !scanner.visible
        Material.background: col("surface", "#161922")
        onCurrentIndexChanged: if (bridge) bridge.setWalkieOpen(currentIndex === 1)
        PageTab { text: "Chat" }
        PageTab { text: "Walkie"; dot: bridge ? bridge.walkieUnread > 0 : false }
        PageTab { text: "Settings" }
    }

    // ── The scanner: the whole screen over the pages ─────────────────────
    function openScanner() {
        var allowed = bridge.cameraAllowed()
        if (allowed === "ask") { bridge.askCamera(); return }      // cameraAnswered opens it
        scanner.cameraWords = allowed === "denied"
            ? "The camera isn't allowed for Prometheus (Android Settings › Apps). Use a photo or screenshot of the code, or paste the Hub link instead."
            : ""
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
        function onToast(words) { toast.show(words) }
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
                anchors.margins: 12
                spacing: 10
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    ComboBox {
                        id: sectionBox
                        Layout.fillWidth: true
                        Layout.preferredHeight: 48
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
                    Button {
                        text: "New chat"
                        flat: true
                        Layout.preferredHeight: 48
                        enabled: bridge && !bridge.busy && chatList.count > 0
                        onClicked: bridge.newChat()
                    }
                }
                Note {
                    visible: bridge && !bridge.connected && !bridge.busy
                    text: bridge && bridge.host === "" ? "Not set up yet — Settings › Scan the Hub's code."
                                                       : "The Hub isn't answering. Sums still work here; questions wait for it."
                }
                ListView {
                    id: chatList
                    objectName: "chatList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    spacing: 14
                    model: bridge ? bridge.messages : []
                    onCountChanged: Qt.callLater(positionViewAtEnd)
                    onModelChanged: Qt.callLater(positionViewAtEnd)
                    // empty: what this is, and a few things to try
                    ColumnLayout {
                        visible: chatList.count === 0
                        anchors.centerIn: parent
                        width: parent.width - 24
                        spacing: 10
                        Label {
                            Layout.fillWidth: true
                            horizontalAlignment: Text.AlignHCenter
                            text: "Ask the Hub"
                            font.pixelSize: 20
                            font.bold: true
                            color: col("text", "#eceef3")
                        }
                        Hint {
                            horizontalAlignment: Text.AlignHCenter
                            text: "Answers come from the laptop's library and AI, written as they arrive. The chat shows on the laptop too."
                        }
                        Repeater {
                            model: bridge && bridge.connected ? ["How do I make water safe to drink?", "What are the signs of hypothermia?",
                                    "How do I start a fire without matches?"] : []
                            delegate: Button {
                                Layout.fillWidth: true
                                text: modelData
                                flat: true
                                onClicked: bridge.ask(modelData)
                            }
                        }
                    }
                    delegate: Item {
                        id: row
                        width: chatList.width
                        height: bubble.height
                        readonly property bool mine: modelData.role === "user"
                        readonly property bool writing: !mine && bridge && bridge.busy && index === chatList.count - 1
                                                        && bridge.liveSection === bridge.section
                        readonly property string words: writing ? bridge.liveText : modelData.text
                        Rectangle {
                            id: bubble
                            anchors.right: row.mine ? parent.right : undefined
                            width: row.mine ? Math.min(chatList.width * 0.82, said.implicitWidth + 28) : chatList.width
                            height: said.implicitHeight + (row.mine ? 22 : 10)
                            radius: 16
                            color: row.mine ? col("raised", "#262b39") : "transparent"
                            // a note (not an answer): a bar on the left, the words stay plain
                            Rectangle {
                                visible: !!modelData.note
                                width: 3; height: parent.height; radius: 2; color: col("warning", "#f07a3a")
                            }
                            Label {
                                id: said
                                x: row.mine ? 14 : (modelData.note ? 14 : 2)
                                y: row.mine ? 11 : 5
                                width: row.mine ? Math.min(chatList.width * 0.82 - 28, implicitWidth) : chatList.width - x
                                text: row.words === "" ? "Thinking…" : row.words
                                // answers are written in Markdown (bold, lists); what you typed stays as typed
                                textFormat: row.mine || row.words === "" ? Text.PlainText : Text.MarkdownText
                                wrapMode: Text.Wrap
                                color: row.words === "" ? col("text_muted", "#aab0bd") : col("text", "#eceef3")
                                font.pixelSize: 16
                                lineHeight: 1.15
                                onLinkActivated: function (link) { Qt.openUrlExternally(link) }
                            }
                            MouseArea {                  // press and hold: copy it
                                anchors.fill: parent
                                onPressAndHold: bridge.copy(row.words)
                            }
                        }
                    }
                    onContentHeightChanged: if (atYEnd || (bridge && bridge.busy)) positionViewAtEnd()
                    ScrollIndicator.vertical: ScrollIndicator {}
                }
                Connections {
                    target: bridge
                    function onLiveChanged() { if (chatList.atYEnd || bridge.busy) chatList.positionViewAtEnd() }
                }
                Composer {
                    id: ask
                    buttonText: bridge && bridge.busy ? "Stop" : "Send"
                    placeholder: bridge && !bridge.aiOn ? "The AI is off on the Hub" : "Ask Prometheus…"
                    field.objectName: "question"
                    onSent: function (text) {
                        if (bridge.busy) { bridge.stop(); return }
                        if (text.trim() === "") return
                        bridge.ask(text); field.text = ""
                    }
                }
            }
        }

        // ── Walkie-talkie: a terminal, "[name]> text" ─────────────────────
        Item {
            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 12
                spacing: 10
                Note {
                    visible: bridge && !bridge.connected
                    text: "The Hub isn't answering — messages wait here and send when it's back."
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    radius: 12
                    color: col("card", "#1d212c")
                    border.color: col("line", "#2b3040")
                    Flickable {
                        id: walkieScroll
                        anchors.fill: parent
                        anchors.margins: 12
                        clip: true
                        contentHeight: walkieText.height
                        onContentHeightChanged: contentY = Math.max(0, contentHeight - height)
                        Label {
                            id: walkieText
                            objectName: "walkieLog"
                            width: walkieScroll.width
                            text: bridge ? (bridge.walkieLog + (bridge.spinner ? "\n" + bridge.spinner : ""))
                                         : ""
                            wrapMode: Text.Wrap
                            font.family: "monospace"
                            font.pixelSize: 15
                            lineHeight: 1.2
                            color: col("text", "#eceef3")
                        }
                        Hint {
                            visible: walkieText.text === ""
                            width: walkieScroll.width
                            text: "Text the person at the laptop — no AI, nothing to wait for. Their messages type themselves out here."
                        }
                        ScrollIndicator.vertical: ScrollIndicator {}
                    }
                }
                Composer {
                    mono: true
                    prompt: "[" + (bridge ? bridge.name : "phone") + "]>"
                    buttonText: "Send"
                    placeholder: "Message the laptop"
                    field.objectName: "walkieBox"
                    onEdited: if (bridge && field.text !== "") bridge.typingNow()
                    onSent: function (text) {
                        if (text.trim() === "") return
                        bridge.send(text); field.text = ""
                    }
                }
            }
        }

        // ── Settings ─────────────────────────────────────────────────────────
        Flickable {
            contentHeight: settingsCol.implicitHeight + 32
            clip: true
            ScrollIndicator.vertical: ScrollIndicator {}
            ColumnLayout {
                id: settingsCol
                x: 12; y: 12
                width: parent.width - 24
                spacing: 12

                // The Hub: scan it (or the other ways in)
                Card {
                    Heading { text: "The Hub"; Layout.topMargin: 0 }
                    Hint {
                        text: bridge && bridge.connected ? "Connected. To change Hub, scan its code again."
                              : "On the laptop: Settings › Phone and Hub shows a QR code. Scan it and the phone has everything it needs."
                    }
                    Primary {
                        objectName: "scanButton"
                        Layout.fillWidth: true
                        text: "Scan the Hub's code"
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
                    Button {
                        objectName: "findButton"
                        Layout.fillWidth: true
                        text: "Find the Hub on this network"
                        flat: true
                        visible: bridge && bridge.token !== ""
                        onClicked: bridge.findHub()
                    }
                    Note {
                        objectName: "scanWords"
                        tone: "accent"
                        visible: text !== "" && !scanner.visible
                        text: bridge ? bridge.scanWords : ""
                    }
                    Hint {
                        visible: bridge && bridge.addresses.length > 1
                        text: bridge ? "Ways to reach it: " + bridge.addresses.join(", ") + " — the phone uses whichever answers." : ""
                    }
                }

                // Typing it in (folded away once a code has filled it)
                Card {
                    id: manual
                    property bool open: bridge ? bridge.token === "" : true
                    RowLayout {
                        Layout.fillWidth: true
                        Heading { text: "Type it in instead"; Layout.topMargin: 0; Layout.fillWidth: true }
                        Button {
                            text: manual.open ? "Hide" : "Show"
                            flat: true
                            onClicked: manual.open = !manual.open
                        }
                    }
                    Hint {
                        visible: manual.open
                        text: "The Hub link is the code's text, starting prometheus://hub — the laptop's Copy the Hub link gives it; send it to yourself and use Paste the Hub link above. Or type the three things the laptop shows:"
                    }
                    GridLayout {
                        visible: manual.open
                        Layout.fillWidth: true
                        columns: 1
                        rowSpacing: 4
                        Label { text: "Address"; color: col("text_muted", "#aab0bd") }
                        TextField { id: hostBox; objectName: "hostBox"; Layout.fillWidth: true; text: bridge ? bridge.host : ""; placeholderText: "192.168.1.20"; inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhUrlCharactersOnly }
                        Label { text: "Port"; color: col("text_muted", "#aab0bd") }
                        TextField { id: portBox; Layout.fillWidth: true; text: bridge ? String(bridge.port) : "8080"; inputMethodHints: Qt.ImhDigitsOnly }
                        Label { text: "Token"; color: col("text_muted", "#aab0bd") }
                        TextField { id: tokenBox; objectName: "tokenBox"; Layout.fillWidth: true; text: bridge ? bridge.token : ""; inputMethodHints: Qt.ImhNoAutoUppercase | Qt.ImhNoPredictiveText | Qt.ImhSensitiveData }
                    }
                    Primary {
                        objectName: "saveButton"
                        visible: manual.open
                        Layout.fillWidth: true
                        text: "Save and connect"
                        onClicked: bridge.save(hostBox.text, parseInt(portBox.text) || 8080, tokenBox.text, bridge.name)
                    }
                }

                // You and the look
                Card {
                    Heading { text: "You"; Layout.topMargin: 0 }
                    Label { text: "Your name in the walkie-talkie"; color: col("text_muted", "#aab0bd") }
                    TextField {
                        id: nameBox
                        Layout.fillWidth: true
                        text: bridge ? bridge.name : "phone"
                        onEditingFinished: bridge.setName(text)
                    }
                    Label { text: "Theme (the same ones as the laptop)"; color: col("text_muted", "#aab0bd") }
                    ComboBox {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 48
                        model: bridge ? bridge.themeLabels : []
                        currentIndex: bridge ? bridge.themeKeys.indexOf(bridge.theme) : 0
                        onActivated: bridge.setTheme(bridge.themeKeys[currentIndex])
                    }
                }

                // Other networks
                Card {
                    Heading { text: "Away from home"; Layout.topMargin: 0 }
                    Hint {
                        text: "On another network — this phone's hotspot, a friend's WiFi — the laptop has a new address. The Hub says where it is and the phone finds it by itself."
                    }
                    Hint {
                        text: "Over the internet: install Tailscale (free) on the laptop and this phone, signed in to the same account, then scan the code again. The phone switches to it when the WiFi doesn't answer."
                    }
                }
            }
        }
    }

    // ── A short line at the bottom ("Copied") ─────────────────────────────
    Rectangle {
        id: toast
        function show(words) { toastWords.text = words; opacity = 1; toastTimer.restart() }
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 96
        width: toastWords.implicitWidth + 32
        height: 40
        radius: 20
        color: col("raised", "#262b39")
        border.color: col("line_strong", "#3a4052")
        opacity: 0
        z: 20
        Behavior on opacity { NumberAnimation { duration: 150 } }
        Label { id: toastWords; anchors.centerIn: parent; color: col("text", "#eceef3"); font.pixelSize: 14 }
        Timer { id: toastTimer; interval: 1600; onTriggered: toast.opacity = 0 }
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
                    font.pixelSize: 15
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
