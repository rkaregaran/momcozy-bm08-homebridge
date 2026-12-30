"""Independent, single-device client. Uses only fresh account authorization.
Portions adapted from the MIT projects identified in NOTICES.txt.
"""

import base64
import datetime
import hmac
import http.client
import json
import re
import secrets
import ssl
import time
import uuid
from urllib.parse import urlencode, urlsplit

COZY = "app-api-us-1.cozyinnov.com"
MEARI = "apis-us-west.meari.com.cn"
IOT = "openapi-usce.mearicloud.com"
API = "/v1/app/device/info/get"
CONFIG = "/openapi/device/config"


class Problem(Exception):
    pass


def b64(data):
    return base64.b64encode(data).decode("ascii")


def mac(key, data):
    return b64(hmac.digest(key.encode(), data.encode(), "sha1"))


def password_for_login(password):
    from cryptography.hazmat.primitives.kdf.argon2 import Argon2id

    # Fixed protocol salt from the published Momcozy client (see NOTICES).
    # This is a login transform, unsuitable for storing your own passwords.
    return b64(
        Argon2id(
            salt=base64.b64decode("5waV6ARzSxRgap4h"),
            length=32,
            iterations=2,
            lanes=1,
            memory_cost=4096,
        ).derive(password.encode())
    )


def send_https(host, method, path, headers, body=None):
    if host not in (COZY, MEARI, IOT) or not path.startswith("/"):
        raise Problem("Service address mismatch")
    import certifi

    ctx = ssl.create_default_context(cafile=certifi.where())
    c = http.client.HTTPSConnection(
        host, timeout=35 if host == IOT else 15, context=ctx
    )
    try:
        c.request(method, path, body=body, headers=headers)
        r = c.getresponse()
        if not 200 <= r.status < 300:
            raise Problem("HTTP " + str(r.status))
        data = r.read(4_194_305)
        if len(data) > 4_194_304:
            raise Problem("Large response")
        j = json.loads(data)
        if not isinstance(j, dict):
            raise Problem("Unexpected response")
        return j
    finally:
        c.close()


def number(v):
    return str(v) if re.fullmatch(r"-?\d{1,10}", str(v)) else "unknown"


def origin(url, expected):
    if not isinstance(url, str) or not url:
        raise Problem("Provider address missing")
    u = urlsplit(url if "://" in url else "https://" + url)
    if (
        u.scheme != "https"
        or u.netloc not in (expected, expected + ":443")
        or u.path not in ("", "/")
    ):
        raise Problem("Different provider region")


def device_in(node, serial):
    if isinstance(node, list):
        for d in node:
            yield from device_in(d, serial)
    elif isinstance(node, dict):
        if node.get("snNum") == serial:
            yield node
        else:
            for d in node.values():
                if isinstance(d, (dict, list)):
                    yield from device_in(d, serial)


