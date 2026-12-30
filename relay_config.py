"""Create private relay inputs for existing BM08 slots. Run as homebridge."""

import argparse
import json
import os
import secrets
import stat

from bm08 import host_address, manifest
from camera_config import PRIVATE, manifest_path


def camera_url(source):
    import re

    raw = source.read_bytes()
    match = re.search(
        rb"^file rtsp://admin:([a-zA-Z0-9]{16})@([0-9.]+):8554/Streaming/Channels/102$",
        raw,
        re.MULTILINE,
    )
    if not match:
        raise ValueError("Expected a private channel 102 input")
    ip = host_address(match[2].decode())
    expected = manifest(ip, 102, match[1].decode())
    if not raw.startswith(expected):
        raise ValueError("Unexpected manifest format")
    return match[0][5:].decode()


def build(urls):
    settings = {
        "logLevel": "error",
        "rtspAddress": "127.0.0.1:18554",
        "rtspTransports": ["tcp"],
        "rtmp": False,
        "hls": False,
        "webrtc": False,
        "srt": False,
        "moq": False,
        "ui": False,
        "api": False,
        "pprof": False,
        "metrics": False,
        "playback": False,
        "authInternalUsers": [],
        "paths": {},
    }
    files = {}
    for slot, url in enumerate(urls, 1):
        name = f"cam{slot}"
        key = secrets.token_hex(24)
        settings["authInternalUsers"].append(
            {
                "user": name,
                "pass": key,
                "ips": ["127.0.0.1"],
                "permissions": [{"action": "read", "path": name}],
            }
        )
        settings["paths"][name] = {
            "source": url,
            "sourceOnDemand": False,
            "rtspTransport": "tcp",
            "record": False,
        }
        files[f"relay-{slot}.ffconcat"] = (
            "ffconcat version 1.0\n"
            f"file rtsp://{name}:{key}@127.0.0.1:18554/{name}\n"
            "option rtsp_transport tcp\noption timeout 5000000\n"
            "option analyzeduration 120000\noption probesize 32768\n"
        )
    files["relay.yml"] = json.dumps(settings, indent=2) + "\n"
    return files


def create(directory, files):
    created = []
    try:
        for name, data in files.items():
            path = directory / name
            with path.open("x") as output:
                created.append(path)
                os.fchmod(output.fileno(), 0o600)
                output.write(data)
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cameras", type=int, choices=(1, 2), required=True)
    args = parser.parse_args()
    os.umask(0o077)
    inputs = [manifest_path(i) for i in range(1, args.cameras + 1)]
    for path in [PRIVATE, *inputs]:
        meta = path.lstat()
        expected = stat.S_ISDIR if path == PRIVATE else stat.S_ISREG
        if (
            not expected(meta.st_mode)
            or not os.getuid()
            or meta.st_uid != os.getuid()
            or meta.st_mode & 0o077
        ):
            raise ValueError("Check service ownership and private permissions")
    urls = [camera_url(path) for path in inputs]
    if len({url.split("@")[1] for url in urls}) != len(urls):
        raise ValueError("Duplicate camera host")
    create(PRIVATE, build(urls))
    print("Created private relay inputs and relay.yml")


if __name__ == "__main__":
    try:
        main()
    except FileExistsError:
        raise SystemExit("Existing file found. No files overwritten.")
    except (ValueError, OSError):
        raise SystemExit("Check private paths, permissions and camera input format.")
