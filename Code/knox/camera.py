"""RAM-only camera capture, snapshots, and explicit saving.

By default every capture stays in memory as base64 JPEG data. Nothing is
written to disk until the user explicitly calls POST /api/camera/save (or
Camera_save()), and saved files are cleaned up by age and count after each
save. Works with OpenCV (USB cameras) or picamera2 (Raspberry Pi camera).
"""

import base64
import binascii
import datetime
import os
import threading
import time
from pathlib import Path

from . import config

_lock = threading.Lock()
_picamera = None
_picamera_started = False


def _import_cv2():
    try:
        import cv2  # type: ignore

        return cv2
    except Exception:
        return None


def _capture_with_opencv():
    cv2 = _import_cv2()
    if cv2 is None:
        raise RuntimeError("OpenCV (cv2) is not installed")
    capture = cv2.VideoCapture(config.CAMERA_INDEX)
    try:
        if not capture.isOpened():
            raise RuntimeError(f"Could not open camera index {config.CAMERA_INDEX}")
        ok, frame = capture.read()
        if not ok or frame is None:
            raise RuntimeError("Camera returned no frame")
        ok, encoded = cv2.imencode(
            ".jpg",
            frame,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(config.CAMERA_JPEG_QUALITY)],
        )
        if not ok:
            raise RuntimeError("Could not encode camera frame as JPEG")
        return encoded.tobytes()
    finally:
        try:
            capture.release()
        except Exception:
            pass


def _capture_with_picamera2():
    global _picamera, _picamera_started
    try:
        from picamera2 import Picamera2  # type: ignore
    except Exception as exc:
        raise RuntimeError("picamera2 is not installed") from exc

    with _lock:
        if _picamera is None:
            camera = Picamera2()
            try:
                still_config = camera.create_still_configuration(
                    main={"size": (640, 480)}
                )
                camera.configure(still_config)
            except Exception:
                pass
            camera.start()
            _picamera = camera
            _picamera_started = True
        frame = _picamera.capture_array()

    # Encode the numpy frame completely in memory.
    cv2 = _import_cv2()
    if cv2 is not None:
        # picamera2's capture_array returns RGB; OpenCV expects BGR.
        if getattr(frame, "ndim", 0) == 3 and frame.shape[2] >= 3:
            frame = frame[:, :, :3][:, :, ::-1]
        ok, encoded = cv2.imencode(
            ".jpg",
            frame,
            [int(cv2.IMWRITE_JPEG_QUALITY), int(config.CAMERA_JPEG_QUALITY)],
        )
        if not ok:
            raise RuntimeError("Could not encode camera frame as JPEG")
        return encoded.tobytes()
    try:
        from PIL import Image  # type: ignore
        import io as _io

        image = Image.fromarray(frame)
        buffer = _io.BytesIO()
        image.save(buffer, format="JPEG", quality=int(config.CAMERA_JPEG_QUALITY))
        return buffer.getvalue()
    except Exception as exc:
        raise RuntimeError(
            "Need OpenCV or Pillow to encode camera frames in memory"
        ) from exc


def capture_jpeg_bytes():
    """Capture one JPEG frame entirely in RAM (no disk writes)."""
    preferred = os.environ.get("KNOX_CAMERA_BACKEND", "").strip().lower()
    errors = []
    if preferred in {"", "picamera2", "pi", "rpi"}:
        try:
            return _capture_with_picamera2()
        except Exception as exc:
            errors.append(f"picamera2: {exc}")
    if preferred in {"", "opencv", "cv2", "usb"}:
        try:
            return _capture_with_opencv()
        except Exception as exc:
            errors.append(f"opencv: {exc}")
    raise RuntimeError(
        "Camera capture failed. Install picamera2 or opencv-python. "
        + "; ".join(errors)
    )


def capture_base64():
    """Return a raw base64 JPEG string without touching the disk."""
    return base64.b64encode(capture_jpeg_bytes()).decode("ascii")


def capture_data_url():
    """Return a browser-ready data URL without touching the disk."""
    return "data:image/jpeg;base64," + capture_base64()


def snapshot_payload():
    """Payload for GET/POST /api/camera/snapshot (RAM-only)."""
    return {"ok": True, "mime": "image/jpeg", "image": capture_data_url()}


def _decode_image_data(image):
    """Turn a data URL, raw base64 string, or bytes into (bytes, extension)."""
    extension = ".jpg"
    if isinstance(image, (bytes, bytearray)):
        return bytes(image), extension
    text = str(image or "").strip()
    if not text:
        raise ValueError("Image data is empty")
    if text.startswith("data:"):
        header, _, payload = text.partition(",")
        if "png" in header.lower():
            extension = ".png"
        elif "webp" in header.lower():
            extension = ".webp"
        text = payload
    text = "".join(text.split())
    # Accept unpadded base64 just in case a browser/client omits padding.
    text += "=" * (-len(text) % 4)
    try:
        data = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError("Invalid base64 image data") from exc
    if not data:
        raise ValueError("Image data is empty")
    return data, extension


def cleanup_captures(max_age_days=None, max_files=None):
    """Delete old/excess saved captures; returns the removed paths."""
    max_age_days = (
        config.CAMERA_MAX_AGE_DAYS if max_age_days is None else float(max_age_days)
    )
    max_files = config.CAMERA_MAX_FILES if max_files is None else int(max_files)
    folder = Path(config.CAPTURES_DIR)
    removed = []
    try:
        folder.mkdir(parents=True, exist_ok=True)
        files = [
            path
            for path in folder.iterdir()
            if path.is_file()
            and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
            and not path.name.endswith(".tmp")
        ]
    except OSError as exc:
        print(f"Warning: could not scan camera captures: {exc}")
        return removed

    now = time.time()
    cutoff = now - max_age_days * 86400.0
    remaining = []
    for path in files:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff:
            try:
                path.unlink()
                removed.append(str(path))
            except OSError:
                pass
        else:
            remaining.append((mtime, path))

    remaining.sort(key=lambda item: item[0])
    overflow = len(remaining) - max(0, max_files)
    for _mtime, path in remaining[: max(0, overflow)]:
        try:
            path.unlink()
            removed.append(str(path))
        except OSError:
            pass
    return removed


def save_capture(image=None):
    """Explicitly save a snapshot (given base64 or fresh capture) to disk."""
    if image is None:
        data = capture_jpeg_bytes()
        extension = ".jpg"
    else:
        data, extension = _decode_image_data(image)

    folder = Path(config.CAPTURES_DIR)
    folder.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")[:-3]
    path = folder / f"capture_{timestamp}{extension}"
    tmp = path.with_name(path.name + ".tmp")
    # Atomic write so a crash cannot leave a half-written image.
    tmp.write_bytes(data)
    os.replace(tmp, path)
    removed = cleanup_captures()
    try:
        size = path.stat().st_size
    except OSError:
        size = len(data)
    return {
        "ok": True,
        "path": str(path),
        "file": path.name,
        "bytes": size,
        "removed": len(removed),
    }


def stop():
    """Release the picamera2 device if it was opened."""
    global _picamera, _picamera_started
    with _lock:
        camera = _picamera
        _picamera = None
        _picamera_started = False
    if camera is not None:
        try:
            camera.stop()
        except Exception:
            pass
    return True
