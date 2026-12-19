"""When a run counts as finished, and that each finding is written once."""

import json
from collections.abc import Sequence

from beacon.application.ports import LogStoreError
from beacon.application.watch_runs import FINDINGS_SERVICE, WatchRuns
from beacon.domain.content_log import LogLine
from beacon.domain.findings import FindingSettings
from beacon.domain.spans import Span
from tests.factories import agent, chat, tool


class Store:
    def __init__(self) -> None:
        self.lines: list[LogLine] = []
        self.down = False

    def write(self, service_name: str, lines: Sequence[LogLine]) -> None:
        assert service_name == FINDINGS_SERVICE
        if self.down:
            raise LogStoreError("down", retry=True)
        self.lines += lines

    @property
    def rules(self) -> list[str]:
        return [line.fields["rule"] for line in self.lines]


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _watch(store: Store, clock: Clock, max_spans: int = 1000) -> WatchRuns:
    return WatchRuns(store, FindingSettings(), clock, max_spans=max_spans)


def _loop(times: int = 3) -> list[Span]:
    call = tool(extra={"beacon.tool.arguments_hash": "ab", "gen_ai.tool.call.arguments": "secret text"})
    return [call.with_changes(span_id=f"{n:016x}", start_ns=n, end_ns=n + 1) for n in range(1, times + 1)]


def _end(reason: str) -> list[Span]:
    return [agent(), chat(extra={"gen_ai.response.finish_reasons": [reason]}).with_changes(start_ns=100)]


def test_a_finished_run_is_checked_once_it_is_quiet() -> None:
    store, clock = Store(), Clock()
    runs = _watch(store, clock)
    runs.add([*_loop(), *_end("stop")])
    clock.now = 5
    assert runs.check() == 0, "more of it may still arrive"
    clock.now = 10
    assert runs.check() == 1
    assert store.rules == ["repeated_tool_call"]
    body = json.loads(store.lines[0].body)
    assert body["severity"] == "warn"
    assert "secret text" not in store.lines[0].body
    clock.now = 1000
    assert runs.check() == 0


def test_an_unfinished_run_is_not_said_to_lack_an_answer_until_it_is_given_up() -> None:
    store, clock = Store(), Clock()
    runs = _watch(store, clock)
    missing_parent = agent().with_changes(parent_span_id="f" * 16)
    runs.add([missing_parent, *_end("length")[1:], *_loop()])
    clock.now = 10
    runs.check()
    assert store.rules == ["repeated_tool_call"]
    clock.now = 300
    runs.check()
    assert sorted(store.rules) == ["no_answer", "repeated_tool_call"]


def test_a_store_outage_loses_nothing() -> None:
    store, clock = Store(), Clock()
    runs = _watch(store, clock)
    runs.add([*_loop(), *_end("stop")])
    store.down, clock.now = True, 10
    assert runs.check() == 0
    store.down = False
    assert runs.check() == 1


def test_open_runs_are_checked_on_shutdown_and_memory_is_bounded() -> None:
    store, clock = Store(), Clock()
    runs = _watch(store, clock, max_spans=6)
    old = [s.with_changes(trace_id="2" * 32) for s in (*_loop(), *_end("stop"))]
    runs.add(old)
    runs.add([*_loop(), *_end("stop")])
    runs.check(closing=True)
    assert [line.fields["trace_id"] for line in store.lines] == ["1" * 32]
