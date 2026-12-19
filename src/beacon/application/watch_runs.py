"""Use case: wait until a run has ended, then say what went wrong in it."""

import logging
import threading
from collections import OrderedDict
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from beacon.application.ports import LogStore, LogStoreError
from beacon.domain.conventions import CONTENT_KEYS
from beacon.domain.finding_log import finding_lines
from beacon.domain.findings import FindingSettings, find_problems
from beacon.domain.spans import Span

log = logging.getLogger("beacon.serve")
FINDINGS_SERVICE = "beacon-findings"
_KEPT = ("gen_ai.", "beacon.", "error.")


@dataclass
class _Trace:
    last_seen: float
    spans: dict[str, Span] = field(default_factory=dict[str, Span])
    written: set[tuple[str, str]] = field(default_factory=set[tuple[str, str]])
    changed: bool = True

    @property
    def whole(self) -> bool:
        """Every parent has arrived. A span is sent when it ends, so the outermost one comes last."""
        return all(not s.parent_span_id or s.parent_span_id in self.spans for s in self.spans.values())


def _without_text(span: Span) -> Span:
    """The rules read names and numbers only; message text must not pile up in memory."""
    kept = {k: v for k, v in span.attributes.items() if k.startswith(_KEPT) and k not in CONTENT_KEYS}
    return span.with_changes(attributes=kept)


class WatchRuns:
    """Holds the spans of recent traces and checks each trace once no more of it arrives.

    A trace is checked after `quiet_s` without new spans. While a parent is still missing, the run may
    be going on, so "no answer" is not reported until `give_up_s` has passed; the other rules can only
    be confirmed by what comes later. Everything is in memory: traces open at a crash are not checked.
    """

    def __init__(
        self,
        store: LogStore,
        settings: FindingSettings,
        clock: Callable[[], float],
        *,
        on_finished: Callable[[Sequence[Span]], None] | None = None,
        quiet_s: float = 10,
        give_up_s: float = 300,
        max_spans: int = 200_000,
    ) -> None:
        self._store = store
        self._settings = settings
        self._clock = clock
        self._on_finished = on_finished
        self._quiet_s = quiet_s
        self._give_up_s = give_up_s
        self._max_spans = max_spans
        self._traces: OrderedDict[str, _Trace] = OrderedDict()
        self._held = 0
        self._lock = threading.Lock()

    def add(self, spans: Sequence[Span]) -> None:
        now = self._clock()
        with self._lock:
            for span in spans:
                trace = self._traces.setdefault(span.trace_id, _Trace(now))
                self._held += span.span_id not in trace.spans
                trace.spans[span.span_id] = _without_text(span)
                trace.last_seen, trace.changed = now, True
                self._traces.move_to_end(span.trace_id)
            while self._held > self._max_spans and len(self._traces) > 1:
                _, dropped = self._traces.popitem(last=False)
                self._held -= len(dropped.spans)
                log.warning("too many open runs: one was dropped without being checked")

    def check(self, *, closing: bool = False) -> int:
        """Check every trace that has gone quiet; returns how many findings were written."""
        now = self._clock()
        with self._lock:
            waiting = list(self._traces.items())
        written = 0
        for trace_id, trace in waiting:
            idle = now - trace.last_seen
            done = trace.whole or closing or idle >= self._give_up_s
            if idle < self._quiet_s and not closing:
                continue
            if trace.changed or done:
                try:
                    written += self._report(trace, done)
                except LogStoreError as err:
                    if err.retry and not closing:
                        return written  # the store is down: keep everything for the next check
                    log.error("findings of a run were lost: %s", err)
            if done:
                self._finish(trace_id, trace)
        return written

    def _report(self, trace: _Trace, done: bool) -> int:
        trace.changed = False
        spans = list(trace.spans.values())
        findings = [f for f in find_problems(spans, self._settings) if done or f.rule != "no_answer"]
        lines = [x for x in finding_lines(spans, findings) if x.key not in trace.written]
        if lines:
            try:
                self._store.write(FINDINGS_SERVICE, lines)
            except LogStoreError:
                trace.changed = True
                raise
            trace.written.update(x.key for x in lines)
        return len(lines)

    def _finish(self, trace_id: str, trace: _Trace) -> None:
        with self._lock:
            if trace.changed or self._traces.pop(trace_id, None) is None:
                return  # more of it arrived while it was being checked
            self._held -= len(trace.spans)
        if self._on_finished:
            self._on_finished(list(trace.spans.values()))
