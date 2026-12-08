"""Share one running computation between callers that ask for the same thing.

The feed and a job's page can ask for the same verdict at the same moment;
without this, both would pay for an LLM call. The second caller waits for the
first one's call instead.

Per process: fine for one user on one API instance (local, or Cloud Run with
one instance). Several instances would each make their own call.
"""

import asyncio
from collections.abc import Awaitable, Callable, Hashable


class InFlight[K: Hashable, V]:
    def __init__(self) -> None:
        self._running: dict[K, asyncio.Task[V]] = {}
        self._waiters: dict[K, int] = {}

    def __len__(self) -> int:
        return len(self._running)

    async def run(self, key: K, start: Callable[[], Awaitable[V]]) -> tuple[V, bool]:
        """The result for `key`, and whether this caller joined a call already
        running (True) or started it (False). Errors reach every caller.

        A caller that goes away (cancelled) doesn't stop the work for the
        others; when the last one goes, the work is cancelled: nobody would
        see the result.
        """
        task = self._running.get(key)
        joined = task is not None
        if task is None:
            task = asyncio.ensure_future(start())
            self._running[key] = task
            self._waiters[key] = 0
            task.add_done_callback(lambda done: self._forget(key, done))
        self._waiters[key] += 1
        try:
            # shield: cancelling this caller must not cancel the shared task
            return await asyncio.shield(task), joined
        except asyncio.CancelledError:
            if not task.done() and self._waiters.get(key) == 1:
                task.cancel()
            raise
        finally:
            if self._running.get(key) is task:
                self._waiters[key] -= 1

    def _forget(self, key: K, task: asyncio.Task[V]) -> None:
        if self._running.get(key) is task:
            del self._running[key]
            del self._waiters[key]
