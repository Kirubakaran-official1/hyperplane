"""A vendor's sign-in and switch, read beside its socket (2027-01-01: a switched-off vendor's socket closes within seconds; a new token is
picked up without waiting). A task of its own: a slow database never holds up the prices."""
import asyncio

EVERY = 5


class Watch:
    def __init__(self, creds, first):
        self.creds, self.now = creds, first
        self.t = asyncio.create_task(self._run())

    async def _run(self):
        while True:
            await asyncio.sleep(EVERY)
            try:
                self.now = await asyncio.to_thread(self.creds)
            except Exception:                                    # noqa: BLE001 — the database away: as it was
                pass

    def stop(self):
        self.t.cancel()


async def wait(creds, was, secs, stop):
    """waits `secs`, or until the settings are not `was` any more (a new token, switched off or on)"""
    for _ in range(max(1, int(secs / EVERY))):
        await asyncio.sleep(EVERY)
        if stop.is_set():
            return
        try:
            if await asyncio.to_thread(creds) != was:
                return
        except Exception:                                        # noqa: BLE001
            pass
