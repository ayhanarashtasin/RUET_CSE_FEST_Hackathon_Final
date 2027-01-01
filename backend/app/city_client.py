"""Byte City /v1 client: our key on every call, at most 8 requests a second per run, bounded waits."""

import asyncio
import random
import time
from collections import defaultdict, deque

import httpx

from .config import settings

RATE = 8  # a second, for each run and for the documents outside a run. The City allows 10
TRIES = 6  # for 429 SLOW_DOWN


class CityError(Exception):
    """An error answer from the City. str() is only its status and code, so it is safe to log and save."""

    def __init__(self, response: httpx.Response):
        try:
            self.body = response.json()  # error, message, and sometimes field, expected or case_id
        except ValueError:
            self.body = {}
        self.status = response.status_code
        self.code = self.body.get("error", "NO_CODE")
        super().__init__(f"{self.status} {self.code}")


class CityClient:
    def __init__(self, transport: httpx.AsyncBaseTransport | None = None):
        self._http = httpx.AsyncClient(
            base_url=f"{settings.city_url}/v1",
            headers={"Authorization": f"Bearer {settings.city_key.get_secret_value()}"},
            timeout=httpx.Timeout(15, connect=5),
            transport=transport,
        )
        # ponytail: counts only this process. Two servers on one run would need a shared counter.
        self._sent: dict[str, deque[float]] = defaultdict(lambda: deque(maxlen=RATE))
        self._turn: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def _wait_for_turn(self, limit: str) -> None:
        async with self._turn[limit]:
            sent = self._sent[limit]
            if len(sent) == RATE:
                await asyncio.sleep(max(0.0, sent[0] + 1 - time.monotonic()))
            sent.append(time.monotonic())

    async def request(
        self, method: str, path: str, *, idempotency_key: str | None = None, **options
    ) -> httpx.Response:
        """`path` starts after /v1. Options are httpx's own: json, content, params.

        For an action send the saved body with `content=`, so that a retry is identical.
        """
        limit = path.split("/")[2] if path.startswith("/runs/") else "documents"
        headers = {"Content-Type": "application/json"} if "content" in options else {}
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        for attempt in range(TRIES):
            if attempt:
                await asyncio.sleep(random.uniform(0.5, 1.0))
            await self._wait_for_turn(limit)
            response = await self._http.request(method, path, headers=headers, **options)
            if response.status_code != 429:
                break
        if not response.is_success:
            raise CityError(response)
        return response

    async def connect_bank(self, run: str, bank: str, token: str) -> None:
        await self.request("POST", f"/runs/{run}/banks/{bank}/connect", json={"token": token})

    async def close(self) -> None:
        await self._http.aclose()


city = CityClient()
