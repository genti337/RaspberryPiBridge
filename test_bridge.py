import asyncio
import unittest
from bridge import LivePCM, open_pcm


class AudioTests(unittest.IsolatedAsyncioTestCase):
    async def test_partial_tail(self):
        reader = asyncio.StreamReader()
        reader.feed_data(b"\x01\x00" * 4)
        source = LivePCM(reader, bytes(4))
        self.assertEqual(await source.readframes(2), bytes(4) + b"\x00\x01" * 2)
        self.assertEqual(await source.readframes(2), b"\x00\x01" * 2)
        self.assertFalse(await source.readframes(2))
        reader.feed_eof()
        self.assertEqual(await reader.read(), b"")
        self.assertEqual(source.frames, 3)

    async def test_wrong_format(self):
        with self.assertRaises(ValueError):
            await open_pcm(None, 48000, 2, 2)
