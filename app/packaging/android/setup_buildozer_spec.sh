#!/usr/bin/env bash
# One-time (re-runnable) setup: finds the Android SDK/NDK, the PySide6
# wheels and the Qt Android jars, and writes their paths -- and the p4a
# recipes' and hook's -- into app/phone/buildozer.spec. Run from
# WSL, or double-click setup_buildozer_spec.bat next to this file (a new
# computer's first_time_setup.sh runs it at the end).
#
# Only the machine-specific path lines are touched: source.dir,
# android.sdk_path, android.ndk_path, p4a.local_recipes, p4a.hook,
# android.add_jars, android.icon and --icon= inside p4a.extra_args.
# Everything else (p4a.branch especially) is left alone. Paths the spec
# already has are kept if they still exist.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
SPEC="$ROOT/phone/buildozer.spec"
WHEELS="$ROOT/packaging/android/wheels"
RECIPES="$ROOT/packaging/android/recipes"
JAR_DIR="$ROOT/packaging/android/jars"

PYSIDE_VER="6.11.2"
WHEEL_TAG="cp311-cp311-android_aarch64"
# the files in wheels/ (committed), by the names the recipes in recipes/
# unpack -- a new PySide6 version means new wheels and those two names
PYSIDE_WHL="pyside6-$PYSIDE_VER-$PYSIDE_VER-$WHEEL_TAG.whl"
SHIB_WHL="shiboken6-$PYSIDE_VER-$PYSIDE_VER-$WHEEL_TAG.whl"
PYSIDE_URL="https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-$PYSIDE_VER-$PYSIDE_VER-$WHEEL_TAG.whl"
SHIB_URL="https://download.qt.io/official_releases/QtForPython/shiboken6/shiboken6-$PYSIDE_VER-$PYSIDE_VER-$WHEEL_TAG.whl"
JARS=(Qt6Android.jar Qt6AndroidBindings.jar Qt6AndroidQuick.jar)
# The camera (Settings › Scan the Hub's code) needs Qt Multimedia's Java side too. Taken
# from the wheel when it has it; without it the build still works, only the camera page
# says it can't be used (a photo or a pasted link still do the job).
OPTIONAL_JARS=(Qt6AndroidMultimedia.jar)

die() { echo "ERROR: $*" >&2; exit 1; }
spec_value() {
    sed -nE "s/^$1[[:space:]]*=[[:space:]]*//p" "$SPEC" | head -1 | tr -d '\r' | sed 's/[[:space:]]*$//'
}
# Same lookup as clean_build_android.sh: pyenv's PATH setup normally only
# runs for interactive shells.
find_python311() {
    local root="${PYENV_ROOT:-$HOME/.pyenv}" c
    # Each candidate is test-run: a pyenv shim can exist yet fail
    # ("pyenv: python3.11: command not found") if 3.11 isn't selected.
    for c in "$(command -v python3.11 2>/dev/null)" "$root"/versions/3.11*/bin/python3.11 \
             "$root/shims/python3.11" /usr/local/bin/python3.11 /usr/bin/python3.11; do
        [ -n "$c" ] && [ -x "$c" ] && "$c" -c 'import sys' >/dev/null 2>&1 \
            && { echo "$c"; return; }
    done
    return 1
}
first_dir() {
    local d
    for d in "$@"; do
        [ -n "$d" ] && [ -d "$d" ] && { echo "$d"; return; }
    done
    return 1
}
has_jars() {
    local j
    for j in "${JARS[@]}"; do [ -f "$1/$j" ] || return 1; done
}

echo "=== Prometheus buildozer.spec setup ==="
echo "Project: $ROOT"
echo "Spec:    $SPEC"
[ -f "$SPEC" ] || die "buildozer.spec not found (expected app/phone/buildozer.spec)"

echo
echo "[0/6] Python 3.11 + buildozer"
PY="$(find_python311)" || die "python3.11 not found. Install with: pyenv install 3.11.9 && pyenv global 3.11.9"
echo "  Python:    $PY ($("$PY" --version 2>&1))"
BZ="$("$PY" -m buildozer --version 2>/dev/null | head -1 || true)"
[ -n "$BZ" ] || die "buildozer not installed for $PY. Run: $PY -m pip install --user buildozer cython"
echo "  $BZ"

echo "[1/6] Android SDK"
SDK="$(first_dir "$(spec_value 'android\.sdk_path')" \
                 "$HOME/.pyside6_android_deploy/android-sdk" \
                 "${ANDROID_HOME:-}" "${ANDROID_SDK_ROOT:-}" "${ANDROIDSDK:-}")" \
    || die "Android SDK not found in the spec, ~/.pyside6_android_deploy/android-sdk, \$ANDROID_HOME, \$ANDROID_SDK_ROOT or \$ANDROIDSDK"
echo "  $SDK"

echo "[2/6] Android NDK"
NDK="$(first_dir "$(spec_value 'android\.ndk_path')" \
                 "$HOME/.pyside6_android_deploy/android-ndk/android-ndk-r28c" \
                 "${ANDROIDNDK:-}" "${ANDROID_NDK_HOME:-}" \
                 $(ls -d "$HOME"/.pyside6_android_deploy/android-ndk/*/ 2>/dev/null | sed 's#/$##'))" \
    || die "Android NDK not found in the spec, ~/.pyside6_android_deploy/android-ndk/, \$ANDROIDNDK or \$ANDROID_NDK_HOME"
