from beacon.domain.conformance import check_span, check_spans
from tests.factories import agent, chat, span, tool


def rules(found: object) -> list[str]:
    return [v.rule for v in found]  # type: ignore[attr-defined]


def test_conforming_spans_have_no_violations() -> None:
    report = check_spans("x", [chat(), tool(), agent()], ["chat", "execute_tool", "invoke_agent"])
    assert report.passed
    assert report.operations == {"chat", "execute_tool", "invoke_agent"}


def test_span_name_must_follow_operation_and_subject() -> None:
    bad = chat().with_changes(name="ChatOpenAI")
    assert rules(check_span(bad)) == ["span-name"]


def test_required_attributes_are_enforced() -> None:
    bad = span("execute_tool", {"gen_ai.operation.name": "execute_tool"})
    assert "required-attribute" in rules(check_span(bad))


def test_token_usage_on_agent_spans_is_double_counting() -> None:
    assert rules(check_span(agent(extra={"gen_ai.usage.input_tokens": 10}))) == ["usage-placement"]


def test_token_counts_must_be_non_negative_integers() -> None:
    assert rules(check_span(chat(extra={"gen_ai.usage.input_tokens": "10"}))) == ["token-type"]
    assert rules(check_span(chat(extra={"gen_ai.usage.output_tokens": -1}))) == ["token-type"]


def test_foreign_and_deprecated_names_are_violations() -> None:
    for key in ("gen_ai.system", "llm.model_name", "ai.model.id", "gen_ai.aggregated_usage.input_tokens"):
        assert rules(check_span(chat(extra={key: "x"}))) == ["foreign-attribute"], key


def test_content_is_a_violation_unless_capture_is_on() -> None:
    with_content = chat(extra={"gen_ai.input.messages": "[]"})
    assert rules(check_span(with_content)) == ["content-recorded"]
    assert check_span(with_content, capture_content=True) == []


def test_unknown_operations_are_reported() -> None:
    assert rules(check_span(span("step 1", {"gen_ai.operation.name": "agent_step"}))) == ["unknown-operation"]


def test_spans_without_an_operation_are_only_checked_for_foreign_names() -> None:
    assert check_span(span("turn", {"openinference.span.kind": "CHAIN"})) == []


def test_missing_operations_fail_the_report() -> None:
    report = check_spans("x", [chat()], ["chat", "execute_tool"])
    assert not report.passed
    assert report.missing_operations == {"execute_tool"}
