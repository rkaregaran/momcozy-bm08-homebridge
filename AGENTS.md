# Give this to your agent • Momcozy BM08 to Apple Home

**Goal.** Use my existing BM08 and Homebridge server to publish an authenticated local video feed to Apple Home. Keep the firmware, factory pairing and existing accessories intact. I want the camera to keep working when my laptop sleeps.

If you received this guide by itself, get the [companion repository](https://github.com/rkaregaran/momcozy-bm08-homebridge). Review the code before running it. Treat each step below as conditional on the previous result. The human owner handles private prompts and Apple Home pairing. Keep a working alternative monitor throughout setup.

## Ground rules

- Only work on the camera the owner identifies. No network sweep, default password attempts, app session imports, screen capture, firmware flashing, router changes or port forwarding.
- Never ask for passwords, serials, pairing codes, screenshots of the camera, complete logs or account responses in chat. Run interactive steps in a private terminal controlled by the owner. Avoid remote consoles that record input. Disable debug logs. Do not copy private files to a repository.
- Read-only checks come first. Have the owner approve changes to the camera, plugin installation, Homebridge configuration and any restart. Explain that a fresh sign-in may log out another device, and activation can interrupt monitoring. Stop if someone is relying on this feed.
- This is a community experiment on one US-region BM08. The standalone CLI was adapted from a private Mac app and tested against simulated cloud responses. Do not assume that a different model, region, build or account has the same permissions. The camera and the client must share a trusted LAN for the MAC check.

## 1. Establish identity and inspect the server

Have the owner check the physical model, then locate the serial, LAN IPv4 address and Wi-Fi MAC in Momcozy → Device Info. Confirm the router shows the same lease. The reference camera used a serial beginning with `ppsc`. A MAC check catches stale leases but cannot authenticate a hostile network.

On the Homebridge host, identify the service account, storage directory, installed plugins, Node, FFmpeg and Homebridge versions. Detect any existing Camera FFmpeg platform. The example assumes a Linux service named `homebridge`, its account of the same name, `/var/lib/homebridge` and `/usr/bin/ffmpeg`. Adapt paths on other installations. Verify free space and a rollback path.

If authenticated RTSP already works, preserve the existing password and skip cloud setup. The provided CLI handles dedicated 16-character alphanumeric camera passwords. An existing credential with a different format needs a compatible local player and private configuration. Do not reset a working camera to match this example.

## 2. Check the owner account

Use Python 3.11 or newer with FFprobe on the owner's Mac or Linux machine. The LAN checks use `ping` plus macOS `arp` or Linux `ip neigh`. From the reviewed repository root, run

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v
.venv/bin/python -B bm08.py check
```

The last command is interactive. It signs in to Momcozy, requests a new Meari session, matches the serial, checks the advertised capability and compares the reported service address with the owner's IP. It makes no camera writes. Confirm the owner is using a Momcozy email and password, never Apple or Google credentials.

| Signal on the reference camera | Meaning |
| --- | --- |
| `capability.caps.ovf = 1` | The device advertises ONVIF |
| IoT field `121` | Current switch, 0 off or 1 on |
| IoT field `122` | Sensitive local password setting. Compare in memory only |
| IoT field `123` | Expected ONVIF service at `http://<camera>:8000/onvif/device_service` |

The service address handles camera management. Homebridge needs a media stream. Stop on a region mismatch, access denial, unreadable state, missing capability or unexpected device. If already on, go to step 4.

## 3. Enable only with owner confirmation

Explain the tradeoff before proceeding. Meari's configuration request can place a reversibly encoded local camera password in an HTTPS URL. [Server logs can retain query strings](https://owasp.org/www-community/vulnerabilities/Information_exposure_through_query_strings_in_url). A password change may persist even if activation fails. Have the owner create and store a fresh random 16-character password with upper and lower case letters and digits in their password manager. Use it only for this camera.

```sh
.venv/bin/python -B bm08.py enable
```

This performs a fresh login. Only the owner should enter the passwords and type `ENABLE`. The program rechecks that the camera is off, compares the password and, if needed, sets it while off. It verifies the setting before enabling and checks both values afterward. A missing acknowledgment triggers a readback. Never loop on a write. Direct configuration requests still travel through Meari.

The client checks channel 101 for an RTSP Digest challenge before trying the dedicated credential. It expects a video packet. If this fails after requesting activation, it attempts to switch ONVIF off. If the result is uncertain, inspect the status and check the LAN listener before doing anything else. Do not assume rollback worked.

## 4. Prove the stream independently

```sh
.venv/bin/python -B bm08.py probe
```

This is a LAN-only test. Both channels should require authentication. Report only the codec, dimensions and whether a video packet arrived. Do not save frames. The reference unit used the local account `admin` with the newly verified camera password.

| RTSP path on port 8554 | Measured format | Decision |
| --- | --- | --- |
| `/Streaming/Channels/101` | HEVC, 2880 × 1600 | Verified the main feed |
| `/Streaming/Channels/102` | H.264, 1280 × 720 | Selected for passthrough |

Use `vcodec: copy` only for compatible H.264. If channel 102 differs, stop and assess the actual stream before changing Homebridge. RTSP authentication does not encrypt the video. Keep this on a trusted network.

## 5. Prepare the Pi

Take a Homebridge backup first. Keep configuration and package backups private. The original machine ran Homebridge 2.5.0 with Node 22.17.0 and Camera FFmpeg 4.4.0. Check the [plugin requirements](https://github.com/homebridge-plugins/homebridge-camera-ffmpeg#requirements) before installing anything. Skip installation if already present. On a compatible hb-service Pi the reference install was

```sh
sudo hb-service add @homebridge-plugins/homebridge-camera-ffmpeg@4.4.0 --no-audit --no-fund
```

Copy the reviewed `bm08.py` and `owner_api.py` to a trusted directory readable by the Homebridge account on the Pi. Do not transfer the Mac virtual environment. These LAN-only steps use Python’s standard library and system FFmpeg. In a private interactive terminal on the Pi, from that directory, run

```sh
sudo -u homebridge python3 -B bm08.py prepare-pi
```

The owner supplies the LAN details and **local video password only**. The tool requires an authenticated 720p H.264 packet on channel 102. Typing `SAVE` creates `/var/lib/homebridge/bm08-private/video.ffconcat` with mode 0600 inside a 0700 directory. It refuses to overwrite the file. The file contains a usable plaintext credential. Anyone with service-account or administrator access may be able to read it.

## 6. Verify video as the service account, then merge

Use the service account's private terminal. This test sends JPEG bytes and video output to the null device. Avoid capturing FFmpeg error output because it can include the URL. Stop if either command fails.

```sh
check_bm08_video() {
  sudo -u homebridge /usr/bin/ffmpeg -nostdin -loglevel quiet \
    -protocol_whitelist file,pipe,rtsp,tcp,rtp,udp -f concat -safe 0 \
    -i /var/lib/homebridge/bm08-private/video.ffconcat -an "$@"
}
check_bm08_video -frames:v 1 -c:v mjpeg -f image2pipe - > /dev/null
check_bm08_video -t 8 -c:v copy -progress pipe:1 -f null -
```

Check for a nonzero frame count. The original test also validated a JPEG in memory. Only use `-safe 0` with this trusted, restricted manifest. It permits the absolute RTSP URI.

Merge [homebridge.example.json](https://github.com/rkaregaran/momcozy-bm08-homebridge/blob/main/homebridge.example.json) into the existing `platforms` array. It contains **one platform**, never a replacement for the whole config. If Camera FFmpeg already exists, merge only the new camera and check the existing platform's FFmpeg executable. Avoid duplicates. Preserve unrelated keys, service ownership and access restrictions. Validate the JSON. Compare the result minus your addition with the backup before restarting.

## 7. Restart once and pair

With approval, use the service manager for this installation. A restart briefly takes other accessories offline. On the reference Pi the command was `sudo systemctl restart homebridge`. A running supervisor alone proves very little. Wait for the camera plugin and its separate accessory to load. On this Pi 2 that took about 90 seconds from restart.

Look for the camera in Homebridge logs privately. Never paste the setup code. Verify the new service from another device on the LAN with Bonjour or Avahi. Examples are `dns-sd -B _hap._tcp local.` on macOS and `avahi-browse -pt _hap._tcp` on Linux. Keep unrelated device names private.

The owner adds the **camera** separately on an [iPhone or iPad](https://support.apple.com/en-us/104998) under Home → + → Add Accessory → More Options. Select the new BM08 accessory and enter its HomeKit setup code privately. The camera password and pairing code serve different purposes. Have the owner check moving video, close the setup app, let the laptop sleep and open the stream again.

## 8. Report and recover

Report separately whether account access, ONVIF, authenticated RTSP, Pi output, HomeKit discovery, pairing and moving video passed. Mark anything not tested. Leave audio, recording, firewall rules and internet access unchanged unless separately requested. Local video alone cannot establish offline startup.

If Homebridge fails, undo just the new camera entry or restore the known-good backup if nothing else changed. Restart and verify the existing accessories. Remove only newly created private files after checking they are no longer referenced. If this setup enabled ONVIF, the owner can use `.venv/bin/python -B bm08.py disable` to turn it off. This does not restore a previous password. Verify both the reported state and the local listener. If the owner already paired the camera, they can remove that accessory in Apple Home.
