"""LiveKit subscriber owned by the isolated vision process."""

import asyncio
import time

import numpy as np
from livekit import rtc


def upright(event):
    # SDK conversion handles padded input planes and produces packed RGB.
    frame = event.frame
    if frame.type != rtc.VideoBufferType.RGB24:
        frame = frame.convert(rtc.VideoBufferType.RGB24)
    pixels = np.frombuffer(frame.data, np.uint8).reshape(frame.height, frame.width, 3)
    return np.rot90(pixels, -int(event.rotation)).copy()


class Camera:
    def __init__(self, fps):
        self.room = rtc.Room()
        self.period = 1_000_000 / fps
        self.latest = asyncio.Queue(maxsize=1)
        self.task = None
        self.dropped = self.skipped = self.received = 0
        self.started = time.monotonic()

    async def join(self, url, token, identity, sid):
        def select(pub, participant):
            if participant.identity == identity and pub.sid == sid and pub.kind == rtc.TrackKind.KIND_VIDEO:
                pub.set_subscribed(True)

        @self.room.on("track_subscribed")
        def subscribed(track, pub, participant):
            if participant.identity == identity and pub.sid == sid and not self.task:
                self.task = asyncio.create_task(self.drain(track))

        self.room.on("track_published", select)
        await self.room.connect(url, token, options=rtc.RoomOptions(auto_subscribe=False))
        for participant in self.room.remote_participants.values():
            for publication in participant.track_publications.values():
                select(publication, participant)

    async def drain(self, track):
        stream = rtc.VideoStream(track, capacity=1)
        first = None
        due = 0
        try:
            async for event in stream:
                self.received += 1
                if first is None:
                    first = event.timestamp_us
                stamp = event.timestamp_us - first
                if stamp < 0:
                    raise RuntimeError("Camera clock reset")
                if stamp + 2000 < due:
                    self.skipped += 1
                    continue
                due = max(due + self.period, stamp + self.period / 2)
                if self.latest.full():
                    self.latest.get_nowait()
                    self.dropped += 1
                self.latest.put_nowait((stamp, event, time.monotonic()))
        finally:
            await stream.aclose()

    async def next_frame(self):
        if self.task and self.task.done():
            self.task.result()
            raise RuntimeError("Video track ended")
        try:
            stamp, event, received = await asyncio.wait_for(self.latest.get(), 0.4)
        except TimeoutError:
            if time.monotonic() - self.started > 8:
                raise RuntimeError("No camera frames") from None
            return None
        self.started = received
        return stamp, upright(event), received

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.room.disconnect()
