import asyncio
import math
import shutil
import struct
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import aiohttp
import native


@unittest.skipUnless(shutil.which("ffmpeg"), "Requires FFmpeg")
class RadioTests(unittest.IsolatedAsyncioTestCase):
    async def test_probe_then_play(self):
        pcm = b"".join(struct.pack("<hh", *([int(2000*math.sin(i*0.06))]*2))
                       for i in range(44100))
        reader = asyncio.StreamReader()
        stream = bytearray()
        url = None

        async def control(client, action, args=""):
            nonlocal url
            if action == "SetAVTransportURI":
                url = ET.fromstring("<a>"+args+"</a>").findtext("CurrentURI")
                url = url.replace("x-rincon-mp3radio:", "http:")
            if action == "Play":
                async with client.get(url) as probe:
                    reader.feed_data(pcm)
                    await probe.content.read(128)
                async with client.get(url) as player:
                    reader.feed_data(pcm)
                    reader.feed_eof()
                    stream.extend(await player.read())
            return ET.Element("test")

        with patch.object(native, "AMP", "127.0.0.1"), patch.object(native, "control", control):
            async with aiohttp.ClientSession() as client:
                await asyncio.wait_for(native.forward(reader, pcm, "127.0.0.1", client), 10)
        decode = await asyncio.create_subprocess_exec(
            "ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "s16le", "pipe:1",
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        audio, _ = await decode.communicate(bytes(stream))
        self.assertEqual(decode.returncode, 0)
        self.assertGreater(native.audioop.max(audio, 2), 1000)
