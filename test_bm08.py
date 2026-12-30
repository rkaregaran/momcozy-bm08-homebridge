"""Offline tests. No real devices, accounts or network connections."""

import base64
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import bm08
import owner_api as api

HOST = "10.0.0.42"
SERIAL = "ppsc" + "0" * 16
ADDRESS = f"http://{HOST}:8000/onvif/device_service"
PASSWORD = "Sample" + "0" * 10


class Simulation:
    def __init__(self):
        self.state = {"121": 0, "123": ADDRESS}
        self.writes = []
        self.lost_reply = False
        self.omit_password = False
        self.wrong_device = False
        self.friend = False
        self.reject = False

    def send(self, host, method, path, headers, body=None):
        if host == api.COZY:
            if method == "POST":
                assert b"fake login" not in body
                return {"result": {"token": "mock"}}
            if "redirect" in path:
                return {
                    "result": {"extContent": {"cozyRedirect": {"apiServer": api.MEARI}}}
                }
            return {
                "result": {
                    "extContent": {
                        "userID": 1,
                        "userToken": "mock",
                        "iot": {
                            "pfKey": {
                                "openapiDomain": api.IOT,
                                "accessid": "demo",
                                "accesskey": "mock",
                            }
                        },
                    }
                }
            }
        if host == api.MEARI:
            return {
                "resultCode": 1001,
                "ipc": [
                    {
                        "snNum": "unknown" if self.wrong_device else SERIAL,
                        "deviceSignature": "mock",
                        "asFriend": self.friend,
                        "capability": json.dumps({"caps": {"ovf": 1}}),
                    }
                ],
            }
        assert host == api.IOT and method == "GET"
        params = parse_qs(urlsplit(path).query)
        req = json.loads(base64.b64decode(params["params"][0]))
        if req["action"] == "get":
            return {
                "iot": {
                    k: v
                    for k, v in self.state.items()
                    if k in req["iot"] and not (k == "122" and self.omit_password)
                }
            }
        assert "target" not in params
        self.writes.append(req["iot"])
        if self.reject:
            return {"errid": 401}
        self.state.update(req["iot"])
        if self.lost_reply:
            raise TimeoutError
        return {"action": "set"}


class TestOwner(unittest.TestCase):
    def setUp(self):
        self.device = Simulation()
        self.camera = api.Camera(SERIAL, ADDRESS, lambda _: None, self.device.send)
        sleeper = patch("owner_api.time.sleep")
        sleeper.start()
        self.addCleanup(sleeper.stop)

    def login(self):
        self.assertFalse(self.camera.login("fake@example.invalid", "fake login"))
        self.assertEqual(self.device.writes, [])

    def test_check(self):
        self.login()
        with self.assertRaises(api.Problem):
            self.camera.activate(PASSWORD)
        self.assertEqual(self.device.writes, [])

    def test_wrong_serial(self):
        self.device.wrong_device = True
        with self.assertRaises(api.Problem):
            self.login()

    def test_shared(self):
        self.device.friend = True
        with self.assertRaises(api.Problem):
            self.login()

    def test_wrong_address(self):
        self.device.state["123"] = "different"
        with self.assertRaises(api.Problem):
            self.login()

    def test_lost_replies(self):
        self.login()
        self.device.lost_reply = True
        self.assertTrue(self.camera.activate(PASSWORD, allow_query=True))
        self.assertFalse(self.camera.disable())
        self.assertEqual(
            self.device.writes,
            [{"122": api.b64(PASSWORD.encode())}, {"121": 1}, {"121": 0}],
        )

    def test_password_already_set(self):
        self.login()
        self.device.state["122"] = api.b64(PASSWORD.encode())
        self.camera.activate(PASSWORD, allow_query=True)
        self.assertEqual(self.device.writes, [{"121": 1}])

    def test_write_denied(self):
        self.login()
        self.device.reject = True
        with self.assertRaises(api.Problem):
            self.camera.activate(PASSWORD, allow_query=True)
        self.assertEqual(self.device.state["121"], 0)

    def test_unverifiable_password(self):
        self.login()
        self.device.omit_password = True
        with self.assertRaises(api.Problem):
            self.camera.activate(PASSWORD, allow_query=True)
        self.assertEqual(self.device.state["121"], 0)
        self.assertEqual(len(self.device.writes), 1)

    def test_video_failure_disables(self):
        self.login()
        with (
            patch("bm08.identity"),
            patch("bm08.socket.create_connection"),
            patch("bm08.probe", side_effect=api.Problem("no video")),
            patch("builtins.print"),self.assertRaises(api.Problem)
        ):
            bm08.enable(self.camera, HOST, "unused", PASSWORD)
        self.assertEqual(self.device.state["121"], 0)

    def test_anonymous_refused(self):
        sock = MagicMock()
        sock.__enter__.return_value.recv.return_value = b"RTSP/1.0 200 OK\r\n\r\n"
        with (
            patch("bm08.socket.create_connection", return_value=sock),
            patch("bm08.subprocess.run") as run,
        ):
            with self.assertRaises(api.Problem):
                bm08.probe(HOST, 101, PASSWORD)
            run.assert_not_called()

    def test_manifest(self):
        data = bm08.manifest(HOST, 102, PASSWORD)
        self.assertIn(b"/Streaming/Channels/102", data)
        for ip in ["127.0.0.1", "example.invalid", "203.0.113.2"]:
            with self.assertRaises((ValueError, api.Problem)):
                bm08.manifest(ip, 102, PASSWORD)
        with self.assertRaises(api.Problem):
            bm08.manifest(HOST, 102, "unsafe\nname")


if __name__ == "__main__":
    unittest.main()
