"""Reading messages off spans: the shapes the recorded fixtures do not hold."""

import json

from beacon.domain.content_log import MAX_CONTENT_BYTES, content_lines, split_content
from beacon.domain.messages import messages_of
from beacon.domain.spans import AttributeValue, Span
from tests.factories import agent, chat, tool


def _chat(messages: object, output: object = None) -> Span:
    extra: dict[str, AttributeValue] = {"gen_ai.output.messages": json.dumps(output)} if output else {}
    body = messages if isinstance(messages, str) else json.dumps(messages)
    return chat(extra={"gen_ai.input.messages": body, **extra})


def _user(text: str) -> dict[str, object]:
    return {"role": "user", "parts": [{"type": "text", "content": text}]}


def test_history_repeated_by_the_next_call_keeps_its_ids() -> None:
    reply = {"role": "assistant", "parts": [{"type": "text", "content": "Hello"}]}
    first = messages_of(_chat([_user("Hi")], [reply]), "c")
    second = messages_of(_chat([_user("Hi"), reply, _user("Hi")]), "c")
    assert [m.id for m in second][:2] == [m.id for m in first]
    assert second[2].id not in {m.id for m in first}, "the user saying the same again is a new message"
    assert messages_of(_chat([_user("Hi")]), "other")[0].id != first[0].id


def test_plain_text_and_broken_json_are_kept_as_text() -> None:
    assert messages_of(_chat("not json {"))[0].content == "not json {"
    assert messages_of(_chat('"quoted"'))[0].content == "quoted"


def test_images_are_named_but_not_kept() -> None:
    part = {"type": "blob", "mime_type": "image/png", "content": "aGk="}
    (message,) = messages_of(_chat([{"role": "user", "parts": [part]}]))
    assert message.content == ""
    assert message.omitted == "image/png content is not kept"


def test_chat_completions_tool_calls_are_read() -> None:
    call = {"id": "c1", "type": "function", "function": {"name": "find", "arguments": '{"q": 1}'}}
    history = [
        {"role": "assistant", "content": None, "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "content": "42"},
    ]
    asked, answered = messages_of(_chat(history))
    assert (asked.kind, asked.tool, asked.call_id, asked.content) == ("tool_call", "find", "c1", '{"q":1}')
    assert (answered.kind, answered.call_id, answered.content) == ("tool_result", "c1", "42")


def test_agento11y_arguments_are_decoded_and_kept_when_they_cannot_be() -> None:
    def arguments(encoded: str) -> str:
        part = {"type": "tool_call", "id": "1", "name": "read", "agento11y.arguments_b64": encoded}
        return messages_of(_chat([{"role": "assistant", "parts": [part]}]), "c")[0].content

    assert arguments("eyJwYXRoIjogImEudHh0In0=") == '{"path":"a.txt"}'
    assert arguments("not base64!") == "not base64!"


def test_two_identical_tool_calls_stay_two() -> None:
    ran = tool(extra={"gen_ai.tool.call.arguments": '{"q":1}', "gen_ai.tool.call.result": "same"})
    spans = [ran.with_changes(span_id=n * 16) for n in "ab"]
    lines = list(content_lines([agent(), *spans]))
    assert len({line.key for line in lines}) == len(lines) == 4


def test_a_tool_span_without_a_call_id_takes_the_one_the_model_asked_with() -> None:
    part = {"type": "tool_call", "id": "c9", "name": "get_weather", "arguments": {"city": "Lisbon"}}
    asked = _chat([_user("Hi")], [{"role": "assistant", "parts": [part]}])
    ran = tool("get_weather", {"gen_ai.tool.call.arguments": '{"city": "Lisbon"}'})
    bodies = [json.loads(line.body) for line in content_lines([asked, ran])]
    assert {b["call_id"] for b in bodies if b["kind"] == "tool_call"} == {"c9"}


def test_long_content_is_split_under_the_limit_and_joins_back() -> None:
    text = ('"\\\n\x01é🌤' * 40_000) + "end"
    parts = split_content(text)
    assert "".join(parts) == text
    assert all(len(json.dumps(p, ensure_ascii=False).encode()) <= MAX_CONTENT_BYTES for p in parts)
    span_lines = list(content_lines([_chat([_user(text)])]))
    assert [line.fields["part"] for line in span_lines] == [str(i) for i in range(len(parts))]
    assert all(len(line.body.encode()) < 256 * 1024 for line in span_lines)


def test_half_an_emoji_is_replaced() -> None:
    """Loki refuses it, and the collector would send the whole batch again and again."""
    text = '[{"role":"user","parts":[{"type":"text","content":"cut \\ud83d"}]}]'
    (message,) = messages_of(chat(extra={"gen_ai.input.messages": text}))
    assert message.content == "cut ?"
