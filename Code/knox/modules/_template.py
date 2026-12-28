"""Template for a new Knox module.

Copy this file to a new name, for example `my_module.py`, then set
`enabled = True` when you are ready for `main.py` to start it.

Module files in this folder are discovered automatically.
"""

from .base import KnoxModule


class MyModule(KnoxModule):
    name = "my_module"
    description = "Describe what this module does."
    version = "0.1.0"
    enabled = False  # change to True when ready

    def setup(self, app):
        # `app` is the Knox backend. Useful functions:
        #   app.get_reply("hello")              -> full reply text
        #   app.stream_chat_response("hello")   -> streamed events
        self.app = app
        print(f"[{self.name}] ready")

    def start(self):
        # Start background threads or open hardware here.
        # Example:
        # import threading
        # self.thread = threading.Thread(target=self.run_loop, daemon=True)
        # self.thread.start()
        self.started = True

    def stop(self):
        # Stop threads and release hardware here.
        self.started = False


# The loader looks for a variable named MODULE in every module file. This one
# line is what actually plugs the class above into Knox.
MODULE = MyModule()
