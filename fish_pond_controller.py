#!/usr/bin/env python3
"""
Smart Fish Pond Controller — Raspberry Pi Zero W

Hardware:
  - PIR sensor      → GPIO 4  (BCM)
  - Buzzer          → GPIO 18 (BCM)
  - LED indicator   → GPIO 17 (BCM)
  - Camera module   → picamera2 (CSI)

Run:
  python3 fish_pond_controller.py

API (default port 5000):
  GET  /video_feed        MJPEG live stream
  GET  /api/status        Device status JSON
  POST /api/alarm         Trigger buzzer + LED  {"duration": 10}
  POST /api/alarm/stop    Stop alarm immediately
  GET  /api/events        Recent PIR motion events
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generator

from flask import Flask, Response, jsonify, request

# ---------------------------------------------------------------------------
# GPIO pin configuration (BCM numbering) — matches fish_pond_ssd/config.py
# ---------------------------------------------------------------------------
PIR_PIN = 4
BUZZER_PIN = 18
LED_PIN = 17

# Set to True when running on real hardware; False for development on PC
USE_HARDWARE = True

try:
    import RPi.GPIO as GPIO
    from picamera2 import Picamera2
    from picamera2.encoders import JpegEncoder
    from picamera2.outputs import FileOutput

    HARDWARE_AVAILABLE = True
except ImportError:
    HARDWARE_AVAILABLE = False
    USE_HARDWARE = False


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------
@dataclass
class PondState:
    motion_detected: bool = False
    led_on: bool = False
    buzzer_on: bool = False
    camera_streaming: bool = False
    last_motion: str | None = None


state = PondState()
motion_events: deque[dict] = deque(maxlen=50)
alarm_timer: threading.Timer | None = None
state_lock = threading.Lock()
camera: Picamera2 | None = None
output = FileOutput()


def get_local_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


# ---------------------------------------------------------------------------
# Hardware control
# ---------------------------------------------------------------------------
def setup_gpio() -> None:
    if not USE_HARDWARE or not HARDWARE_AVAILABLE:
        print("[WARN] Running without GPIO hardware.")
        return

    GPIO.setmode(GPIO.BCM)
    GPIO.setup(PIR_PIN, GPIO.IN)
    GPIO.setup(BUZZER_PIN, GPIO.OUT)
    GPIO.setup(LED_PIN, GPIO.OUT)
    GPIO.output(BUZZER_PIN, GPIO.LOW)
    GPIO.output(LED_PIN, GPIO.LOW)
    GPIO.add_event_detect(PIR_PIN, GPIO.RISING, callback=_on_pir_motion, bouncetime=300)
    print(f"[GPIO] PIR={PIR_PIN}, Buzzer={BUZZER_PIN}, LED={LED_PIN}")


def _on_pir_motion(channel: int) -> None:
    with state_lock:
        state.motion_detected = True
        state.last_motion = datetime.now(timezone.utc).isoformat()
        motion_events.appendleft({
            "type": "pir_motion",
            "timestamp": state.last_motion,
        })
    print("[PIR] Motion detected — stream active for Flutter app")


def set_alarm(active: bool) -> None:
    with state_lock:
        state.led_on = active
        state.buzzer_on = active

    if USE_HARDWARE and HARDWARE_AVAILABLE:
        GPIO.output(LED_PIN, GPIO.HIGH if active else GPIO.LOW)
        GPIO.output(BUZZER_PIN, GPIO.HIGH if active else GPIO.LOW)


def stop_alarm() -> None:
    global alarm_timer
    if alarm_timer:
        alarm_timer.cancel()
        alarm_timer = None
    set_alarm(False)


def trigger_alarm(duration: int = 10) -> None:
    global alarm_timer
    stop_alarm()
    set_alarm(True)
    print(f"[ALARM] Buzzer + LED ON for {duration}s")

    def _off() -> None:
        set_alarm(False)
        print("[ALARM] Buzzer + LED OFF")

    alarm_timer = threading.Timer(duration, _off)
    alarm_timer.daemon = True
    alarm_timer.start()


def setup_camera() -> None:
    global camera, output

    if not USE_HARDWARE or not HARDWARE_AVAILABLE:
        print("[WARN] Camera unavailable — MJPEG stream will be empty.")
        return

    camera = Picamera2()
    config = camera.create_video_configuration(
        main={"size": (640, 480)},
        controls={"FrameRate": 15},
    )
    camera.configure(config)
    output = FileOutput()
    camera.start_recording(JpegEncoder(), output)
    with state_lock:
        state.camera_streaming = True
    print("[CAMERA] Streaming 640x480 @ 15fps")


def generate_mjpeg() -> Generator[bytes, None, None]:
    """Yield multipart MJPEG frames for Flask streaming."""
    boundary = b"--frame"

    if not USE_HARDWARE or not HARDWARE_AVAILABLE or camera is None:
        # Placeholder frame for development without hardware
        placeholder = (
            b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
            b"\xff\xd9"
        )
        while True:
            yield boundary + b"\r\n"
            yield b"Content-Type: image/jpeg\r\n\r\n" + placeholder + b"\r\n"
            time.sleep(0.5)
        return

    while True:
        with output.condition:
            output.condition.wait()
            frame = output.frame
        if frame is None:
            continue
        yield boundary + b"\r\n"
        yield b"Content-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"


def pir_reset_loop() -> None:
    """Clear motion flag after cooldown so status reflects current state."""
    while True:
        time.sleep(3)
        with state_lock:
            if state.motion_detected:
                state.motion_detected = False


# ---------------------------------------------------------------------------
# Flask API
# ---------------------------------------------------------------------------
app = Flask(__name__)


@app.route("/video_feed")
def video_feed() -> Response:
    return Response(
        generate_mjpeg(),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/api/status")
def api_status() -> Response:
    with state_lock:
        payload = {
            "connected": True,
            "motion_detected": state.motion_detected,
            "led_on": state.led_on,
            "buzzer_on": state.buzzer_on,
            "camera_streaming": state.camera_streaming,
            "ip_address": get_local_ip(),
            "last_motion": state.last_motion,
        }
    return jsonify(payload)


@app.route("/api/alarm", methods=["POST"])
def api_alarm() -> Response:
    data = request.get_json(silent=True) or {}
    duration = int(data.get("duration", 10))
    duration = max(1, min(duration, 120))
    trigger_alarm(duration)
    return jsonify({"ok": True, "duration": duration})


@app.route("/api/alarm/stop", methods=["POST"])
def api_alarm_stop() -> Response:
    stop_alarm()
    return jsonify({"ok": True})


@app.route("/api/events")
def api_events() -> Response:
    return jsonify(list(motion_events))


@app.route("/")
def index() -> Response:
    return jsonify({
        "service": "Fish Pond Controller",
        "endpoints": ["/video_feed", "/api/status", "/api/alarm", "/api/events"],
        "ip": get_local_ip(),
    })


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------
def main() -> None:
    setup_gpio()
    setup_camera()

    threading.Thread(target=pir_reset_loop, daemon=True).start()

    ip = get_local_ip()
    print("=" * 50)
    print("  Smart Fish Pond Controller")
    print(f"  IP: {ip}")
    print(f"  Stream: http://{ip}:5000/video_feed")
    print(f"  Status: http://{ip}:5000/api/status")
    print("=" * 50)

    app.run(host="0.0.0.0", port=5000, threaded=True, use_reloader=False)


if __name__ == "__main__":
    main()
