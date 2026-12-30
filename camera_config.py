"""Generate one credential-free camera entry. Never read or modify a live configuration."""

import argparse
import json
import re
from pathlib import Path

PRIVATE = Path("/var/lib/homebridge/bm08-private")
TEMPLATES = {
    "video": "homebridge.example.json",
    "audio": "homebridge.audio.example.json",
    "hksv": "homebridge.hksv.example.json",
}


def slot_number(value):
    if not re.fullmatch(r"[1-9][0-9]?", str(value)):
        raise ValueError("Use a slot from 1 through 99")
    return int(value)


def manifest_path(slot):
    n = slot_number(slot)
    return PRIVATE / ("video.ffconcat" if n == 1 else f"video-{n}.ffconcat")


def camera_entry(stage, slot):
    n = slot_number(slot)
    example = json.loads(Path(__file__).with_name(TEMPLATES[stage]).read_text())
    [camera] = example["cameras"]
    if n != 1:
        camera["name"] = f"BM08 {n}"
    video = camera["videoConfig"]
    for key in ("source", "subSource"):
        if key in video:
            if not video[key].endswith(" " + str(manifest_path(1))):
                raise ValueError("Template does not match expected private file")
            video[key] = video[key].removesuffix(str(manifest_path(1))) + str(
                manifest_path(n)
            )
    return camera


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=TEMPLATES)
    parser.add_argument("--slot", type=slot_number, default=1)
    args = parser.parse_args()
    print(json.dumps(camera_entry(args.stage, args.slot), indent=2))