class Camera:
    def __init__(self, serial, address, notify, send=send_https):
        self.serial = serial
        self.address = address
        self.requested = False
        self.notify = notify
        self.send = send
        self.ident = str(uuid.uuid4())
        self.dev = None
        self.pf = {}
        self.session = {}
        self.enabled = None
        self.support = False

    def cozy(self, path, bearer="", form=None):
        now = datetime.datetime.now().astimezone()
        hours = now.utcoffset().total_seconds() / 3600
        h = {
            "Content-Type": "application/json",
            "Language": "en",
            "CountryCode": "US",
            "Version": "3.4.0",
            "Client": "Android",
            "X-COZY-APPID": "momcozy-0719",
            "DeviceType": "1",
            "deviceId": self.ident,
            "NewFlowEnable": "0",
            "TimeZone": f"GMT{hours:+g}",
            "ZoneId": "America/Los_Angeles",
        }
        if bearer:
            h["Authorization"] = "Bearer " + bearer
        j = self.send(
            COZY,
            "POST" if form else "GET",
            path,
            h,
            json.dumps(form).encode() if form else None,
        )
        if j.get("code") not in (None, 0, "0", 200, "200", "10000000"):
            raise Problem("Momcozy code " + number(j["code"]))
        data = j.get("data", j.get("result", j))
        if not isinstance(data, dict):
            raise Problem("Missing account response")
        return data

    def login(self, email, password):
        self.notify("Signing in to Momcozy")
        obj = self.cozy(
            "/api/app/user/login/v3",
            form={
                "type": 1,
                "email": email,
                "password": password_for_login(password),
                "platForm": "BREAST_PUMP",
                "remember": 0,
            },
        )
        del password
        token = obj.get("token")
        if not token:
            raise Problem("Sign-in was not authorized")
        self.notify("Checking Meari region")
        r = self.cozy("/api/app/third/meari/redirect", token)
        self.notify("Requesting a new Meari session")
        u = self.cozy("/api/app/third/meari/user?intTelCode=1&phoneType=i", token)
        del token, obj
        ext = u.get("extContent") or {}
        redirect = (
            ext.get("cozyRedirect")
            or (r.get("extContent") or {}).get("cozyRedirect")
            or {}
        )
        origin(redirect.get("apiServer"), MEARI)
        if not (ext.get("userID") and ext.get("userToken")):
            raise Problem("No delegated Meari login")
        self.session = {k: ext[k] for k in ("userID", "userToken")}
        self.pf = (ext.get("iot") or {}).get("pfKey") or {}
        self.notify("Checking the paired BM08")
        self.devices()
        if not self.support:
            raise Problem("ONVIF capability not confirmed")
        self.notify("Reading ONVIF status")
        return self.read()

    def devices(self):
        now = datetime.datetime.now().astimezone()
        ts = str(int(now.timestamp() * 1000))
        token = self.session["userToken"]
        params = {
            "phoneType": "i",
            "sourceApp": "161",
            "appVer": "3.11.0",
            "appVerCode": "54",
            "sdkVer": "6.2.2.2026.07.10",
            "funSwitch": "1",
            "lngType": "en",
            "userID": str(self.session["userID"]),
            "signatureMethod": "HMAC-SHA1",
            "signatureVersion": "1.0",
            "signatureNonce": str(int(now.timestamp())),
            "timestamp": now.strftime("%Y-%m-%dT%H:%M:%S%z"),
        }
        params["signature"] = mac(
            token, "&".join(k + "=" + str(params[k]) for k in sorted(params))
        )
        nonce = str(100000 + secrets.randbelow(900000))
        h = {
            "X-Ca-Key": token,
            "X-Ca-Timestamp": ts,
            "X-Ca-Nonce": nonce,
            "X-Ca-Sign": mac(
                token,
                f"api=/ppstrongs/{API}|X-Ca-Key={token}|X-Ca-Timestamp={ts}|X-Ca-Nonce={nonce}",
            ),
        }
        j = self.send(MEARI, "GET", API + "?" + urlencode(params), h)
        if str(j.get("resultCode")) != "1001":
            raise Problem("Meari code " + number(j.get("resultCode")))
        matches = list(device_in(j, self.serial))
        if len(matches) > 1:
            raise Problem("Ambiguous camera match")
        self.dev = next(iter(matches), None)
        if not self.dev:
            raise Problem("No matching serial in provider response")
        if str(self.dev.get("asFriend", False)).lower() not in ("false", "0"):
            raise Problem("Use the owner account")
        cap = self.dev.get("capability") or {}
        if isinstance(cap, str):
            cap = json.loads(cap)
        self.support = str(cap.get("caps", {}).get("ovf")) in ("1", "True")

    def _config(
        self,
        action="get",
        update=None,
        *,
        direct=False,
        confirm=False,
        allow_query=False,
    ):
        # Direct still travels through Meari. Omit the server-cache target.
        # Never log paths or response bodies. Both may contain sensitive values.
        if not self.dev or self.dev.get("snNum") != self.serial or not self.support:
            raise Problem("No verified camera")
        if action == "set":
            if (
                not isinstance(update, dict)
                or set(update) not in ({"121"}, {"122"})
                or not direct
            ):
                raise Problem("Unsupported change")
        elif action != "get":
            raise Problem("Unsupported operation")
        pf = self.pf
        origin(pf.get("openapiDomain"), IOT)
        if not (
            pf.get("accessid")
            and pf.get("accesskey")
            and self.dev.get("deviceSignature")
        ):
            raise Problem("No delegated device access")
        expiry = str(int(time.time()) + 60)
        if update and "122" in update and not allow_query:
            raise Problem("Password transfer not approved")
        method = "GET"
        query = {
            "accessid": pf["accessid"],
            "expires": expiry,
            "action": action,
            "deviceid": self.serial[4:],
            "clientid": str(self.session["userID"]),
            "token": self.dev["deviceSignature"],
            "signature": mac(
                pf["accesskey"],
                method + "\n\n\n" + expiry + "\n" + CONFIG + "\n" + action,
            ),
        }
        if not direct:
            query["target"] = "server"
        if self.dev.get("t") is not None:
            query["t"] = str(self.dev["t"])
        payload = {"code": 100001, "action": action, "name": "iot"}
        if update:
            payload["iot"] = update
        elif confirm:
            payload["iot"] = ["121", "122", "123"]
        else:
            payload["iot"] = ["121", "123"]
        data = b64(json.dumps(payload, separators=(",", ":")).encode())
        headers = {"Cache-Control": "no-store"}
        query["params"] = data
        resp = self.send(IOT, method, CONFIG + "?" + urlencode(query), headers, None)
        if str(resp.get("errid", 0)) != "0":
            raise Problem("Device service code " + number(resp["errid"]))
        if (
            action == "set"
            and resp.get("action") != "set"
            and str(resp.get("code")) != "100001"
        ):
            raise Problem("Update not acknowledged")
        return resp.get("iot") or {}

    def read(self, expected=None, *, direct=False):
        self.enabled = None
        state = self._config(direct=direct, confirm=expected is not None)
        if not isinstance(state, dict) or state.get("123") != self.address:
            raise Problem("Local address not confirmed")
        if str(state.get("121")) not in ("1", "0"):
            raise Problem("Unknown ONVIF state")
        self.enabled = str(state["121"]) == "1"
        if expected is not None:
            if not state.get("122"):
                raise PasswordMismatch("Local password field unavailable")
            if not hmac.compare_digest(str(state["122"]).encode(), expected.encode()):
                raise PasswordMismatch("Local password did not match")
        return self.enabled

    def _write_once(self, values, *, allow_query=False):
        try:
            self._config("set", values, direct=True, allow_query=allow_query)
        except (
            TimeoutError,
            ConnectionError,
            http.client.HTTPException,
            json.JSONDecodeError,
        ):
            self.notify(
                "Reply missing. Checking the camera without repeating the change"
            )
        except Problem as e:
            if str(e) != "Update not acknowledged" and not str(e).startswith("HTTP 5"):
                raise
            self.notify("No acknowledgement. Checking camera state")
        time.sleep(2)

    def activate(self, new_password, *, allow_query=False):
        if not re.fullmatch("[A-Za-z0-9]{16}", new_password):
            raise Problem("Invalid local password format")
        self.requested = False
        self.notify("Checking the camera directly through Meari")
        if self.enabled is not False or self.read(direct=True) is not False:
            raise Problem("Camera state changed")
        encoded = b64(new_password.encode())
        try:
            self.read(encoded, direct=True)
        except PasswordMismatch:
            if self.enabled is not False or not allow_query:
                raise
            self.notify("Setting a dedicated password while ONVIF is off")
            self._write_once({"122": encoded}, allow_query=True)
            self.notify("Verifying the password with the camera")
            try:
                self.read(encoded, direct=True)
            except PasswordMismatch:
                time.sleep(4)
                self.read(encoded, direct=True)
        if self.enabled is not False:
            raise Problem("Unexpected camera state")
        self.notify("Password verified. Enabling ONVIF")
        self.requested = True
        self._write_once({"121": 1})
        self.notify("Confirming ONVIF and password")
        if not self.read(encoded, direct=True):
            time.sleep(4)
            if not self.read(encoded, direct=True):
                raise Problem("ONVIF still reports off")
        return True

    def disable(self):
        if self.read(direct=True) is False:
            return False
        self._write_once({"121": 0})
        if self.read(direct=True):
            raise Problem("ONVIF still reports on")
        return False


class PasswordMismatch(Problem):
    pass
