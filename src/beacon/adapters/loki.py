"""Writes log lines to Grafana Loki through its push API."""

from collections.abc import Iterator, Sequence

import httpx

from beacon.application.ports import LogStoreError
from beacon.domain.content import LogLine

#: Loki's default rate limit allows bursts of several MB; stay well under it per request.
_MAX_REQUEST_CHARS = 1_000_000


def _requests(lines: Sequence[LogLine]) -> Iterator[list[LogLine]]:
    batch: list[LogLine] = []
    size = 0
    for line in lines:
        if batch and size + len(line.body) > _MAX_REQUEST_CHARS:
            yield batch
            batch, size = [], 0
        batch.append(line)
        size += len(line.body)
    if batch:
        yield batch


class LokiLogStore:
    def __init__(
        self,
        base_url: str,
        *,
        tenant: str = "",
        auth: tuple[str, str] | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        headers = {"X-Scope-OrgID": tenant} if tenant else {}
        self._base = base_url.rstrip("/")
        self._client = client or httpx.Client(timeout=10, headers=headers, auth=auth)

    def ready(self) -> bool:
        try:
            return self._client.get(f"{self._base}/ready").is_success
        except httpx.TransportError:
            return False

    def write(self, service_name: str, lines: Sequence[LogLine]) -> None:
        for batch in _requests(sorted(lines, key=lambda line: line.time_ns)):
            values = [[str(line.time_ns), line.body, line.fields] for line in batch]
            body = {"streams": [{"stream": {"service_name": service_name}, "values": values}]}
            try:
                response = self._client.post(f"{self._base}/loki/api/v1/push", json=body)
            except httpx.TransportError as err:
                raise LogStoreError(f"Loki is unreachable: {type(err).__name__}", retry=True) from err
            if response.is_success:
                continue
            retry = response.is_server_error or response.status_code == 429
            # Loki's reason names the limit that was hit; it does not repeat the line's text.
            raise LogStoreError(f"Loki answered {response.status_code}: {response.text[:300]}", retry=retry)
