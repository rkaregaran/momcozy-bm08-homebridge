"""No real credentials, camera streams or network services."""

import asyncio
import json
import runpy
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import relay_config
import view
from camera_config import camera_entry

route = runpy.run_path(str(Path(__file__).with_name("bm08-ffmpeg")))["warm_input"]


class FastStart(unittest.TestCase):
    def test_routing(self):
        for slot in (1, 2):
            source = camera_entry("hksv", slot)["videoConfig"]["source"].split()
            output = ["-codec:v", "copy", "-srtp_out_suite", "placeholder"]
            with patch("os.stat", return_value=Mock(st_mtime=time.time())):
                self.assertIn(
                    f"unix:/run/bm08-view/live-{slot}.sock", route(source + output)
                )
                for fmt in ("image2", "image2pipe"):
                    self.assertIn(
                        f"unix:/run/bm08-view/preview-{slot}.sock",
                        route(source + ["-frames:v", "1", "-f", fmt, "-"]),
                    )
                for args in [source + ["-f", "mp4"], source + ["-vf", "select"]]:
                    self.assertEqual(route(args), args)
            with patch("os.stat", return_value=Mock(st_mtime=time.time() - 7)):
                self.assertEqual(route(source + output), source + output)
            with patch("os.stat", side_effect=FileNotFoundError()):
                self.assertEqual(route(source + output), source + output)

    def test_private_relay(self):
        files = relay_config.build(["source-one", "source-two"])
        settings = json.loads(files["relay.yml"])
        self.assertEqual(settings["rtspAddress"], "127.0.0.1:18554")
        users = settings["authInternalUsers"]
        self.assertNotEqual(users[0]["pass"], users[1]["pass"])
        for i, user in enumerate(users, 1):
            self.assertEqual(
                user["permissions"], [{"action": "read", "path": f"cam{i}"}]
            )
            self.assertIn(user["pass"], files[f"relay-{i}.ffconcat"])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            conflict = root / "relay-2.ffconcat"
            conflict.write_bytes(b"original")
            with self.assertRaises(FileExistsError):
                relay_config.create(root, files)
            self.assertEqual(list(root.iterdir()), [conflict])
            self.assertEqual(conflict.read_bytes(), b"original")


class Buffer(unittest.IsolatedAsyncioTestCase):
    async def test_large_frame_group_keeps_live_audio_early(self):
        writer = Mock()
        writer.drain = AsyncMock()
        writer.is_closing.return_value = False
        sound = bytes([8]) + bytes(10) + b"fresh"
        group = [bytes([9]) + bytes(10) + bytes([i]) for i in range(100)]
        with (
            patch.object(view, "recent", group),
            patch.object(view, "sequence", b"seq"),
            patch.object(view, "picture", (time.monotonic(), b"frame")),
        ):
            task = asyncio.create_task(view.live(None, writer))
            await asyncio.sleep(0)
            queue = next(iter(view.clients))
            queue.put_nowait((sound, False))
            queue.put_nowait((None, False))
            await asyncio.wait_for(task, 2)
        writes = [call.args[0] for call in writer.write.call_args_list]
        self.assertEqual(writes[:3], [b"seq", group[0], sound])
        self.assertEqual(len(writes), 102)
        self.assertFalse(view.clients)

    async def test_stale_preview_skipped(self):
        writer = Mock()
        writer.drain = AsyncMock()
        with patch.object(view, "picture", (time.monotonic() - 10, b"old")):
            await view.preview(None, writer)
        writer.write.assert_not_called()
        writer.close.assert_called_once()
