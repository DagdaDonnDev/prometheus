"""
Starting other programs without black windows flashing up (Windows).

The app runs without a console (pythonw), so every console program it starts
— Ollama, Piper, nvidia-smi, PowerShell — would get a console window of its
own unless told not to.

  tool()    a program that runs and finishes (nvidia-smi, netstat …):
            no console at all (CREATE_NO_WINDOW)
  server()  a program that keeps running AND starts programs of its own
            (Ollama starts a runner each time it loads a model): its own
            console, hidden, so those children share the hidden one. With no
            console at all, each child got a fresh visible window — the black
            window the owner saw flash every few seconds while the two models
            swapped in and out.

Elsewhere both are empty: nothing to hide.

    subprocess.run(cmd, **quiet.tool())
    subprocess.Popen(cmd, **quiet.server())
"""

import os
import subprocess


def tool() -> dict:
    if os.name != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def server() -> dict:
    if os.name != "nt":
        return {}
    info = subprocess.STARTUPINFO()
    info.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 1)
    info.wShowWindow = 0                                    # SW_HIDE
    return {"creationflags": getattr(subprocess, "CREATE_NEW_CONSOLE", 0x10), "startupinfo": info}