echo "  $NDK"

echo "[3/6] PySide6/Shiboken6 wheels and their p4a recipes"
mkdir -p "$WHEELS"
fetch() {  # fetch <file in wheels/> <url> -- a missing wheel is downloaded
    if [ -f "$WHEELS/$1" ]; then echo "  found wheels/$1"; return; fi
    echo "  downloading $1"
    curl -fL --retry 3 -o "$WHEELS/$1.part" "$2" && mv "$WHEELS/$1.part" "$WHEELS/$1" \
        || die "download failed: $2 -- download it manually into $WHEELS as $1"
}
fetch "$PYSIDE_WHL" "$PYSIDE_URL"
fetch "$SHIB_WHL" "$SHIB_URL"
# the recipes (they unpack the wheels rather than compile them) are in git
# and find their wheel in wheels/ themselves; p4a.local_recipes points at them
for NAME in PySide6 shiboken6; do
    [ -f "$RECIPES/$NAME/__init__.py" ] || die "packaging/android/recipes/$NAME/ is missing -- it's in git"
    echo "  found recipes/$NAME"
done

echo "[4/6] Qt Android jars (${JARS[*]} ${OPTIONAL_JARS[*]})"
missing_optional=0
for j in "${OPTIONAL_JARS[@]}"; do [ -f "$JAR_DIR/$j" ] || missing_optional=1; done
if has_jars "$JAR_DIR" && [ "$missing_optional" = 0 ]; then
    echo "  found them"
else
    echo "  taking them out of the PySide6 wheel"
    mkdir -p "$JAR_DIR"
    "$PY" - "$WHEELS/$PYSIDE_WHL" "$JAR_DIR" "${JARS[@]}" "${OPTIONAL_JARS[@]}" <<'EOF'
import sys, zipfile
from pathlib import Path
whl, out, wanted = sys.argv[1], Path(sys.argv[2]), set(sys.argv[3:])
with zipfile.ZipFile(whl) as z:
    for name in z.namelist():
        if Path(name).name in wanted and "/jar/" in name:
            (out / Path(name).name).write_bytes(z.read(name))
EOF
    has_jars "$JAR_DIR" || die "the wheel didn't contain all of ${JARS[*]}"
fi
USE_JARS=("${JARS[@]}")
for j in "${OPTIONAL_JARS[@]}"; do
    if [ -f "$JAR_DIR/$j" ]; then
        USE_JARS+=("$j")
    else
        echo "  NOTE: $j isn't in the wheel -- the phone's camera scanner won't work (photo/paste still do)"
    fi
done
echo "  $JAR_DIR"

echo "[5/6] Updating buildozer.spec"
BACKUP="$SPEC.bak.$(date +%s)"
cp "$SPEC" "$BACKUP"
"$PY" - "$SPEC" "$ROOT" "$SDK" "$NDK" "$JAR_DIR" "${USE_JARS[@]}" <<'EOF'
import re, sys
spec, root, sdk, ndk, jar_dir, *jars = sys.argv[1:]
text = open(spec, encoding="utf-8", newline="").read()
nl = "\r\n" if "\r\n" in text else "\n"
icon = f"{root}/packaging/android/icon.png"
hook = f"{root}/packaging/android/p4a_hook.py"
values = {
    "source.dir": root,
    "android.sdk_path": sdk,
    "android.ndk_path": ndk,
    "p4a.local_recipes": f"{root}/packaging/android/recipes",
    "p4a.hook": hook,
    "android.add_jars": ",".join(f"{jar_dir}/{j}" for j in jars),
    "android.icon": icon,
}
for key, val in values.items():
    pat = re.compile(rf"(?m)^{re.escape(key)}[ \t]*=[^\r\n]*")
    if pat.search(text):
        text = pat.sub(lambda m: f"{key} = {val}", text, count=1)
    else:
        sys.exit(f"buildozer.spec has no '{key} =' line -- add one by hand, then re-run")
text = re.sub(r"--icon=\S+", lambda m: f"--icon={icon}", text)
open(spec, "w", encoding="utf-8", newline="").write(text)
EOF
if cmp -s "$SPEC" "$BACKUP"; then
    rm -f "$BACKUP"
    echo "  already up to date (no changes)"
else
    echo "  changed lines (backup: $BACKUP):"
    diff "$BACKUP" "$SPEC" | sed 's/^/    /' || true
fi

echo "[6/6] Verifying"
grep -E '^(source\.dir|android\.(sdk_path|ndk_path|add_jars|icon|apptheme)|p4a\.(local_recipes|branch|hook|extra_args))[[:space:]]*=' "$SPEC" | sed 's/^/  /'
grep -qE '^p4a\.branch[[:space:]]*=[[:space:]]*v2024\.01\.21' "$SPEC" \
    || echo "  WARNING: p4a.branch is not v2024.01.21 -- see app/docs/android_build.md before building"
[ -f "$ROOT/packaging/android/p4a_hook.py" ] || echo "  WARNING: packaging/android/p4a_hook.py is missing"

echo
echo "=== Done ==="
echo "Next: double-click packaging\\android\\clean_build_android.bat"
