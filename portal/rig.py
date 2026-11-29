"""Async client for Hamlib's rigctld (TCP, extended response protocol)."""
import asyncio


class RigError(Exception):
    pass


class Rig:
    def __init__(self, host="127.0.0.1", port=4532):
        self.host, self.port = host, port
        self._r = self._w = None
        self._lock = asyncio.Lock()

    async def _connect(self):
        self._r, self._w = await asyncio.wait_for(
            asyncio.open_connection(self.host, self.port), 3)

    async def _close(self):
        if self._w:
            self._w.close()
        self._r = self._w = None

    async def cmd(self, line):
        """Send one command using '+' extended protocol; return {key: value}."""
        async with self._lock:
            for attempt in (1, 2):
                try:
                    if not self._w:
                        await self._connect()
                    self._w.write(("+" + line + "\n").encode())
                    await self._w.drain()
                    out = {}
                    while True:
                        raw = await asyncio.wait_for(self._r.readline(), 3)
                        if not raw:
                            raise ConnectionError("rigctld closed connection")
                        s = raw.decode(errors="replace").strip()
                        if s.startswith("RPRT"):
                            code = int(s.split()[1])
                            if code != 0:
                                raise RigError(f"{line!r} -> RPRT {code}")
                            return out
                        if ":" in s:
                            k, v = s.split(":", 1)
                            out[k.strip()] = v.strip()
                except (OSError, ConnectionError, asyncio.TimeoutError):
                    await self._close()
                    if attempt == 2:
                        raise RigError("rigctld not reachable")

    async def status(self):
        st = {}
        f = await self.cmd("f")
        st["freq"] = int(float(f.get("Frequency", 0)))
        m = await self.cmd("m")
        st["mode"], st["passband"] = m.get("Mode"), int(m.get("Passband", 0) or 0)
        try:
            st["ptt"] = (await self.cmd("t")).get("PTT") == "1"
        except RigError:
            st["ptt"] = None
        try:
            st["smeter"] = int(float((await self.cmd("l STRENGTH")).get("STRENGTH", 0)))
        except RigError:
            st["smeter"] = None  # G90 may not report it on all firmware
        return st

    async def set_freq(self, hz):
        await self.cmd(f"F {int(hz)}")

    async def set_mode(self, mode, passband=0):
        await self.cmd(f"M {mode} {int(passband)}")

    async def set_ptt(self, on):
        await self.cmd(f"T {1 if on else 0}")
