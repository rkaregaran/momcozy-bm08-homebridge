#!/usr/bin/python3
"""Local BM08 live fanout. Keep one recent video group in memory and start audio live."""

import asyncio
import os
import pathlib
import sys
import time

base = pathlib.Path("/run/bm08-view")
clients = set()
recent = []
header = b""
sequence = b""
picture = None


def reset_time(tag):
    return tag[:4] + bytes(4) + tag[8:]


async def preview(reader, writer):
    try:
        if picture and time.monotonic() - picture[0] <= 6:
            writer.write(picture[1])
            await asyncio.wait_for(writer.drain(), 2)
    finally:
        writer.close()


async def live(reader, writer):
    queue = asyncio.Queue(maxsize=80)
    try:
        clients.add(queue)
        start = None
        while True:
            sound, _ = await asyncio.wait_for(queue.get(), 5)
            if sound is None:
                return
            if sound[0] == 8:
                break
        history = (
            list(recent) if picture and time.monotonic() - picture[0] < 4.6 else []
        )
        if history and sequence:
            # Send only compressed video needed to decode the current picture.
            # Compress the initial group into a short preroll. Audio begins at join.
            writer.write(header + sequence)
            for index, tag in enumerate(history):
                stamp = (index * 2).to_bytes(4, "big")
                if index == 1:
                    writer.write(reset_time(sound))
                writer.write(tag[:4] + stamp[1:] + stamp[:1] + tag[8:])
            if len(history) == 1:
                writer.write(reset_time(sound))
            await asyncio.wait_for(writer.drain(), 2)

        while not writer.is_closing():
            data, keyframe = await asyncio.wait_for(queue.get(), 6)
            if data is None:
                break
            stamp = int.from_bytes(data[7:8] + data[4:7], "big")
            if start is None:
                if history:
                    start = stamp - 2 * len(history)
                    history = None
                else:
                    if not keyframe or not sequence:
                        continue
                    start = stamp
                    writer.write(header + sequence)
            delta = max(0, stamp - start).to_bytes(4, "big")
            writer.write(data[:4] + delta[1:] + delta[:1] + data[8:])
            await asyncio.wait_for(writer.drain(), 2)
    except (TimeoutError, ConnectionError):
        pass
    finally:
        clients.discard(queue)
        writer.close()


async def main(slot):
    global header, sequence, picture
    os.umask(0o077)
    for purpose, handler in [("preview", preview), ("live", live)]:
        socket = base / f"{purpose}-{slot}.sock"
        socket.unlink(missing_ok=True)
        await asyncio.start_unix_server(handler, path=str(socket))
        os.utime(socket, (0, 0))
    args = [
        "/usr/bin/ffmpeg",
        "-nostdin",
        "-v",
        "quiet",
        "-protocol_whitelist",
        "file,pipe,rtsp,tcp,rtp,udp",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        f"/var/lib/homebridge/bm08-private/relay-{slot}.ffconcat",
        "-map",
        "0:v:0",
        "-map",
        "0:a:0",
        "-c",
        "copy",
        "-flush_packets",
        "1",
        "-f",
        "flv",
        "pipe:1",
    ]
    process = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE
    )

    async def read(n):
        return await asyncio.wait_for(process.stdout.readexactly(n), 25)

    header = await read(13)
    if not header.startswith(b"FLV"):
        raise ValueError("invalid header")
    while True:
        head = await read(11)
        size = int.from_bytes(head[1:4], "big")
        if size > 4000000:
            raise ValueError("invalid tag")
        tag = head + await read(size + 4)
        if head[0] not in (8, 9):
            continue
        if head[0] == 9 and tag[12] == 0:
            sequence = reset_time(tag)
            continue
        keyframe = head[0] == 9 and tag[11:13] == b"\x17\x01"
        if keyframe and sequence:
            recent.clear()
            picture = time.monotonic(), header + sequence + reset_time(tag)
            for mode in ("live", "preview"):
                os.utime(base / f"{mode}-{slot}.sock", None)
        if head[0] == 9 and picture:
            if keyframe or (
                recent and len(recent) < 140 and sum(map(len, recent)) < 2000000
            ):
                recent.append(tag)
            else:
                recent.clear()
        for q in tuple(clients):
            if q.full():
                clients.discard(q)
                while not q.empty():
                    q.get_nowait()
                q.put_nowait((None, False))
            else:
                q.put_nowait((tag, keyframe))


if __name__ == "__main__":
    if sys.argv[1:] not in (["1"], ["2"]):
        sys.exit("Expected camera slot 1 or 2")
    asyncio.run(main(int(sys.argv[1])))
