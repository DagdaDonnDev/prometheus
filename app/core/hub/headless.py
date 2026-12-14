"""
`python main.py --headless [--host 0.0.0.0] [--port 8080] [--no-ai] [--token TOKEN]`

The Hub with no window (a Pi, a laptop with the lid shut): it prints the address and the
token to type into the phone, answers the phone, logs everything to memory/hub_logs.json,
and anything typed here is sent to the phone as a walkie-talkie message.
"""

import argparse
import sys
import threading
import time


def main(argv) -> int:
    from core.app.config import Config
    from core.hub import net
    from core.hub.server import HubServer, HubState, new_token
    from core.hub.store import HubLog, Walkie

    p = argparse.ArgumentParser(prog="main.py --headless", description="Prometheus as a Hub, no window")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=None)
    p.add_argument("--no-ai", action="store_true", help="walkie-talkie only: the AI isn't run")
    p.add_argument("--token", default="", help="the shared token (else the saved one, else a new one)")
    args = p.parse_args(argv)

    # Step 1: settings — the token is kept in config.json so the phone's stays right
    config = Config.load()
    if args.token:
        config.hub_token = args.token
    made = not config.hub_token
    if made:
        config.hub_token = new_token()
    port = args.port or config.hub_port or 8080
    if made:                                    # (kept, so the phone's token stays right next time)
        try:
            config.save()
        except Exception:
            pass

    def say(text):
        print(text, flush=True)

    def echo(entry):
        kind = entry["kind"]
        if kind == "chat":
            say(f"\n[phone] {entry.get('question', '')}\n[hub]   {entry.get('reply', '')}\n")
        elif kind == "message" and entry.get("sender") == "phone":
            say(f"[{entry.get('name') or 'phone'}]> {entry.get('text', '')}")
        elif kind in ("connected", "disconnected"):
            say(f"  Spoke {kind} ({entry.get('address', '')})")
        elif kind == "refused":
            say(f"  Refused a request from {entry.get('address', '')}: wrong token")

    # Step 2: the AI (unless --no-ai)
    brain = None
    if not args.no_ai:
        from core.hub.brain import Brain
        brain = Brain.headless(config, say=say)
    state = HubState(config.hub_token, brain, ai=not args.no_ai, name=config.assistant_name or "Prometheus",
                     walkie=Walkie(), log=HubLog(echo=echo))

    # Step 3: the server
    server = HubServer(state, args.host, port)
    if not server.start(wait=10):
        say(f"[X] The Hub didn't start: {server.error}")
        return 1
    say("")
    say("Prometheus Hub is running" + (" (walkie-talkie only — the AI is off)" if args.no_ai else ""))
    addresses = net.local_addresses()
    for ip in addresses or ["127.0.0.1"]:
        how = " (over the internet, Tailscale)" if net.kind(ip) == "internet" else ""
        say(f"  On the phone, connect to: {ip}{how}" + (f"  port {port}" if port != 8080 else ""))
    say(f"  Token: {config.hub_token}")
    if addresses:
        # the same as the QR code in Settings › Phone and Hub: Settings › Scan on the phone
        from core.hub import qr
        try:
            say("")
            say(qr.to_text(qr.encode(net.hub_link(addresses, port, config.hub_token,
                                                  config.assistant_name or "Prometheus"), "M")))
        except UnicodeEncodeError:              # a console that can't draw blocks
            pass
    say("  Type a message and press Enter to send it to the phone. Ctrl+C stops the Hub.\n")

    # Step 4: watch for the phone going quiet; send what's typed here (as "[name]>")
    try:
        from core.you.memory import Memory
        me = (Memory().data.get("user", {}).get("name") or "hub").strip()
    except Exception:
        me = "hub"
    stop = threading.Event()

    def watch():
        while not stop.wait(5):
            state.check_gone()
    threading.Thread(target=watch, daemon=True).start()
    try:
        while True:
            try:
                line = input()
            except EOFError:                       # no console (a service): just keep serving
                while True:
                    time.sleep(3600)
            if line.strip():
                item = state.walkie.add("hub", line, me)
                state.log.add("message", sender="hub", name=item["name"], text=item["text"])
    except KeyboardInterrupt:
        say("\nStopping the Hub…")
    finally:
        stop.set()
        server.stop()
        try:
            from core.ai import ollama_local
            ollama_local.stop()
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
