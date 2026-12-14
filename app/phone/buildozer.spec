[app]
# Prometheus on the phone: the Spoke (phone/), asking the Hub (the laptop) over WiFi.
# Built by packaging/android/clean_build_android.sh. The lines marked (machine) are
# written by packaging/android/setup_buildozer_spec.sh on the build computer — run it
# once there. Rules: app/docs/android_build.md (don't change the pins).

title = Prometheus
# The app's identity on Android: changing either after the first install makes it a
# different app (the phone keeps both). Signing key: ~/.android/debug.keystore.
package.name = prometheus
package.domain = org.prometheus

# (machine) the app folder
source.dir = /mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app
source.include_exts = py,qml,png,jpg,svg,json
source.include_patterns = phone/**,core/hub/**,core/app/calc.py,core/ai/app_tools.py
source.exclude_dirs = .git,build,dist,.buildozer,bin,memory,models,map,knowledge_base,voices,ollama,runtime,piper,tests
source.exclude_patterns = *.whl,*.pyc,*.pyo,buildozer.spec,buildozer.spec.*

version = 1.0.0
requirements = python3,shiboken6,PySide6

orientation = portrait
fullscreen = 0

android.api = 33
android.minapi = 21
android.ndk_api = 21
# (machine)
android.sdk_path = /home/eobrien/.pyside6_android_deploy/android-sdk
# (machine)
android.ndk_path = /home/eobrien/.pyside6_android_deploy/android-ndk/android-ndk-r28c
android.archs = arm64-v8a
android.allow_backup = True

# The Hub over the network; the camera only to scan the Hub's QR code (asked the first time).
# No storage (a photo comes through Android's own picker), no location.
android.permissions = android.permission.INTERNET,android.permission.ACCESS_NETWORK_STATE,android.permission.CAMERA

# NOT quoted: quotes make invalid manifest XML and Gradle fails at processDebugMainManifest
android.apptheme = @android:style/Theme.NoTitleBar
# (machine)
android.icon = /mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/icon.png

# The Qt bootstrap, not Kivy's SDL2 (which crashes on launch)
p4a.bootstrap = qt

# Pinned: p4a master targets Python 3.14 and its python3 patches fail. buildozer re-clones
# from the branch named here on every run — without this line it silently goes to master.
p4a.branch = v2024.01.21

# (machine) the recipes that unpack the PySide6/shiboken6 wheels (packaging/android/recipes)
p4a.local_recipes = /mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/recipes

# The Qt modules the phone uses — keep in step with --qt-libs below and the PySide6 recipe
android.qt_libs = Quick,Core,Qml,Gui,QuickControls2,OpenGL,Network

p4a.setup_py = false

# (machine) packaging/android/p4a_hook.py: libc++_shared.so + every Qt .so flattened into
# libs/, the PythonActivity.java patches Qt 6.11 needs, the adaptive and per-theme icons
p4a.hook = /mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/p4a_hook.py

# (machine) all three, each once: missing either of the first two fails the Java compile,
# missing Qt6AndroidQuick.jar fails only at run time (JNI_ERR), a duplicate breaks Gradle
android.add_jars = /mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/jars/Qt6Android.jar,/mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/jars/Qt6AndroidBindings.jar,/mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/jars/Qt6AndroidQuick.jar,/mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/jars/Qt6AndroidMultimedia.jar

# --private: the staged phone app (tools/build_apk.py --stage); --icon matches android.icon
p4a.extra_args = --private=/tmp/prometheus-phone-staging --load-local-libs=plugins_platforms_qtforandroid --qt-libs=Quick,Core,Qml,Gui,QuickControls2,OpenGL,Network --icon=/mnt/c/Users/OBRIET/Dev/Projects/Extra/SURVIVAL/prometheus/app/packaging/android/icon.png

[buildozer]
log_level = 2
warn_on_root = 0
