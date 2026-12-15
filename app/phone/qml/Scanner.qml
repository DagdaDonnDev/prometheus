// The camera for the Hub's QR code. Loaded by App.qml through a Loader, so a phone (or a
// build) without Qt Multimedia only loses this page — App.qml then offers a photo or a
// pasted link instead. The bridge watches the viewfinder's frames (phone/bridge.py
// watchSink) and reads one at a time on a thread (core/hub/qr.py).
import QtQuick
import QtMultimedia

Item {
    id: root
    property QtObject bridge: null
    property bool running: false
    readonly property string problem: cam.errorString
    readonly property bool hasCamera: mediaDevices.videoInputs.length > 0
    // what the page draws on (tests feed frames to it when there's no camera)
    readonly property alias videoSink: view.videoSink

    MediaDevices { id: mediaDevices }
    Component.onCompleted: if (bridge) bridge.note("cameras found: " + mediaDevices.videoInputs.length)
    onBridgeChanged: if (bridge) bridge.note("cameras found: " + mediaDevices.videoInputs.length)

    CaptureSession {
        camera: Camera {
            id: cam
            active: root.running && root.hasCamera
            focusMode: Camera.FocusModeAuto
            // into the phone's log (adb logcat | grep -i prometheus) — what went wrong, if anything
            onErrorOccurred: function (error, errorString) {
                if (root.bridge) root.bridge.note("camera error " + error + ": " + errorString)
            }
            onActiveChanged: if (root.bridge) root.bridge.note("camera " + (active ? "on" : "off"))
        }
        videoOutput: view
    }

    VideoOutput {
        id: view
        objectName: "scannerView"
        anchors.fill: parent
        fillMode: VideoOutput.PreserveAspectCrop
    }

    // where to hold the code: a square outline in the middle (a border, no fill)
    Rectangle {
        width: Math.min(parent.width, parent.height) * 0.7
        height: width
        anchors.centerIn: parent
        color: "transparent"
        border.width: 3
        border.color: "white"
        radius: 12
        opacity: 0.8
    }
}
