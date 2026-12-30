# Momcozy BM08 → Homebridge → Apple Home

My BM08 had an ONVIF switch I couldn’t find anywhere in the Momcozy app. The camera reported that it supported ONVIF and that the switch was off. I signed in with my owner account, enabled it through Meari and got a local RTSP feed into Homebridge. No firmware changes. The laptop can sleep.

**[Give this guide to your agent](AGENTS.md)** or follow it yourself. It covers setup, upgrades, verification, rollback and adding another BM08.

```text
Setup once     Owner → Momcozy → Meari → BM08
Local viewing  BM08 → authenticated RTSP → Raspberry Pi → Apple Home
Recording      Raspberry Pi → Apple home hub → iCloud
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
| Apple Home | Paired as a standalone accessory. Live Opus and motion-triggered recordings verified. |

## Video, sound and recording

| Stage | Example | Verified on the Pi 2 |
| --- | --- | --- |
| Live video | [Video configuration](homebridge.example.json) | Channel 102 supplies 720p H.264 for passthrough. |
| Live sound | [Audio configuration](homebridge.audio.example.json) | The stream includes mono G.711 μ-law. System FFmpeg encodes it as Opus for Apple Home. |
| HomeKit Secure Video | [Recording configuration](homebridge.hksv.example.json) | Local motion detection and prebuffering produced playable clips in Apple Home. Clips use AAC when Record Audio is enabled. |

If the camera is already paired, start at step 8 in the [agent guide](AGENTS.md#8-add-live-sound). Keep the existing camera name, pairing and password. In Apple Home, choose When Home and When Away recording modes and set Record Audio separately. Secure Video requires a compatible home hub and an iCloud+ plan that covers the cameras you want to record. The reference camera kept its internet connection and Momcozy app access. See [Apple’s camera settings](https://support.apple.com/guide/home/cameras-hmeb54708fc8/mac) and [iCloud+ camera limits](https://support.apple.com/guide/icloud/mme054c72692/icloud).

ONVIF motion polling stalled on the reference camera. Camera FFmpeg’s local scene detection on channel 102 worked. Camera FFmpeg 4.4.0 took 41.5 seconds to transcode a 12-second test sample on the Pi 2. Copying the source H.264 instead brought that down to 13.5 seconds. The [optional FFmpeg helper](bm08-ffmpeg) reproduces that change while preserving AAC, the audio-off mapping and fragmented MP4. Install it only on a dedicated platform whose cameras all have compatible H.264 feeds. The agent guide covers installation, verification and rollback.

## A second BM08

Use a new password, a distinct name and a separate private manifest. On the Pi, run the updated `prepare-pi` as the Homebridge account with `--slot 2`. After verifying the new stream, print a single camera object to merge into the existing `cameras` array.

```sh
python3 -B camera_config.py video --slot 2
```

Use `audio` or `hksv` to print the corresponding configuration when ready for that stage. Slot 2 uses `video-2.ffconcat` and leaves the original entry and manifest in place. Slot isolation was tested locally. Simultaneous operation of two physical cameras on one Pi still needs testing. See [the second-camera walkthrough](AGENTS.md#11-add-another-camera-without-replacing-the-first).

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

Use Python 3.11+ from the repository root. The tests use simulated devices and synthetic media. For the recording test, install FFmpeg with libx264 and AAC, plus FFprobe.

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
