"""Local, interactive BM08 setup. Run in a private terminal without session recording."""

import argparse
import getpass
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import warnings

from camera_config import manifest_path, slot_number
from owner_api import Camera, Problem

PRIVATE = tuple(
    ipaddress.IPv4Network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")
)


def secret(prompt):
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        value = getpass.getpass(prompt)
        if not value:
            raise Problem("Missing input")
        return value


def host_address(value):
    ip = ipaddress.IPv4Address(value)
    if not any(ip in block for block in PRIVATE):
        raise Problem("Use a private LAN IPv4 address")
    return str(ip)


def identity(host, mac):
    """Detect stale DHCP leases on macOS/Linux. Assumes a trusted, flat LAN."""
    if not re.fullmatch(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}", mac):
        raise Problem("Expected a colon-separated MAC")
    if sys.platform == "darwin":
        args = ["/usr/sbin/arp", "-n", host]
    elif sys.platform.startswith("linux"):
        args = ["ip", "neigh", "show", host]
    else:
        raise Problem("Use macOS or Linux for the LAN check")
    subprocess.run(
        ["ping", "-c", "1", host], check=False, capture_output=True, timeout=15
    )
    response = subprocess.run(
        args, check=False, capture_output=True, text=True, timeout=5
    )
    addresses = re.findall(
        r"\b(?:[0-9a-f]{1,2}:){5}[0-9a-f]{1,2}\b", response.stdout.lower()
    )
    if {":".join(x.zfill(2) for x in a.split(":")) for a in addresses} != {mac}:
        raise Problem(
            "Hardware address mismatch or missing neighbor. Stop and verify the lease."
        )


def challenge(host, channel):
    uri = f"rtsp://{host}:8554/Streaming/Channels/{channel}"
    request = f"DESCRIBE {uri} RTSP/1.0\r\nCSeq: 1\r\nAccept: application/sdp\r\n\r\n"
    with socket.create_connection((host, 8554), timeout=5) as s:
        s.sendall(request.encode("ascii"))
        response = b""
        while b"\r\n\r\n" not in response and len(response) < 32768:
            part = s.recv(4096)
            if not part:
                break
            response += part
    headers = response.lower().split(b"\r\n\r\n")[0]
    if (
        not headers.startswith(b"rtsp/1.0 401 ")
        or b"\r\nwww-authenticate: digest " not in headers
    ):
        raise Problem("Expected a Digest login challenge. No credential sent.")


def manifest(host, channel, password):
    if channel not in (101, 102) or not re.fullmatch("[A-Za-z0-9]{16}", password):
        raise Problem("Unexpected channel or password format")
    return (
        f"ffconcat version 1.0\nfile rtsp://admin:{password}@{host_address(host)}:8554/Streaming/Channels/{channel}\n"
        "option rtsp_transport tcp\noption timeout 5000000\n"
    ).encode("ascii")


def probe(host, channel, password):
    challenge(host, channel)
    data = manifest(host, channel, password)
    args = [
        "ffprobe",
        "-v",
        "error",
        "-protocol_whitelist",
        "pipe,rtsp,tcp,rtp,udp",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        "pipe:0",
        "-select_streams",
        "v:0",
        "-read_intervals",
        "%+#1",
        "-show_packets",
        "-show_entries",
        "packet=size:stream=codec_name,width,height",
        "-of",
        "json",
    ]
    p = subprocess.run(args, input=data, check=False, capture_output=True, timeout=25)
    if p.returncode:
        raise Problem("Video test failed. Check the local password and channel.")
    result = json.loads(p.stdout)
    if not result.get("packets") or not result.get("streams"):
        raise Problem("No video packet received")
    video = result["streams"][0]
    codec = video.get("codec_name")
    if codec not in ("h264", "hevc"):
        raise Problem("Unexpected video codec")
    width, height = int(video["width"]), int(video["height"])
    print(f"Channel {channel} • {codec} • {width} × {height} • video packet received")
    return (codec, width, height)


def save(data, slot=1):
    """Run as the Homebridge service user, never as root."""
    path = manifest_path(slot)
    base = path.parent
    if os.getuid() == 0 or not base.parent.is_dir():
        raise Problem("Run on the Pi as the Homebridge service user")
    base.mkdir(mode=0o700, exist_ok=True)
    if (
        base.is_symlink()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o077
    ):
        raise Problem("Private folder must belong to this account with mode 0700")
    with os.fdopen(
        os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb"
    ) as f:
        f.write(data)
    print("Private file created. Homebridge configuration unchanged.")


