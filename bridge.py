"""Relay Shairport Sync's raw CD audio to a single Sonos Amp."""
import asyncio
import os
from pathlib import Path
import signal
from unittest.mock import patch

import pyatv
from pyatv.const import Protocol
from pyatv.protocols import raop
from pyatv.protocols.raop.audio_source import AudioSource, _to_audio_samples

ROOT = Path(__file__).resolve().parent
TARGET = os.environ.get("AMP_IP", "192.0.2.1")
ROOM = os.environ.get("AMP_ROOM", "Sonos")
RATE = 44100
FRAME = 4


class LivePCM(AudioSource):
    sample_rate = RATE
    channels = 2
    sample_size = 2
    duration = 0

    def __init__(self, reader, first):
        self.reader = reader
        self.first = first
        self.done = False
        self.frames = 0

    async def get_metadata(self):
        return raop.MediaMetadata(title="Sonos Bridge")

    async def readframes(self, nframes):
        if self.done:
            return b""
        data, self.first = self.first, b""
        size = nframes * FRAME
        # Consume short reads immediately. A cancelled readexactly would
        # leave the final partial packet queued and restart the Amp.
        while len(data) < size:
            try:
                chunk = await asyncio.wait_for(self.reader.read(size - len(data)), 1.5)
            except asyncio.TimeoutError:
                chunk = b""
            if not chunk:
                self.done = True
                break
            data += chunk
        data = data[:len(data) // FRAME * FRAME]
        self.frames += len(data) // FRAME
        return _to_audio_samples(data)


async def open_pcm(source, rate, channels, width):
    if (rate, channels, width) != (RATE, 2, 2):
        raise ValueError("Expected 44.1 kHz stereo 16-bit audio")
    return source


async def preserve_volume(*args, **kwargs):
    # Sender volume is already reflected in Shairport's PCM.
    return None


async def discover():
    devices = await pyatv.scan(asyncio.get_running_loop(), hosts=[TARGET], timeout=3)
    return next((d for d in devices if d.name == ROOM and str(d.address) == TARGET
                 and d.get_service(Protocol.RAOP)), None)


async def relay(reader, device):
    while True:
        first = await reader.readexactly(FRAME)
        source = LivePCM(reader, first)
        player = None
        try:
            if device is None:
                device = await discover()
            if device is None:
                raise RuntimeError("Amp unavailable")
            player = await asyncio.wait_for(pyatv.connect(
                device, asyncio.get_running_loop(), protocol=Protocol.RAOP), 8)
            print("Forwarding to", ROOM)
            # pyatv 0.18 has no public raw PCM input. Scope both adapters
            # to this one sender in this dedicated process.
            with patch.object(raop, "open_source", open_pcm), patch.object(
                    raop.RaopAudio, "set_volume", preserve_volume):
                await player.stream.stream_file(source)
            print("Stream ended, frames:", source.frames)
        except Exception as exc:
            print("Relay failed:", type(exc).__name__)
            device = None
            # Drop stale samples after loss of the destination.
            try:
                while await asyncio.wait_for(reader.read(32768), 1):
                    pass
            except asyncio.TimeoutError:
                pass
        finally:
            if player:
                player.close()


async def main():
    loop = asyncio.get_running_loop()
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, task.cancel)
    device = await discover()
    runtime = ROOT / "runtime/usr"
    env = dict(os.environ, LD_LIBRARY_PATH=str(runtime / "lib/arm-linux-gnueabihf"))
    rx = await asyncio.create_subprocess_exec(
        runtime / "bin/shairport-sync", "-c", ROOT / "receiver.conf",
        stdout=asyncio.subprocess.PIPE, limit=RATE * FRAME * 3, env=env)
    try:
        await relay(rx.stdout, device)
    finally:
        if rx.returncode is None:
            rx.terminate()
        try:
            await asyncio.wait_for(rx.communicate(), 3)
        except asyncio.TimeoutError:
            rx.kill()
            await rx.wait()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        pass
