# Building the phone app (Prometheus.apk)

The phone app is `app/phone/` — a small Qt Quick app that uses the laptop (the Hub,
Settings › Phone and Hub) over WiFi. It is built on Windows with WSL (Ubuntu 24.04),
by buildozer and python-for-android, with the kit in `app/packaging/android/`. The
same setup built MIMIC (DagdaDonn/DND5EAPP); its notes are the source of these rules.

## Once per computer
Double-click `app\packaging\android\first_time_setup.bat`. It installs Ubuntu in WSL
if needed (a restart, then run it again), then inside WSL `first_time_setup.sh`:
Linux packages, Python 3.11.9 (pyenv), buildozer + cython, Java 17, the Android SDK
(platform 33, build-tools 34.0.0) and NDK r28c in `~/.pyside6_android_deploy/`, the
debug key, and `setup_buildozer_spec.sh` — which downloads the PySide6 / shiboken6
6.11.2 Android wheels into `packaging/android/wheels/`, takes the three Qt jars (and
`Qt6AndroidMultimedia.jar` for the camera, when the wheel has it) out of the PySide6
wheel into `packaging/android/jars/`, and writes this computer's paths into
`app/phone/buildozer.spec`. The project's path must have no spaces.

## Each build
Double-click `app\packaging\android\clean_build_android.bat` (or in WSL:
`bash app/packaging/android/clean_build_android.sh`):
1. stops leftover buildozer / Gradle / aapt2 processes
2. clears the last build's outputs, keeps the compiled caches
3. pre-flight: runs `p4a_hook.py`'s Java patch on p4a's template and checks it
4. stages the phone app (`python tools/build_apk.py --stage /tmp/prometheus-phone-staging`)
5. `buildozer android release` (log in `/tmp/prometheus-phone-build-*.log`)
6. turns the `.aab` into `app/dist/Prometheus.apk` with bundletool, signed with
   `~/.android/debug.keystore`

First build 20–40 minutes (CPython, OpenSSL, sqlite, libffi are compiled); after that a
few minutes when only `.py` / `.qml` changed. Changing the hook or a recipe makes the
next one slow again.

Install: copy the APK to the phone and tap it (allow installing from unknown sources
once), or `adb install -r app/dist/Prometheus.apk`. Installing over an older copy keeps
its settings — only if it's signed with the same key.

## Rules (don't change these without a reason in front of you)
- **Pins:** Python 3.11, p4a `v2024.01.21` (`p4a.branch` — without it buildozer quietly
  re-clones master, which targets Python 3.14 and fails in the python3 recipe),
  PySide6/shiboken6 6.11.2 cp311 android_aarch64 wheels, NDK r28c.
- **Not `pyside6-android-deploy`:** on WSL `/mnt/c` paths it fails to read the spec it
  writes and silently builds a Kivy app that crashes on launch.
- **Never `buildozer android clean`**, never delete `.buildozer/`. After an interrupted
  build, delete only that component under `.buildozer/android/platform/build-*/build/other_builds/`.
- **The spec:** `p4a.bootstrap = qt`; `android.apptheme` NOT quoted; all three jars in
  `android.add_jars`, each once (plus `Qt6AndroidMultimedia.jar` when it's there);
  `android.qt_libs`, `--qt-libs` and the PySide6 recipe's modules must agree (Core Gui
  Network OpenGL Qml Quick QuickControls2).
- **The keyboard:** the hook adds `android:windowSoftInputMode="adjustResize"` to PythonActivity
  (`_patch_manifest_keyboard`) — p4a's Qt manifest says nothing, so Android could slide the
  whole screen up or cover the message box.
