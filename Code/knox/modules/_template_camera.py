"""Template for a camera module.

Copy to `camera.py` and set `enabled = True` when your camera software is
installed. Fill in the capture logic for picamera2, OpenCV, or another driver.
"""

from .base import KnoxModule


class CameraModule(KnoxModule):
    name = "camera"
    description = "Captures camera frames and describes what Knox sees."
    version = "0.1.0"
    enabled = False  # change to True when camera software is installed

    def setup(self, app):
        self.app = app
        # Example:
        # from picamera2 import Picamera2
        # self.camera = Picamera2()

    def capture_frame(self, output_path):
        """Save one image to output_path."""
        # Example with picamera2:
        # self.camera.start()
        # self.camera.capture_file(str(output_path))
        # self.camera.stop()
        # NotImplementedError is a clear signal that this template still needs
        # your camera code before it can be enabled.
        raise NotImplementedError("Add camera capture code for your hardware")

    def describe_scene(self):
        """Return a short description of the current camera view.

        This is a placeholder where you can run vision or pass an image to a
        vision model later.
        """
        return "Camera module is not configured yet."


MODULE = CameraModule()
