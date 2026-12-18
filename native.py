"""Shairport PCM -> live MP3 radio stream restricted to the Sonos player."""
import asyncio
import audioop
import os
import secrets
import signal
import socket
from pathlib import Path
from xml.etree import ElementTree as ET

import aiohttp
from aiohttp import web

ROOT = Path(__file__).resolve().parent
AMP = os.getenv("AMP_IP", "192.0.2.1")
PORT = 8765
SERVICE = "urn:schemas-upnp-org:service:AVTransport:1"


async def control(client, action, args=""):
    body = (f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/">'
            f'<s:Body><u:{action} xmlns:u="{SERVICE}"><InstanceID>0</InstanceID>'
            f'{args}</u:{action}></s:Body></s:Envelope>')
    async with client.post(f"http://{AMP}:1400/MediaRenderer/AVTransport/Control",
                           data=body.encode(), allow_redirects=False, headers={
                               "Content-Type": 'text/xml; charset="utf-8"',
                               "SOAPACTION": f'"{SERVICE}#{action}"'}) as r:
        xml = ET.fromstring(await r.read())
        if r.status != 200:
            raise RuntimeError(f"{action} returned {r.status}: {xml.findtext('.//{*}errorCode')}")
        return xml


async def forward(reader, first, host, client):
    path = "/" + secrets.token_hex(16) + ".mp3"
    uri = f"x-rincon-mp3radio://{host}:{PORT}{path}"
    started = asyncio.Event()
    done = asyncio.Event()
    encoder = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "s16le",
        "-probesize", "32", "-analyzeduration", "0", "-ar", "44100", "-ac", "2", "-i", "pipe:0", "-codec:a", "libmp3lame",
        "-b:a", "256k", "-write_xing", "0", "-id3v2_version", "0",
        "-flush_packets", "1", "-f", "mp3", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)

    listeners = set()
    history = bytearray()

    async def broadcast():
        while chunk := await encoder.stdout.read(8192):
            history.extend(chunk)
            del history[:-64000]
            for q in list(listeners):
                if q.full():
                    listeners.remove(q)
                else:
                    q.put_nowait(chunk)
        for q in list(listeners):
            if not q.full():
                q.put_nowait(None)
        await asyncio.sleep(0.25)
        done.set()

    async def serve(request):
        if request.remote != AMP:
            raise web.HTTPForbidden()
        if request.method == "HEAD":
            return web.Response(content_type="audio/mpeg")
        if len(listeners) >= 4:
            raise web.HTTPConflict()
        print("Stream request", request.method, request.headers.get("Range", "-"))
        started.set()
        q = asyncio.Queue(maxsize=160)
        listeners.add(q)
        if history:
            q.put_nowait(bytes(history))
        response = web.StreamResponse(headers={"Content-Type": "audio/mpeg",
                                               "icy-name": "Sonos Bridge"})
        response.force_close()
        response._length_check = False  # Continuous radio stream, no HTTP chunks
        total = 0
        try:
            await response.prepare(request)
            while chunk := await asyncio.wait_for(q.get(), 4):
                await asyncio.wait_for(response.write(chunk), 5)
                total += len(chunk)
        except (ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            print("MP3 bytes sent to Sonos:", total)
            listeners.discard(q)
        return response

    async def feed():
        data = first
        count = peak = 0
        try:
            while data:
                peak = max(peak, audioop.max(data[:len(data)//2*2], 2))
                count += len(data)
                if count >= 44100*4*3:
                    print("PCM peak /32768:", peak)
                    count = peak = 0
                encoder.stdin.write(data)
                await encoder.stdin.drain()
                try:
                    data = await asyncio.wait_for(reader.read(16384), 1.6)
                except asyncio.TimeoutError:
                    break
        finally:
            encoder.stdin.close()

    app = web.Application()
    app.router.add_get(path, serve)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=1)
    pump = asyncio.create_task(broadcast())
    feeder = waiter = None
    try:
        await runner.setup()
        await web.TCPSite(runner, host, PORT).start()
        feeder = asyncio.create_task(feed())
        await control(client, "SetAVTransportURI",
                      f"<CurrentURI>{uri}</CurrentURI><CurrentURIMetaData/>")
        await control(client, "Play", "<Speed>1</Speed>")
        await asyncio.wait_for(started.wait(), 8)
        print("Sonos requested native stream")
        waiter = asyncio.create_task(done.wait())
        await asyncio.wait((feeder, waiter), return_when=asyncio.FIRST_COMPLETED)
        if feeder.done():
            await feeder
            await asyncio.wait_for(done.wait(), 6)
    finally:
        tasks = [t for t in (feeder, waiter, pump) if t]
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if encoder.returncode is None:
            encoder.kill()
        await runner.cleanup()
        await encoder.communicate()
        info = await control(client, "GetMediaInfo")
        if info.findtext(".//CurrentURI") == uri:
            await control(client, "Stop")


async def main():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((AMP, 1400))
        host = sock.getsockname()[0]
    task = asyncio.current_task()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, task.cancel)
    runtime = ROOT / "runtime/usr"
    rx = await asyncio.create_subprocess_exec(
        runtime / "bin/shairport-sync", "-c", ROOT / "receiver.conf",
        stdout=asyncio.subprocess.PIPE, limit=44100*4*3,
        env=dict(os.environ, LD_LIBRARY_PATH=str(runtime / "lib/arm-linux-gnueabihf")))
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as client:
            while first := await rx.stdout.read(16384):
                try:
                    await forward(rx.stdout, first, host, client)
                except Exception as exc:
                    print("Relay error:", type(exc).__name__, str(exc) if isinstance(exc, RuntimeError) else "")
                    try:
                        while await asyncio.wait_for(rx.stdout.read(16384), 2):
                            pass
                    except asyncio.TimeoutError:
                        pass
        raise RuntimeError("Receiver exited")
    finally:
        if rx.returncode is None:
            rx.terminate()
        await rx.communicate()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except asyncio.CancelledError:
        pass
