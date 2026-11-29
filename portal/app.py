"""Web portal for a Xiegu G90 via Digirig on a Raspberry Pi.

Control goes through Hamlib rigctld; audio goes through the Digirig's USB codec.
"""
import asyncio
import base64
import hmac
import json
import logging
import os
import time
from pathlib import Path

from aiohttp import WSMsgType, web

from audio import RxAudio, TxAudio
from rig import Rig, RigError

log = logging.getLogger("portal")

CFG = {
    "host": os.environ.get("PORTAL_HOST", "0.0.0.0"),
    "port": int(os.environ.get("PORTAL_PORT", "8073")),
    "rigctld_host": os.environ.get("RIGCTLD_HOST", "127.0.0.1"),
    "rigctld_port": int(os.environ.get("RIGCTLD_PORT", "4532")),
    "audio_dev": os.environ.get("AUDIO_DEVICE", "plughw:CARD=Device,DEV=0"),
    "password": os.environ.get("PORTAL_PASSWORD", ""),
    "tx_timeout": float(os.environ.get("TX_TIMEOUT", "180")),
    "allow_tx": os.environ.get("ALLOW_TX", "1") == "1",
}

STATIC = Path(__file__).parent / "static"
MODES = ["USB", "LSB", "CW", "CWR", "AM", "FM", "PKTUSB", "PKTLSB"]


@web.middleware
async def auth(request, handler):
    pw = CFG["password"]
    if not pw:
        return await handler(request)
    hdr = request.headers.get("Authorization", "")
    if hdr.startswith("Basic "):
        try:
            _, given = base64.b64decode(hdr[6:]).decode().split(":", 1)
            if hmac.compare_digest(given, pw):
                return await handler(request)
        except Exception:
            pass
    return web.Response(status=401, headers={"WWW-Authenticate": 'Basic realm="G90"'})


class Station:
    def __init__(self):
        self.rig = Rig(CFG["rigctld_host"], CFG["rigctld_port"])
        self.rx = RxAudio(CFG["audio_dev"])
        self.tx = TxAudio(CFG["audio_dev"])
        self.clients = set()
        self.tx_owner = None
        self.tx_started = 0.0
        self.status = {"connected": False}

    async def poll(self):
        while True:
            try:
                st = await self.rig.status()
                st["connected"] = True
            except RigError as e:
                st = {"connected": False, "error": str(e)}
            if self.tx_owner and time.monotonic() - self.tx_started > CFG["tx_timeout"]:
                log.warning("TX timeout reached, unkeying")
                await self.unkey()
            st["tx_owner_present"] = self.tx_owner is not None
            st["allow_tx"] = CFG["allow_tx"]
            self.status = st
            msg = json.dumps({"type": "status", **st})
            for ws in list(self.clients):
                try:
                    await ws.send_str(msg)
                except Exception:
                    pass
            await asyncio.sleep(0.5)

    async def key(self, ws):
        if not CFG["allow_tx"] or (self.tx_owner and self.tx_owner is not ws):
            return False
        self.tx_owner, self.tx_started = ws, time.monotonic()
        await self.tx.start()
        try:
            await self.rig.set_ptt(True)
        except RigError:
            await self.unkey()
            return False
        return True

    async def unkey(self):
        self.tx_owner = None
        try:
            await self.rig.set_ptt(False)
        except RigError:
            log.error("failed to unkey via CAT!")
        await self.tx.stop()


async def index(request):
    return web.FileResponse(STATIC / "index.html")


async def ws_handler(request):
    st: Station = request.app["station"]
    ws = web.WebSocketResponse(heartbeat=10, max_msg_size=1 << 20)
    await ws.prepare(request)
    st.clients.add(ws)
    q = asyncio.Queue()
    st.rx.add(q)

    async def pump_rx():
        while True:
            await ws.send_bytes(await q.get())

    pump = asyncio.create_task(pump_rx())
    await ws.send_str(json.dumps({"type": "hello", "modes": MODES, "rate": 16000,
                                  "tx_timeout": CFG["tx_timeout"]}))
    try:
        async for msg in ws:
            if msg.type == WSMsgType.BINARY:
                if st.tx_owner is ws:
                    await st.tx.write(msg.data)
            elif msg.type == WSMsgType.TEXT:
                try:
                    m = json.loads(msg.data)
                    t = m.get("type")
                    if t == "freq":
                        await st.rig.set_freq(int(m["hz"]))
                    elif t == "mode" and m.get("mode") in MODES:
                        await st.rig.set_mode(m["mode"], int(m.get("passband", 0)))
                    elif t == "ptt":
                        if m.get("on"):
                            ok = await st.key(ws)
                            await ws.send_str(json.dumps({"type": "ptt", "ok": ok}))
                        elif st.tx_owner is ws:
                            await st.unkey()
                except (RigError, ValueError, KeyError, TypeError) as e:
                    await ws.send_str(json.dumps({"type": "error", "msg": str(e)}))
    finally:
        pump.cancel()
        st.rx.remove(q)
        st.clients.discard(ws)
        if st.tx_owner is ws:  # never leave the rig keyed if the browser drops
            await st.unkey()
    return ws


async def on_startup(app):
    app["station"] = Station()
    app["poller"] = asyncio.create_task(app["station"].poll())


async def on_cleanup(app):
    app["poller"].cancel()
    await app["station"].unkey()


def make_app():
    app = web.Application(middlewares=[auth])
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    app.router.add_static("/static", STATIC)
    app.on_startup.append(on_startup)
    app.on_cleanup.append(on_cleanup)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    ssl_ctx = None
    cert, key = os.environ.get("TLS_CERT"), os.environ.get("TLS_KEY")
    if cert and key:
        import ssl
        ssl_ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        ssl_ctx.load_cert_chain(cert, key)
    web.run_app(make_app(), host=CFG["host"], port=CFG["port"], ssl_context=ssl_ctx)
