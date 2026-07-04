# Raspberry Pi Setup

Smart Fish Pond embedded controller for **Raspberry Pi Zero W** (or any Pi with camera + GPIO).

## Hardware Wiring (BCM pins)

| Component   | GPIO Pin |
|-------------|----------|
| PIR sensor  | 4        |
| Buzzer      | 18       |
| LED (+ resistor) | 17  |
| Camera      | CSI port |

Connect PIR VCC to 5V, GND to GND, OUT to GPIO 17.
Connect buzzer/LED through appropriate resistors or transistors.

## Software Setup

```bash
# On the Raspberry Pi
sudo apt update
sudo apt install -y python3-pip python3-picamera2

cd raspberry_pi
pip3 install -r requirements.txt

# Enable camera (if not already)
sudo raspi-config  # Interface Options → Camera → Enable

# Run the controller
python3 fish_pond_controller.py
```

The server starts on port **5000**. Note the Pi's IP address:

```bash
hostname -I
```

## API Endpoints

| Method | Endpoint        | Description                    |
|--------|-----------------|--------------------------------|
| GET    | `/video_feed`   | MJPEG live camera stream       |
| GET    | `/api/status`   | PIR, LED, buzzer, camera state |
| POST   | `/api/alarm`    | `{"duration": 10}` — trigger deterrent |
| POST   | `/api/alarm/stop` | Stop alarm immediately       |
| GET    | `/api/events`   | Recent PIR motion events       |

## Development Without Hardware

The script detects missing GPIO/camera libraries and runs in **simulation mode** with a placeholder MJPEG stream. Useful for testing the Flask API on a PC.

Set `USE_HARDWARE = False` at the top of `fish_pond_controller.py` to force simulation mode.

## Deploy This Repository to the Pi Zero W

### 1. Prepare the Pi

Flash Raspberry Pi OS Lite onto a microSD card, enable SSH, and connect the Pi to your network.

```bash
ssh pi@raspberrypi.local
sudo apt update
sudo apt install -y git python3-pip python3-picamera2
```

### 2. Clone the project

```bash
cd ~
git clone https://github.com/<your-username>/fish_flutter.git
cd fish_flutter/raspberry_pi
pip3 install -r requirements.txt
```

### 3. Enable the camera

```bash
sudo raspi-config
```

Choose Interface Options → Camera → Enable, then reboot.

### 4. Run the controller

```bash
cd ~/fish_flutter/raspberry_pi
python3 fish_pond_controller.py
```

The service should be reachable at:

```bash
http://<pi-ip>:5000/api/status
```

### 5. Push local changes to the Pi

From your development machine:

```bash
cd /path/to/fish_flutter
git remote add pi ssh://pi@<pi-ip>/home/pi/fish_flutter
git push pi main
```

On the Pi, pull the latest changes:

```bash
cd ~/fish_flutter
git pull
```

## Auto-start on Boot (optional)

Create `/etc/systemd/system/fish-pond.service`:

```ini
[Unit]
Description=Fish Pond Controller
After=network.target

[Service]
ExecStart=/usr/bin/python3 /home/pi/fish_flutter/raspberry_pi/fish_pond_controller.py
WorkingDirectory=/home/pi/fish_flutter/raspberry_pi
Restart=always
User=pi

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable fish-pond
sudo systemctl start fish-pond
```
