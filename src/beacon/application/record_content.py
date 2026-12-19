"""Use case: keep the messages of incoming spans in the log store, each one once."""

import threading
from collections import OrderedDict
from collections.abc import Sequence

from beacon.application.ports import LogStore
from beacon.domain.content_log import LogLine, content_lines
from beacon.domain.spans import Span

CONTENT_SERVICE = "beacon-content"


class RecordContent:
    """Every model call repeats the conversation so far; only what is new gets written.

    What was written is remembered in memory for the last `remember` conversations. After a restart a
    message can be written a second time under the same id, and readers drop the copy.
    """

    def __init__(self, store: LogStore, remember: int = 10_000) -> None:
        self._store = store
        self._remember = remember
        self._written: OrderedDict[str, set[str]] = OrderedDict()
        self._lock = threading.Lock()

    def _is_new(self, line: LogLine) -> bool:
        conversation, message = line.key
        with self._lock:
            return message not in self._written.get(conversation, ())

    def _remember_lines(self, lines: Sequence[LogLine]) -> None:
        with self._lock:
            for line in lines:
                conversation, message = line.key
                self._written.setdefault(conversation, set()).add(message)
                self._written.move_to_end(conversation)
            while len(self._written) > self._remember:
                self._written.popitem(last=False)

    def record(self, spans: Sequence[Span]) -> int:
        """Write the new messages and return how many lines that took. Raises LogStoreError."""
        new: list[LogLine] = []
        in_batch: set[tuple[str, str, str]] = set()
        for line in content_lines(spans):
            part = (*line.key, line.fields["part"])
            if part not in in_batch and self._is_new(line):
                in_batch.add(part)
                new.append(line)
        if new:
            self._store.write(CONTENT_SERVICE, new)
            self._remember_lines(new)
        return len(new)
