#!/usr/bin/env bash
# stop_all.sh — close Prometheus and stop everything running from this folder
# (Ollama + model runners, Python, Piper, imports, downloads), so the USB
# stick / SD card can be removed. Programs from anywhere else aren't touched.
# Windows: "Stop and eject.bat" in the top folder.
#
# Step 1: Prometheus is asked to close (it saves first), up to 20 s
# Step 2: anything whose program, command line or current folder is inside
#         this folder is stopped
# Step 3: say how to remove the drive (it's unmounted for you on Linux when
#         udisksctl is there)
APP="$(cd "$(dirname "$0")" && pwd)"
TOP="$(dirname "$APP")"
cd / || exit 1                       # this shell mustn't hold the drive

from_here() {                         # pids of processes using the folder
    for d in /proc/[0-9]*; do
        pid=${d#/proc/}
        [ "$pid" = "$$" ] && continue
        [ "$pid" = "$PPID" ] && continue
        [ "$(awk '{print $3}' "$d/stat" 2>/dev/null)" = "Z" ] && continue     # already finished
        exe=$(readlink "$d/exe" 2>/dev/null)
        cwd=$(readlink "$d/cwd" 2>/dev/null)
        cmd=$(tr '\0' ' ' < "$d/cmdline" 2>/dev/null)
        case "$cmd" in *stop_all.sh*) continue ;; esac      # this script (and its subshells)
        case "$exe|$cwd|$cmd" in *"$TOP"*) echo "$pid" ;; esac
    done
}

alive() {                             # running (a finished one waiting to be reaped doesn't count)
    kill -0 "$1" 2>/dev/null || return 1
    [ -r "/proc/$1/stat" ] || return 0
    [ "$(awk '{print $3}' "/proc/$1/stat" 2>/dev/null)" != "Z" ]
}

# Step 1
if [ -f "$APP/logs/running.pid" ]; then
    pid=$(cat "$APP/logs/running.pid")
    if alive "$pid"; then
        echo "Closing Prometheus (it saves first)..."
        kill -TERM "$pid"
        for _ in $(seq 40); do alive "$pid" || break; sleep 0.5; done
    fi
fi

# Step 2
if [ -d /proc/self ]; then
    pids=$(from_here)
    [ -n "$pids" ] && kill -TERM $pids 2>/dev/null && sleep 2
    pids=$(from_here)
    [ -n "$pids" ] && kill -KILL $pids 2>/dev/null && sleep 0.5
    left=$(from_here)
else
    pkill -f "$TOP" 2>/dev/null; sleep 2; pkill -9 -f "$TOP" 2>/dev/null
    left=$(pgrep -f "$TOP")
fi
if [ -n "$left" ]; then
    echo "[!] Still running (try with sudo):"
    ps -o pid=,comm= -p $left
    exit 1
fi
echo "[OK] Nothing from Prometheus is running."

# Step 3
dev=$(df -P "$TOP" 2>/dev/null | awk 'NR==2 {print $1}')
if [ "$(uname)" = "Darwin" ]; then
    echo "To remove it: diskutil eject \"$(df "$TOP" | awk 'NR==2 {print $NF}')\""
elif command -v udisksctl >/dev/null 2>&1 && [ -n "$dev" ] && udisksctl unmount -b "$dev" >/dev/null 2>&1; then
    echo "[OK] $dev unmounted - safe to remove."
else
    echo "Unmount it in your file manager, then remove it."
fi
