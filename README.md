# Momcozy BM08 → Homebridge → Apple Home

My BM08 had an ONVIF switch I couldn’t find anywhere in the Momcozy app. The camera reported that it supported ONVIF and that the switch was off. I signed in with my owner account, enabled it through Meari and got a local RTSP feed into Homebridge. No firmware changes. The laptop can sleep.

**[Give this guide to your agent](AGENTS.md)** or follow it yourself. It includes the sign-in flow, checks before changing anything, private credential storage, the Homebridge merge, pairing and rollback.

```text
Setup once     Owner → Momcozy → Meari → BM08
Local viewing  BM08 → authenticated RTSP → Raspberry Pi → Apple Home
```

This is an unofficial experiment on one camera. The cloud is involved during activation. I haven’t established that the camera will start offline after losing power. Keep another monitor available while testing. Don’t expose the camera to the internet.

## The part that made a Pi 2 work

The main stream was 2880 × 1600 HEVC. The second stream was 1280 × 720 H.264. Using channel 102 let a Raspberry Pi 2 Model B pass video through to HomeKit without transcoding. The [example platform](homebridge.example.json) uses one live stream with audio and recording off.

| Check on the original setup | Result |
| --- | --- |
| Stock firmware family | `ppstrong-c40ca-m_general_r4`, version `5.7.6` |
| Owner sign-in | US Momcozy email login, fresh delegated Meari session |
| Before activation | ONVIF and RTSP connections refused |
| After activation | Both RTSP paths required Digest authentication |
| Homebridge host | Node 22.17.0, Homebridge 2.5.0, Camera FFmpeg 4.4.0, system FFmpeg 5.1.5 |
| Service account | Verified a JPEG in memory and 175 H.264 frames in an eight-second FFmpeg test |
| Apple Home | Standalone accessory advertised and reachable from a second machine |

## What actually happened

1. The Momcozy Mac app showed live video. Traffic measurements suggested the app was already receiving roughly 3 Mbps directly from the camera. That still left us without a stream Homebridge could open.
2. The BM04 integration gave us the first login step. Its camera provider is Tuya. Our BM08 used Meari. We built a separate client that asks Momcozy for a fresh Meari session after sign-in.
3. Our first parser expected a nested device list. The actual response put the cameras at the top level. Matching the serial revealed ONVIF capability, switch state and the local management address.
4. Our first password write timed out. We stopped before enabling video. The next version checked what the camera reported before writing, used Meari’s device-directed configuration request and checked again after a missing reply. We cannot tell from the timeout alone whether the earlier write took effect.
5. Once the separate camera password matched, the client turned ONVIF on and checked the password and switch again. We verified a login challenge and an authenticated video packet. ONVIF on port 8000 handles management. The video came from RTSP on port 8554.
6. We transferred the dedicated password privately over SSH, tested the feed as the Homebridge service account, backed up the configuration, added one platform and restarted. Discovering the new standalone camera took about 90 seconds on this Pi.

## What's here

The Python CLI is a portable adaptation of the original Mac setup app. The public version uses private interactive prompts and expects you to generate a dedicated camera password in your password manager. The original app generated it in its window. The public version tests the two observed RTSP paths directly and leaves editing Homebridge to you or your agent.

| Command | Effect |
| --- | --- |
| `check` | Signs in and reads the camera state. Default action |
| `enable` | Requests confirmation before writing a local password and enabling ONVIF |
| `probe` | Tests video over the LAN without signing in to Momcozy |
| `prepare-pi` | Tests channel 102 and offers to create a private FFmpeg input file |
| `disable` | Requests confirmation before shutting off ONVIF |

### Try the offline tests

Use Python 3.11+ from the repository root. This test suite uses simulated devices and no real credentials.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -B -m unittest -v
.venv/bin/python -B bm08.py --help
```

Review the code before entering credentials. The CLI has been tested with simulated provider responses. The original Mac client was used on the physical camera. If the model, serial format, account region, endpoint or media format differs, stop and investigate. A vendor update could break this.

### Privacy

The camera password is distinct from your account password. The Meari configuration service may retain a reversibly encoded camera password in HTTPS request logs. Use a unique password. The Pi’s private FFmpeg file also contains that password. Protect backups. RTSP Digest authenticates the client, while the video travels on the LAN without transport encryption.

Never post real camera identifiers, passwords, session data, pairing codes, footage, configuration dumps or full logs in issues. A useful report includes the command, failure stage, numeric error if present, and software versions.

## Credit

- [BM04 Home Assistant integration](https://github.com/nmehlei/ha-momcozy-baby-monitor) and [the Momcozy login implementation](https://github.com/nmehlei/tuya-ipc-p2p-sdk/blob/ad6a1cb48ad776988a7aff7efc837da8d5b70cd7/src/tuya_ipc_p2p_sdk/momcozy.py) provided the sign-in reference.
- [CloudEdge/Meari](https://github.com/ajeanney/Ha-CloudEdge-Meari/tree/main/custom_components/cloudplus) provided the IoT field mapping and request format. [PyCloudEdge](https://github.com/fradaloisio/pycloudedge/blob/main/cloudedge/client.py) explains device-directed requests.
- [Camera FFmpeg](https://homebridge-plugins.github.io/homebridge-camera-ffmpeg/configuration/) documents codec passthrough and pairing. [FFmpeg](https://ffmpeg.org/ffmpeg-formats.html#concat-1) documents the concat input file.
- [Third-party notices](NOTICES.txt) cover the adapted code. This project is independent of Momcozy, Meari and Apple.
