#!/usr/bin/env bash
# kill_ollama.sh — force-stop every Ollama process (server, model runners).
# For when Ollama hangs or the graphics card stays full after Prometheus closed.
# Nothing is deleted; Prometheus starts its own again next time.
echo "Stopping every Ollama process..."
pkill -9 -x ollama 2>/dev/null
pkill -9 -f "ollama runner" 2>/dev/null
pkill -9 -i "^ollama" 2>/dev/null
sleep 0.5
if pgrep -i "^ollama" >/dev/null 2>&1; then
    echo "[!] Some are still running (another user's? try with sudo):"
    pgrep -il "^ollama"
    exit 1
fi
echo "[OK] No Ollama is running now."