- **The camera (QR scanner):** Qt Multimedia is NOT in `qt_libs` (those are loaded at
  start — a problem there would stop the app opening). `phone/qml/Scanner.qml` imports
  QtMultimedia through a Loader, and `bridge.watchSink` imports `PySide6.QtMultimedia`
  when the scanner opens, so if anything about it is missing only the scanner says it
  can't be used. For it to work the hook keeps `libQt6Multimedia*.so` and FFmpeg's
  `libav*.so` (it used to drop them), the spec asks for `android.permission.CAMERA`, and
  the multimedia jar goes in `add_jars`. Already set up before this? Run
  `setup_buildozer_spec.bat` once more — it fetches the jar.
- **The identity:** `package.name = prometheus`, `package.domain = org.prometheus`, and
  the signing key. Changing any of them means the phone treats it as another app. Never
  commit a keystore (`.gitignore` refuses `*.keystore`, `*.jks`); back
  `~/.android/debug.keystore` up — a new computer needs it, or uninstall the old app
  first.

## The app's own rules (phone/)
- `QQuickStyle.setStyle("Material")` before the QGuiApplication; a Qt message handler
  first thing (a QML error is otherwise a silent instant exit); `rootObjects()` checked.
- The bridge is set on the window as a property AFTER loading (not setContextProperty).
- Only pure-Python code goes in: phone/ and core/hub/client.py, spinners.py, net.py, qr.py
  (the QR reader — no zbar, no numpy), core/app/calc.py, core/ai/app_tools.py (`tools/build_apk.py STAGE_FILES`) — each imports
  only the standard library. Anything else needs its own p4a recipe.
- Data lives in the app's private folder (`ANDROID_PRIVATE`): settings.json, chats.json.
- After changing a theme or the icon: `python tools/build_apk.py --themes` and `--icons`
  on a computer with PySide6, and commit phone/themes.json and packaging/android/.

## When it misbehaves on the phone
Run `adb logcat | grep -iE "python|qt|prometheus"` and read (or send) the output — don't
guess. The app prints `[Prometheus]` lines.

| What you see | Cause / fix |
|---|---|
| Crash on launch, build "succeeded" | `libc++_shared.so` missing: the hook's `before_apk_build` didn't run |
| `SIGSEGV fault addr 0x0` in `QJniEnvironment::getJniEnv()` | Qt6Core not loaded first: hook patch 2 |
| Java: `cannot find symbol … setEnvironmentVariable` | hook patch 1 didn't run |
| Java: `package org.qtproject.qt.android.bindings does not exist` | `android.add_jars` missing, wrong or duplicated |
| Runtime `JNI_ERR` from `libQt6Quick` | `Qt6AndroidQuick.jar` missing |
| Gradle fails at `processDebugMainManifest` | `android.apptheme` is quoted |
| A patch fails inside the `python3` recipe / `git clone -b master` in the log | `p4a.branch = v2024.01.21` missing |
| `Cython (cython) not found` | `~/.local/bin` not on PATH (the build script fixes it for its own Python) |
| `ModuleNotFoundError` on the phone | that module isn't in `tools/build_apk.py STAGE_FILES` |
| Black screen, `dlopen failed … PythonActivity` | `startApplication` arguments swapped: hook patch 3 |
| Scanner: "The camera can't be used in this copy of the app" | QtMultimedia's QML module didn't load — look for `QtMultimedia` in logcat (a missing `libQt6Multimedia*` / `libav*`, or the jar) |
| Scanning from the camera or a photo fails | logcat's `[Prometheus] scan:` lines say each step: cameras found, camera on/errors, the first frame, frame size, each read (size, time, code or not), a photo's size and how it opened |
| Scanner: black, nothing read | camera permission refused (Android Settings › Apps › Prometheus), or no frames: `Qt6AndroidMultimedia.jar` missing |
| Exits at once, nothing useful in logcat | a QML error: look for `[Prometheus][QT-` lines |
| `compileall` fails under `lib2to3/tests/` | the hook adds it to `blacklist.txt` |
| `AAPT2 … Daemon startup failed` | usually passing on WSL `/mnt/c` paths: run again, or `./gradlew --stop` in the dist folder |
| "App not installed" over an older copy | signed with a different key: uninstall the old one first |
