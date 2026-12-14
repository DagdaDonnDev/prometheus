// "From a photo": the phone's own picker (a photo or a screenshot of the code). Loaded
// through a Loader too — without Qt Quick Dialogs the button just isn't offered.
import QtQuick
import QtQuick.Dialogs

FileDialog {
    property QtObject bridge: null
    title: "A photo of the Hub's code"
    nameFilters: ["Pictures (*.png *.jpg *.jpeg *.webp *.bmp)"]
    onAccepted: if (bridge) bridge.scanFile(selectedFile.toString())
}
