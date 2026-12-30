# Give this to your agent • Momcozy BM08 to Apple Home

**Goal.** Use my existing BM08 and Homebridge server to publish an authenticated local video feed to Apple Home. Keep the firmware, factory pairing and existing accessories intact. I want the camera to keep working when my laptop sleeps. Add live audio and HomeKit Secure Video only to the extent I authorize.

If you received this guide by itself, get the [companion repository](https://github.com/rkaregaran/momcozy-bm08-homebridge). Review the code before running it. Treat each step below as conditional on the previous result. The human owner handles private prompts and Apple Home pairing. Keep a working alternative monitor throughout setup.

**Choose a starting point.** For working paired video, go to step 8. For working audio, go to step 9. For an additional BM08, read step 11 before preparing files.

## Ground rules

- Only work on the camera the owner identifies. No network sweep, default password attempts, app session imports, screen capture, firmware flashing, router changes or port forwarding.
- Never ask for passwords, serials, pairing codes, screenshots of the camera, complete logs or account responses in chat. Run interactive steps in a private terminal controlled by the owner. Avoid remote consoles that record input. Disable debug logs. Do not copy private files to a repository.
- Read-only checks come first. Have the owner approve changes to the camera, plugin installation, Homebridge configuration and any restart. Explain that a fresh sign-in may log out another device, and activation can interrupt monitoring. Stop if someone is relying on this feed.
- This is a community experiment on two US-region BM08s. The standalone CLI was adapted from a private Mac app and tested against simulated cloud responses. Do not assume that a different model, region, build or account has the same permissions. The camera and the client must share a trusted LAN for the MAC check.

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

Copy the reviewed `bm08.py`, `owner_api.py` and `camera_config.py` to a trusted directory readable by the Homebridge account on the Pi. Do not transfer the Mac virtual environment. These LAN-only steps use Python’s standard library and system FFmpeg. In a private interactive terminal on the Pi, from that directory, run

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

## 8. Add live sound

**Already paired? Start here.** Keep the working camera name, plugin instance, manifest and HomeKit pairing. Do not run `enable` or write a new password if the feed already works. The remaining commands assume the slot 1 manifest from step 5. Substitute the correct filename for other slots.

Get the owner's approval for microphone audio. Back up the working video configuration. Check the stream and the **same FFmpeg binary the plugin uses**. On the reference Pi this was the system binary.

```sh
sudo -u homebridge /usr/bin/ffprobe -v quiet \
  -protocol_whitelist file,pipe,rtsp,tcp,rtp,udp -f concat -safe 0 \
  -i /var/lib/homebridge/bm08-private/video.ffconcat \
  -show_entries stream=codec_type,codec_name,sample_rate,channels,width,height -of json
/usr/bin/ffmpeg -hide_banner -encoders 2>/dev/null | grep -E 'libopus|libfdk_aac| aac '
```

Expect H.264 video and mono `pcm_mulaw` (G.711 μ-law) at 8 kHz on channel 102. Check for an actual audio track and the `libopus` encoder. A missing microphone track cannot be fixed by changing the output codec. If the track or encoder differs, investigate before applying the example.

Test the live path with the output discarded. Require a successful exit, advancing frames and audio output. A quiet room can yield silence. Check sound privately at playback.

```sh
sudo -u homebridge /usr/bin/ffmpeg -nostdin -loglevel quiet \
  -protocol_whitelist file,pipe,rtsp,tcp,rtp,udp -f concat -safe 0 \
  -i /var/lib/homebridge/bm08-private/video.ffconcat \
  -map 0:v:0 -map 0:a:0 -c:v copy -c:a libopus -application lowdelay \
  -frame_duration 20 -ar 24000 -ac 1 -b:a 24k -t 6 -progress pipe:1 -f null -
```

Compare [the audio example](https://github.com/rkaregaran/momcozy-bm08-homebridge/blob/main/homebridge.audio.example.json) with the live video platform. Change only `videoConfig.audio` to `true` and `videoConfig.acodec` to `"libopus"` for the intended camera. The system binary lacked the default `libfdk_aac` encoder. Preserve `vcodec: copy`. Leave talkback off. Restart with approval.

Open the camera in Home, check the volume button and privately verify sound. Close it and reopen it. On the original Pi, both live sessions logged Opus. The example permits one live viewer. Close the Mac viewer before testing the phone. The audio output setting for live video is independent of recorded audio.

## 9. Decide whether to record

Do not enable recording solely because a camera is paired. Confirm all of the following first.

- The owner wants motion clips in iCloud and understands who can view them. Agree on **When Home**, **When Away**, the motion filter and **Record Audio** separately. Leave sharing, notifications, face recognition and activity zones unchanged unless requested.
- An [Apple home hub](https://support.apple.com/en-us/102557) is active and the [iCloud+ plan](https://support.apple.com/guide/icloud/mme054c72692/icloud) covers the intended number of cameras. This requires internet access for the Apple hub. The setup leaves the vendor app available.
- The service account can read the already verified H.264 track. The system FFmpeg has a working AAC encoder for recording. The Pi can sustain motion detection and a short in-memory prebuffer plus live viewing. Check CPU, temperature, memory, stream errors and camera availability under load.
- A fresh backup of the working live video and audio configuration exists. A restart affects other accessories.

### Pick a motion source

The test unit advertised the ONVIF motion topic and accepted a subscription. Event polling timed out twice, and the camera temporarily became unreachable. It recovered without a reset. We stopped polling. **Skip ONVIF event subscriptions for this recipe.** This does not require turning off the camera’s ONVIF setting.

Camera FFmpeg analyzes keyframes from channel 102 locally. Keyframes are intermittent. Brief or subtle movement may be missed and lighting changes can trigger events. The example uses a scene-change threshold of 0.02 and a 12-second motion timeout. This timeout is independent of clip length.

### Pick the recording processor

Camera FFmpeg 4.4.0 transcodes recordings even with live `vcodec: copy`. Our Pi 2 needed 41.5 seconds for a 12-second sample. If the standard processor keeps up, keep it. The custom helper is optional.

On a constrained host the [BM08 helper](https://github.com/rkaregaran/momcozy-bm08-homebridge/blob/main/bm08-ffmpeg) replaces just the recognized recording video-encoding arguments with H.264 passthrough. It preserves AAC, the plugin's audio maps, the silent track when recorded audio is off, and fragmented MP4 packaging. The equivalent test took 13.5 seconds including startup.

**Scope matters.** `videoProcessor` applies to the entire platform. Prebuffered requests arrive through stdin without a camera ID. Use this helper only on a dedicated platform whose cameras all supply compatible native H.264, with no required video transforms or privacy masks. If sharing with other models, leave the platform processor intact. Passthrough keeps the source size, bitrate, frame rate and keyframe spacing. It cannot enforce the hub’s requested encoding parameters. Retest after any plugin or firmware update. An unrecognized command falls back to the plugin's normal conversion.

Run the included tests from the reviewed checkout before installation. The media test requires FFmpeg with libx264 and AAC, and FFprobe. It uses synthetic video and a test tone. Check that it ran rather than skipped. The helper assumes Linux with `/usr/bin/python3` and `/usr/bin/ffmpeg`. Install it once per dedicated platform, from the repository root on the Pi. Review any existing helper before replacing it.

```sh
sudo -u homebridge test -x /usr/bin/python3
sudo -u homebridge test -x /usr/bin/ffmpeg
sudo -u homebridge test -d /var/lib/homebridge/bm08-private
sudo -u homebridge sh -c 'set -C; umask 077; cat > /var/lib/homebridge/bm08-private/bm08-ffmpeg' < bm08-ffmpeg &&
  sudo -u homebridge chmod 700 /var/lib/homebridge/bm08-private/bm08-ffmpeg
```

## 10. Add Secure Video and verify the result

Use [the full platform example](https://github.com/rkaregaran/momcozy-bm08-homebridge/blob/main/homebridge.hksv.example.json) as a comparison. Update the existing BM08. Preserve the original name, other cameras, unrelated settings and service-account ownership.

| Location | Recording settings |
| --- | --- |
| Platform | Use `/var/lib/homebridge/bm08-private/bm08-ffmpeg` only if installed and appropriate. Otherwise keep the working processor. |
| Camera | `motion: true`, `ffmpegMotionDetection: true`, `ffmpegMotionSensitivity: 0.02`, `motionTimeout: 12` |
| Camera’s `videoConfig` | Keep the live audio settings. Add `recording: true`, `prebuffer: true` and `subSource` equal to that camera's existing channel 102 `source`. |

Check the JSON, diff it privately against the backup, restart with approval and wait for BM08 to be advertised. Verify the accessory remains paired, FFmpeg motion detection starts and live sound still works. The plugin starts its prebuffer when Apple Home activates recording. The two ongoing reads plus a live viewer worked on the reference camera. Avoid exposing unfiltered logs, process arguments or private manifests.

In Apple Home, select **the intended camera → Accessory Settings → Recording Options**. On the original setup we selected **Stream and Record** (also called **Stream & Allow Recording**) for both home and away. Under **More Options**, we selected **Any Motion is Detected** and switched **Record Audio** on. Follow the owner's choices. If the controls are missing, allow time for the new HomeKit services to sync, reopen Home and check the owner’s iPhone. We kept the original pairing. Verify both effective modes and the audio switch after sync.

1. Confirm the plugin received a recording configuration and reports recording active for the current occupancy mode. Live sound alone does not confirm recorded sound.
2. Have the owner walk through the view for about 10 seconds when convenient, then step out. Do not ask for a clip. Watch for motion detection, a recording stream request from the hub, nonzero fragments and a normal close in the private log.
3. Confirm a **new clip for that BM08** appears on the [Home timeline](https://support.apple.com/guide/home/cameras-hmeb54708fc8/mac). Check that playback advances. Have the owner check sound privately if requested. Distinguish a configured Away mode from a test while everyone is actually away.
4. Reopen live view and check other accessories. In the original test Home showed clips of 16 and 68 seconds. We played the shorter clip and verified the recorded-audio flag. We did not grade the sound or independently test an occupancy transition.

## 11. Add another camera without replacing the first

Confirm the iCloud+ plan covers both cameras. Record the first camera's working configuration and pairing status before making changes. Use a distinct name, dedicated random password and private manifest for each camera. Verify the new unit's model, current LAN address and MAC against Momcozy Device Info before applying the owner checks in steps 1–4.

**A shared camera can stream in Momcozy and still fail the owner check.** On the second test unit, sign-in succeeded but the provider marked the camera as shared, and the setup client stopped before writing. Use the account that originally paired that camera. In our test, the household reset **only the second unit** and paired it to the intended owner account in Momcozy. A reset is optional if the original owner can sign in. Resetting can remove the unit's configuration and sharing, so have the owner decide and verify live view and the current device details afterward. The next private owner sign-in succeeded and enabled ONVIF.

On the Pi, use the updated `bm08.py`, `owner_api.py` and `camera_config.py` together.

```sh
sudo -u homebridge python3 -B bm08.py prepare-pi --slot 2
python3 -B camera_config.py video --slot 2
python3 -B camera_config.py audio --slot 2
python3 -B camera_config.py hksv --slot 2
```

The first command tests the new feed and offers to write `video-2.ffconcat` exclusively. The rest print alternative camera objects for one entry. On the second test unit we verified channel 102 as 720p H.264 with mono 8 kHz G.711 μ-law and tested Opus on the Pi before merging. Then we used the full `hksv` entry in one restart.

1. Back up the working config and FFmpeg helper privately. Append only the new camera object to the existing `cameras` array. Compare the result with the backup after excluding the new entry. For recording, check that the second camera's `source` and `subSource` both reference `video-2.ffconcat`. Leave the original camera entry, pairing and manifest in place.
2. If you installed the old single-camera helper, compare it with the current helper before updating. The current helper recognizes the numbered manifests and handles compatible prebuffered recording requests. The processor is shared by the platform, so apply the compatibility checks in step 9 to both cameras.
3. Restart once. Wait for both accessories to advertise and verify the first is still paired. Pair the second accessory separately in the owner's Home app. Apply the owner's recording choices to the second camera. In our test we enabled recording for home and away with any motion and recorded audio.
4. Run the six-second video and Opus check from step 8 for both manifests concurrently, with output discarded. Use the same FFmpeg and service account as Homebridge. Check for advancing video frames, successful audio encoding and recent media errors. Both checks completed on the Pi 2.
5. Open both Home live feeds at the same time on separate Apple devices. Check video and sound on both. Trigger motion at each camera, then play a newly created clip from each timeline and check its sound. Keep playback private. Check the pairing and recording flags for both devices and look for recording requests, fragments and normal closes in the private log.

**Results.** Both simultaneous live feeds and a fresh clip from each timeline played with sound. Homebridge reported recording and recording audio active for both. Its log confirmed completed recordings for camera two. The owner verified the first camera's new clip in Home. This tested two units on one Pi for live viewing and per-camera recording. It did not measure sustained load, require the two clips to be created concurrently or test an occupancy transition.

If the first feed degrades, undo the new camera entry and restore the original processor if you changed it. Restart and verify the first camera is still paired and streams with sound.

## 11a. Speed up previews and let two people view each camera

For an existing installation, check the owner’s symptoms and time a few opens first. Follow the [optional fast startup guide](https://github.com/rkaregaran/momcozy-bm08-homebridge/blob/main/FAST-START.md). Preserve the existing pairings. Start with two slots per camera and shorter probes. If starting a feed is still slow, the tested setup uses MediaMTX and a small in-memory video buffer to let a new viewer start between keyframes. Use the relay only on loopback and keep generated credentials private.

The Pi sent its first video packets in 1.37–1.42 seconds individually. With four concurrent local test receivers, all had audio and video within three seconds. Verify perceived speed in Home separately. Test two devices watching the same camera and confirm fresh recordings on both cameras. Retain the original direct inputs for recording and fallback.

## 12. Report and recover

Report the results of each stage separately, including any untested features. Keep the working app and internet access intact. Local video does not establish offline startup.

- **Recording** — switch both Home modes to Stream if the owner wants to stop recording. Restore the previous camera entry and processor to stop motion detection and prebuffering. Restart and verify live sound. Previously saved clips follow Apple’s retention policy.
- **Live sound** — before recording is added, return `audio` to its previous value and restore or remove `acodec` as appropriate. If recording is active, review its sound requirements first.
- **Homebridge** — undo just your changes, preserving unrelated accessories. Restore a full backup only if nothing else changed. Verify the service and existing cameras. Remove only unused files you created with owner approval.
- **Camera** — if this setup enabled ONVIF and the owner wants it off, use `.venv/bin/python -B bm08.py disable`. A password change may persist. Verify the state and listener. Never remove an existing pairing just to refresh Home’s controls.
