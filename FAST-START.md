# Faster live video and previews on the BM08

Start with working live video, audio and recording. The [agent guide](AGENTS.md) covers that setup. This optional upgrade was tested with two BM08s on a Pi 2 running Camera FFmpeg 4.4.0. The public scripts adapt the private installation for the standard paths in this repo. Read through the rollback section before starting.

## What changed

An open stream looked about 200 ms ahead of Momcozy in an informal side-by-side comparison on a Mac. Opening that stream still took about five seconds on an iPhone. Homebridge logged 5.42 and 5.72 seconds to first frames on one camera. Slow previews took 5–9 seconds.

Each BM08 sent a keyframe roughly every four seconds. A new viewer joining just after one could wait almost that long for the next. Shorter FFmpeg probes and a persistent RTSP connection alone still felt slow. The change that made a noticeable difference on the phone was keeping the most recent keyframe and the video frames after it available in memory.

- MediaMTX maintains an additional connection to channel 102 on each camera. It listens on TCP loopback only and gives each local reader a separate password and read permission for its own path.
- One [view process](view.py) per camera uses FFmpeg to copy H.264 and G.711 into an in-memory FLV stream. It gives previews the last keyframe. For a live view it sends the recent compressed video frames close together, then passes through the incoming stream. The microphone starts live. A preview can be a few seconds old.
- The [FFmpeg helper](bm08-ffmpeg) checks the private socket timestamp at launch. Missing or stale sockets fall back to the direct input. A failure partway through a session can still require reopening Home. Motion detection and Secure Video continue to use the camera directly, so allow for three persistent camera connections per unit.

## Field results

| Test on the Pi | Observed result |
| --- | --- |
| First encrypted video packet, one camera at a time | 1.42 s and 1.37 s |
| First encrypted audio packet, same runs | 1.44 s and 1.39 s |
| Four simultaneous local receivers, two per camera | All four received both tracks within 2.42–2.96 s from their respective launches |
| Two rounds of paired Homebridge preview commands | 2.11–2.45 s, four valid JPEGs |
| Six-second decode checks | Both feeds decoded with sound across the transition to live |

These are small samples. The live test timed local encrypted packets from the Pi. The owner separately confirmed a noticeable improvement on the iPhone. Four local test receivers exercise the Pi’s media path. The Home app, Wi-Fi and display add time. The earlier two-camera playback test is described in [step 11](AGENTS.md#11-add-another-camera-without-replacing-the-first).

## Upgrade a working installation

1. Confirm the owner wants two viewers and a continuously connected video buffer. Pick a time when a restart is safe. Back up the active Homebridge config, original private manifests and installed processor privately. Record the current pairing and recording status. Check available CPU and memory. Keep existing names and pairings.
2. Confirm that the Homebridge service runs as `homebridge`, its private directory is mode 0700, and the direct inputs are mode 0600. Use the exact slot names from the guide. The example requires Linux, systemd with LoadCredential, Python 3.11+, FFmpeg with FLV, Unix sockets and Opus, and the BM08 H.264 and mono G.711 inputs. Check for port conflicts on 18554. Apply the dedicated-platform and video-filter checks in step 9 of the guide.
3. Take the viewer and probe changes first. In each camera’s `videoConfig`, set `maxStreams` to `2`. Prefix the original `source` with `-analyzeduration 500000 -probesize 65536 ` once. Set `stillImageSource` to `-threads 1 -skip_frame nokey ` followed by the resulting source. Keep the original `subSource`. Append these two lines once to each **direct** private ffconcat file after the existing options.

```text
option analyzeduration 500000
option probesize 65536
```

Validate both tracks, restart Homebridge and recheck both cameras. Stop here if this meets the owner's needs. Each additional direct viewer needs a camera connection. A two-viewer limit can help when an earlier session lingers.

### Add the local relay and buffer

Download the correct Linux binary from the [official MediaMTX release](https://github.com/bluenviron/mediamtx/releases/tag/v1.23.0) and verify the published archive checksum. The reference Pi used ARMv7. Extract the binary to a private staging directory. Review the scripts and unit files here. The following assumes a new install and a reviewed checkout on the Pi. Set `MTX_BINARY` to the verified executable’s absolute path. Check existing files first. Run the repository tests as described in the [README](README.md).

```sh
sudo install -d -m 0755 /opt/bm08-mediamtx
sudo install -m 0755 "${MTX_BINARY:?Set MTX_BINARY first}" /opt/bm08-mediamtx/mediamtx
sudo install -m 0644 view.py /opt/bm08-mediamtx/view.py
sudo install -m 0644 bm08-relay.service bm08-view@.service /etc/systemd/system/
sudo -u homebridge python3 -B relay_config.py --cameras 2
```

Use `--cameras 1` and omit the second service instance for a single camera. The [generator](relay_config.py) reads the direct inputs, creates `relay.yml` and writes one `relay-N.ffconcat` per slot in the private directory. These files contain plaintext secrets. Keep them out of logs, repositories and shared backups. The generator refuses to overwrite files. If a camera address or password changes, update its direct input and regenerate the relay files together after moving the old set to private backup.

```sh
sudo systemctl daemon-reload
sudo systemctl start bm08-relay bm08-view@1 bm08-view@2
sudo systemctl is-active bm08-relay bm08-view@1 bm08-view@2
ss -lnt 'sport = :18554'
sudo -u homebridge sh -c 'stat -c "%n %y" /run/bm08-view/*.sock'
```

The listener should show only `127.0.0.1:18554`. Use a private shell as the service account for socket checks if the directory is inaccessible. Wait for the first keyframes and verify timestamps advance over two intervals. Test the inputs as the service account. This example discards the picture and sound. Repeat with slot 2.

```sh
sudo -u homebridge /usr/bin/ffmpeg -nostdin -v quiet -xerror \
  -analyzeduration 100000 -probesize 262144 -fpsprobesize 0 -f flv \
  -i unix:/run/bm08-view/live-1.sock -map 0:v:0 -map 0:a:0 \
  -t 6 -c:a libopus -ar 24000 -progress pipe:1 -f null -
```

Check for exit zero, advancing frames and `progress=end`. A too-small probe missed the microphone track in testing. Once the socket tests pass, install the reviewed helper at the working processor path. The following assumes the full recording example and a prior private backup of the existing helper.

```sh
sudo install -o homebridge -g homebridge -m 0700 bm08-ffmpeg /var/lib/homebridge/bm08-private/bm08-ffmpeg.new
sudo mv /var/lib/homebridge/bm08-private/bm08-ffmpeg.new /var/lib/homebridge/bm08-private/bm08-ffmpeg
sudo systemctl enable bm08-relay bm08-view@1 bm08-view@2
```

If the processor path already matched, new sessions pick up the helper. Otherwise update the platform’s `videoProcessor` only after reviewing every camera on it, validate the diff, and restart with the owner’s approval.

### Verify in Home

Time a few cold opens on the same network. Check preview freshness, startup, smooth catch-up and microphone sync. Open the same camera on two devices, repeat on the second, and trigger fresh clips on each. Check motion, playback, recorded audio and CPU load. Compare actual app behavior with the Pi timings. Preserve only timing and status summaries.

### Roll back

Restore the backed-up processor first. If the platform path changed, restore that path and restart Homebridge. Confirm direct viewing before stopping the relay.

```sh
sudo systemctl disable --now bm08-view@1 bm08-view@2 bm08-relay
```

To undo the viewer and probing changes too, restore the original per-camera fields and direct manifests privately, preserve unrelated edits and restart. Recheck pairing, live audio and recording. Keep the original ONVIF settings and pairings.
