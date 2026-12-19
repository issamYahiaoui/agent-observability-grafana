"""Writes log lines to Grafana Loki through its push API."""

from collections.abc import Iterator, Sequence

import httpx
from pydantic import BaseModel, ValidationError

from beacon.application.ports import LogStoreError
from beacon.application.record_content import CONTENT_SERVICE
from beacon.config import LokiSettings
from beacon.domain.content import ContentLine
from beacon.domain.content_log import LogLine

#: Loki's default rate limit allows bursts of several MB; stay well under it per request.
_MAX_REQUEST_CHARS = 1_000_000
#: The most lines Loki returns for one query by default.
_PAGE = 5000


class _Body(BaseModel):
    """A content line's body, as `content_lines` writes it."""

    id: str
    kind: str
    role: str
    direction: str
    seq: int
    content: str
    tool: str = ""
    call_id: str = ""
    omitted: str = ""


class _Fields(BaseModel):
    span_id: str
    part: int = 0
    parts: int = 1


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
            response = self._client.get(f"{self._base}/ready")
            if response.status_code == 404:
                # the gateway of Loki's Helm chart passes on only the API
                response = self._client.get(f"{self._base}/loki/api/v1/labels")
            return response.is_success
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

    def tokens_since(self, service_name: str, start_ns: int, now_ns: int) -> int:
        """The sum of the `tokens` field of every line written since then."""
        seconds = max(1, (now_ns - start_ns) // 10**9 + 1)
        query = f'sum(sum_over_time({{service_name="{service_name}"}} | unwrap tokens [{seconds}s]))'
        try:
            response = self._client.get(
                f"{self._base}/loki/api/v1/query", params={"query": query, "time": str(now_ns + 2)}
            )
        except httpx.TransportError as err:
            raise LogStoreError(f"Loki is unreachable: {type(err).__name__}", retry=True) from err
        if not response.is_success:
            raise LogStoreError(f"Loki answered {response.status_code}", retry=response.is_server_error)
        result = response.json()["data"]["result"]
        return round(float(result[0]["value"][1])) if result else 0

    def messages(self, trace_id: str, start_ns: int, end_ns: int) -> list[ContentLine]:
        """The captured messages of one trace, oldest first. Lines of another shape are skipped."""
        if not trace_id.isalnum():
            raise ValueError("a trace id has only letters and digits")
        params = {
            "query": f'{{service_name="{CONTENT_SERVICE}"}} | trace_id="{trace_id}"',
            "start": str(start_ns),
            "end": str(end_ns + 1),
            "limit": str(_PAGE),
            "direction": "forward",
        }
        try:
            response = self._client.get(f"{self._base}/loki/api/v1/query_range", params=params)
        except httpx.TransportError as err:
            raise LogStoreError(f"Loki is unreachable: {type(err).__name__}", retry=True) from err
        if not response.is_success:
            raise LogStoreError(f"Loki answered {response.status_code}", retry=response.is_server_error)
        lines: list[ContentLine] = []
        for stream in response.json()["data"]["result"]:
            for _, body in stream["values"]:
                try:
                    fields = _Fields.model_validate(stream["stream"])
                    line = _Body.model_validate_json(body)
                except ValidationError:
                    continue
                lines.append(ContentLine(**line.model_dump(), **fields.model_dump()))
        return lines


def loki_store(settings: LokiSettings) -> LokiLogStore:
    auth = (settings.loki_username, settings.loki_password.get_secret_value())
    return LokiLogStore(
        str(settings.loki_url), tenant=settings.loki_tenant, auth=auth if settings.loki_username else None
    )