def local_password():
    pw = secret("Dedicated 16-character camera password from your password manager: ")
    if not re.fullmatch("[a-zA-Z0-9]{16}", pw):
        raise Problem("Expected 16 letters and digits")
    return pw


def enable(cam, host, mac, password):
    identity(host, mac)
    try:
        cam.activate(password, allow_query=True)
        for i in range(8):
            try:
                with socket.create_connection((host, 8554), timeout=2):
                    break
            except OSError:
                if i == 7:
                    raise
                time.sleep(2)
        identity(host, mac)
        probe(host, 101, password)
        print("ONVIF on. Store the dedicated LAN password privately.")
    except BaseException:
        if cam.requested:
            print("Activation incomplete. Requesting ONVIF off.")
            try:
                cam.disable()
                print("Provider reports OFF. Check the LAN service separately.")
            except (Exception, KeyboardInterrupt):  # noqa: BLE001 - hide vendor responses
                print("WARNING: shutdown unconfirmed. Check the camera immediately.")
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=["check", "enable", "disable", "probe", "prepare-pi"],
        nargs="?",
        default="check",
    )
    parser.add_argument(
        "--slot",
        type=slot_number,
        help="prepare-pi only. 1 uses video.ffconcat, 2 uses video-2.ffconcat, etc.",
    )
    args = parser.parse_args()
    mode = args.action
    if mode != "prepare-pi" and args.slot is not None:
        parser.error("--slot is for prepare-pi only")
    slot = args.slot or 1
    if not sys.stdin.isatty() or not sys.stderr.isatty():
        raise Problem("Use a private interactive terminal")
    host = host_address(secret("BM08 LAN IPv4 address: ").strip())
    mac = secret("BM08 Wi-Fi MAC (colon separated): ").strip().lower()
    identity(host, mac)
    if mode in ("enable", "probe", "prepare-pi") and not shutil.which("ffprobe"):
        raise Problem("Install FFprobe first")
    if mode in ("probe", "prepare-pi"):
        pw = local_password()
        if mode == "probe":
            probe(host, 101, pw)
        profile = probe(host, 102, pw)
        if mode == "prepare-pi":
            if profile != ("h264", 1280, 720):
                raise Problem("Profile differs from example. Adapt the config first.")
            if (
                input(f"Create {manifest_path(slot).name} for slot {slot}? Type SAVE: ")
                == "SAVE"
            ):
                save(manifest(host, 102, pw), slot)
        return
    serial = secret("BM08 serial from Device Info: ").strip()
    if not re.fullmatch(r"ppsc[a-zA-Z0-9]{16}", serial):
        raise Problem("Unsupported serial format")
    print("US Momcozy owner sign-in. A fresh login may sign out another device.")
    cam = Camera(serial, f"http://{host}:8000/onvif/device_service", print)
    email = secret("Momcozy email: ").strip()
    account = secret("Momcozy password: ")
    cam.login(email, account)
    active = cam.read(direct=True)
    print("Matched camera. ONVIF is", "ON" if active else "OFF")
    if (
        mode == "disable"
        and active
        and input("Stops local video. Type DISABLE to confirm: ") == "DISABLE"
    ):
        cam.disable()
        print("Provider reports OFF. Check the LAN service separately.")
    if mode == "enable" and not active:
        print(
            "Use a NEW random 16-character alphanumeric password saved in your password manager."
        )
        print(
            "Enabling can interrupt monitoring. Use a backup monitor. The password change may persist."
        )
        print(
            "Meari receives the encoded LAN password in an HTTPS URL and could log it."
        )
        pw = local_password()
        if pw == account or pw != secret("Repeat dedicated camera password: "):
            raise Problem("Password mismatch or reuse")
        if (
            input(
                "Confirm you own this BM08 and approve replacing its LAN password and enabling ONVIF. Type ENABLE: "
            )
            == "ENABLE"
        ):
            enable(cam, host, mac, pw)


if __name__ == "__main__":
    try:
        main()
    except Problem as exc:
        sys.exit(str(exc))
    except FileExistsError:
        sys.exit("Private file already exists. Nothing overwritten.")
    except (KeyboardInterrupt, EOFError):
        sys.exit("Interrupted. Verify the camera state.")
    except Exception as exc:  # noqa: BLE001 - avoid printing private URL data
        sys.exit("Stopped (" + type(exc).__name__ + "). Check state before retrying.")
