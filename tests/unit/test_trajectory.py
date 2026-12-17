from beacon.domain.spans import StatusCode
from beacon.domain.trajectory import trajectory_from_spans
from tests.factories import agent, chat, span, tool


def test_trajectory_is_built_from_normalised_spans() -> None:
    failed = tool("lookup", extra={"error.type": "Timeout"}).with_changes(
        status=StatusCode.ERROR, span_id="e" * 16
    )
    t = trajectory_from_spans([agent(extra={"beacon.source": "pydantic-ai"}), chat(), tool(), failed])
    assert t is not None
    assert (t.task_id, t.harness, t.model, t.stop_reason) == (
        "helper",
        "pydantic-ai",
        "gpt-4o-mini",
        "completed",
    )
    assert [(s.name, s.error) for s in t.steps] == [("search", None), ("lookup", "Timeout")]
    assert (t.input_tokens, t.output_tokens, t.duration_ms) == (10, 5, 1000)
    c1 = t.to_c1()
    assert c1["schema_version"] == "1"
    assert c1["steps"][1]["error"] == "Timeout"


def test_traces_without_an_agent_run_have_no_trajectory() -> None:
    assert trajectory_from_spans([chat(), span("other")]) is None


def test_generate_content_spans_are_model_calls_too() -> None:
    """Google ADK names its inference spans generate_content, not chat."""
    call = chat("gemini-2.5-flash", extra={"gen_ai.operation.name": "generate_content"}).with_changes(
        name="generate_content gemini-2.5-flash"
    )
    t = trajectory_from_spans([agent(), call])
    assert t is not None
    assert (t.model, t.input_tokens, t.output_tokens) == ("gemini-2.5-flash", 10, 5)


def test_cost_and_task_id_are_filled_for_c1() -> None:
    """C1 needs a non-empty task id; cost is the sum of the priced inference spans."""
    root = agent().with_changes(attributes={"gen_ai.operation.name": "invoke_agent"})
    priced = chat(extra={"beacon.cost.usd": 0.0015})
    t = trajectory_from_spans([root, priced, priced.with_changes(span_id="f" * 16)])
    assert t is not None
    assert (t.task_id, t.to_c1()["usage"]["cost_usd"]) == ("invoke_agent helper", 0.003)
