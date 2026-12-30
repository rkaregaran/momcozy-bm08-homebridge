"""Local checks with fake manifests and synthetic video. No camera or network."""

import json
import runpy
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bm08
import camera_config as config

rewrite = runpy.run_path(str(Path(__file__).with_name("bm08-ffmpeg")))["recording_args"]
PREBUFFER = ["-f", "mp4", "-i", "pipe:0"]
MP4 = [
    "-movflags",
    "frag_keyframe+empty_moov+default_base_moof+omit_tfhd_offset",
    "pipe:1",
]
AUDIO = ["-acodec", "aac", "-profile:a", "aac_low", "-ar", "32000", "-b:a", "64k", "-ac", "1", "-sn", "-dn"]
VIDEO = ["-vcodec", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "main", "-level:v", "3.1", "-preset", "ultrafast", "-tune", "zerolatency", "-filter:v", "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease,scale=trunc(iw/2)*2:trunc(ih/2)*2", "-b:v", "1500k", "-maxrate", "1800k", "-bufsize", "3000k", "-g", "120", "-sc_threshold", "0", "-force_key_frames", "expr:gte(t,n_forced*4)", "-r", "30"]


def recording(source, sound=True):
    args = source + ["-hide_banner"]
    if not sound:
        args += ["-f", "lavfi", "-i", "anullsrc=cl=mono:r=32000"]
    args += ["-f", "mp4"]
    if not sound:
        args += ["-map", "0:v:0", "-map", "1:a:0"]
    args += AUDIO + VIDEO
    if not sound:
        args += ["-shortest"]
    return args + MP4


class Recording(unittest.TestCase):
    def test_sources(self):
        for slot in (1, 2):
            v = config.camera_entry("hksv", slot)["videoConfig"]
            for source in (PREBUFFER, v["source"].split()):
                self.assertEqual(
                    rewrite(recording(source)),
                    source
                    + ["-hide_banner", "-f", "mp4"]
                    + AUDIO
                    + ["-vcodec", "copy"]
                    + MP4,
                )

    def test_keep_muted_mapping(self):
        args = recording(PREBUFFER, False)
        self.assertEqual(
            rewrite(args),
            args[: args.index("-vcodec")] + ["-vcodec", "copy", "-shortest"] + MP4,
        )

    def test_other_operations_unchanged(self):
        for a in [
            ["-version"],
            ["-i", "image", "-frames:v", "1", "-f", "image2pipe", "-"],
            [
                "-i",
                "live",
                "-vcodec",
                "copy",
                "-acodec",
                "libopus",
                "-f",
                "rtp",
                "output",
            ],
            recording(["-i", "unrelated"]),
            PREBUFFER + ["-f", "mp4", "-vcodec", "copy"] + MP4,
            [
                x if x != VIDEO[13] else "drawbox=x=0:y=0:w=100:h=100," + x
                for x in recording(PREBUFFER)
            ],
            recording(PREBUFFER)[:-3] + ["-extra", "unknown"] + MP4,
        ]:
            self.assertEqual(rewrite(a), a)

    def test_stage_config(self):
        initial, sound, final = [
            config.camera_entry(x, 1) for x in ("video", "audio", "hksv")
        ]
        self.assertFalse(initial["videoConfig"]["audio"])
        initial["videoConfig"].update(audio=True, acodec="libopus")
        self.assertEqual(initial, sound)
        self.assertTrue(final["motion"] and final["ffmpegMotionDetection"])
        v = final["videoConfig"]
        self.assertTrue(v["recording"] and v["prebuffer"])
        self.assertEqual(v["acodec"], "libopus")
        self.assertEqual(v["vcodec"], "copy")
        self.assertEqual(v["subSource"], v["source"])

    def test_multiple_cameras(self):
        for stage in config.TEMPLATES:
            first = config.camera_entry(stage, 1)
            second = config.camera_entry(stage, 2)
            self.assertNotEqual(first["name"], second["name"])
            self.assertNotIn("video.ffconcat", json.dumps(second))
            self.assertIn("video-2.ffconcat", second["videoConfig"]["source"])
            self.assertEqual(first, config.camera_entry(stage, 1))
        for value in ("../", "02", 0, -1, 100):
            with self.assertRaises(ValueError):
                config.manifest_path(value)

    def test_never_overwrite(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(config, "PRIVATE", Path(tmp) / "private"),
            patch("builtins.print"),
        ):
            # Use a private directory in this test even when CI runs under root.
            import os

            uid = os.getuid()
            with patch("bm08.os.getuid", return_value=uid or 1):
                if uid == 0:
                    with self.assertRaises(bm08.Problem):
                        bm08.save(b"first")
                    return
                bm08.save(b"first")
                bm08.save(b"second", 2)
                with self.assertRaises(FileExistsError):
                    bm08.save(b"changed", 2)
                self.assertEqual(config.manifest_path(1).read_bytes(), b"first")
                self.assertEqual(config.manifest_path(2).read_bytes(), b"second")
                self.assertEqual(config.manifest_path(2).stat().st_mode & 0o777, 0o600)

    @unittest.skipUnless(
        shutil.which("ffmpeg") and shutil.which("ffprobe"),
        "Install FFmpeg and FFprobe for the synthetic media test",
    )
    def test_synthetic_media(self):
        def ff(args, data=b""):
            return subprocess.run(
                ["ffmpeg", "-v", "error", *args],
                input=data,
                capture_output=True,
                check=True,
                timeout=25,
            ).stdout

        sample = ff(
            ["-f", "lavfi", "-i", "color=c=navy:s=320x180:r=25", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=32000", "-t", "2", "-c:v", "libx264", "-preset", "ultrafast", "-g", "25", "-c:a", "aac", "-f", "mp4"]
            + MP4
        )
        for sound in (True, False):
            result = ff(rewrite(recording(PREBUFFER, sound)), sample)
            self.assertIn(b"moof", result)
            tracks = json.loads(
                subprocess.run(
                    [
                        "ffprobe",
                        "-v",
                        "error",
                        "-i",
                        "pipe:0",
                        "-show_entries",
                        "stream=codec_name,sample_rate",
                        "-of",
                        "json",
                    ],
                    input=result,
                    capture_output=True,
                    check=True,
                    timeout=10,
                ).stdout
            )["streams"]
            self.assertEqual({t["codec_name"] for t in tracks}, {"h264", "aac"})
            self.assertIn("32000", [t.get("sample_rate") for t in tracks])
            pcm = ff(["-i", "pipe:0", "-map", "0:a:0", "-f", "s16le", "pipe:1"], result)
            self.assertGreater(len(pcm), 1000)
            self.assertEqual(any(pcm), sound)
