#!/usr/bin/env python3
"""Knox entry point.

Run:
    .venv/bin/python Code/main.py
Then open http://127.0.0.1:8765 in a browser.
"""

import sys
import threading
from pathlib import Path

# Python looks for importable packages in sys.path. Running `python Code/main.py`
# puts Code/ on that path automatically, but adding it here also lets other
# scripts import this file from a different working directory.
CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

# noqa: E402 tells linters "the import is intentionally after sys.path setup".
from knox import backend, config, html_server, modules, ollama  # noqa: E402


def main():
    # 1. Load saved prompt, memories, and mood from disk.
    summary = backend.initialize()
    # 2. Discover and start any enabled add-on modules (Piper, Whisper, etc.).
    modules.initialize_modules(backend)
    # 3. Create the web server. create_server() does not start listening yet.
    server = html_server.create_server()
    # 4. Preload the Ollama model in the background so the first reply is fast.
    #    daemon=True lets Python exit even if this warm-up is still running.
    threading.Thread(target=ollama.warm_up_model, daemon=True).start()
    print(f"KNOX web interface running at http://{config.HOST}:{config.PORT}")
    print(
        f"Model: {config.MODEL}  Decision model: {config.DECISION_MODEL}  "
        f"({summary['memories']} memories loaded, mood {summary['mood']:+d}, "
        "Ctrl+C to stop)"
    )
    try:
        # serve_forever() blocks here and handles requests until Ctrl+C.
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        modules.shutdown_modules()
        server.server_close()


# This check is true only when the file is run directly (not when imported).
if __name__ == "__main__":
    main()
