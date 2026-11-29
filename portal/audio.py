"""Audio bridge to the Digirig's USB sound card using ALSA arecord/aplay.

Raw 16-bit little-endian mono PCM at RATE Hz is exchanged with the browser.
"""
import asyncio

RATE = 16000
CHUNK = RATE // 25 * 2  # 40 ms of S16 mono


def _alsa_args(device):
    return ["-D", device, "-q", "-t", "raw", "-f", "S16_LE", "-c", "1", "-r", str(RATE)]


class RxAudio:
    """One arecord process fanned out to every connected listener."""

    def __init__(self, device):
        self.device = device
        self.listeners = set()
        self._task = None

    def add(self, q):
        self.listeners.add(q)
        if not self._task or self._task.done():
            self._task = asyncio.create_task(self._run())

    def remove(self, q):
        self.listeners.discard(q)

    async def _run(self):
        while self.listeners:
            proc = await asyncio.create_subprocess_exec(
                "arecord", *_alsa_args(self.device),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
            try:
                while self.listeners:
                    data = await proc.stdout.readexactly(CHUNK)
                    for q in list(self.listeners):
                        if q.qsize() < 10:  # drop for slow clients instead of lagging
                            q.put_nowait(data)
            except asyncio.IncompleteReadError:
                await asyncio.sleep(1)  # device busy/unplugged; retry
            finally:
                if proc.returncode is None:
                    proc.kill()
                    await proc.wait()


class TxAudio:
    """aplay process fed from the browser mic while transmitting."""

    def __init__(self, device):
        self.device = device
        self.proc = None

    async def start(self):
        if self.proc and self.proc.returncode is None:
            return
        self.proc = await asyncio.create_subprocess_exec(
            "aplay", *_alsa_args(self.device),
            stdin=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)

    async def write(self, data):
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.stdin.write(data)
                await self.proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                pass

    async def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(), 2)
            except asyncio.TimeoutError:
                self.proc.kill()
        self.proc = None
