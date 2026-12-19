"""Takes uploaded generations in: each is checked on its own, and one that came before is not sent again."""

import threading
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass
from hashlib import sha256

from beacon.application.ports import TelemetrySink
from beacon.domain.spans import Span

#: shortcut: remembered in memory, so a repeat after a restart or beyond this many is sent again. Its
#: trace and messages are still kept once, because the ids are the same; only its metrics count twice.
REMEMBERED = 100_000


@dataclass(frozen=True, slots=True)
class Upload:
    """One model call. Its span has no trace id when the app does no tracing.

    `parents` are the generations it follows.
    """

    id: str
    parents: tuple[str, ...]
    span: Span


@dataclass(frozen=True, slots=True)
class Rejected:
    id: str
    error: str


@dataclass(frozen=True, slots=True)
class Result:
    generation_id: str
    accepted: bool
    error: str = ""


class AcceptGenerations:
    def __init__(self, sink: TelemetrySink) -> None:
        self._sink = sink
        self._traces: OrderedDict[str, str] = OrderedDict()  # generation id -> trace id
        self._lock = threading.Lock()

    def accept(self, uploads: Sequence[Upload | Rejected]) -> list[Result]:
        """Raises what the sink raises, and then remembers nothing: the SDK sends the batch again."""
        new: dict[str, str] = {}
        spans: list[Span] = []
        # One batch at a time, so that a retry racing its first attempt cannot slip through.
        with self._lock:
            for upload in uploads:
                if isinstance(upload, Rejected) or upload.id in self._traces or upload.id in new:
                    continue
                new[upload.id] = upload.span.trace_id or self._trace_of(upload, new)
                spans.append(upload.span.with_changes(trace_id=new[upload.id]))
            self._sink.send_traces(spans)
            self._traces |= new
            while len(self._traces) > REMEMBERED:
                self._traces.popitem(last=False)
        return [
            Result(u.id, accepted=False, error=u.error)
            if isinstance(u, Rejected)
            else Result(u.id, accepted=True)
            for u in uploads
        ]

    def _trace_of(self, upload: Upload, new: dict[str, str]) -> str:
        """The trace of the generation it follows, so that one turn's calls are read as one run."""
        first = upload.parents[0] if upload.parents else upload.id
        return new.get(first) or self._traces.get(first) or sha256(f"trace {first}".encode()).hexdigest()[:32]
