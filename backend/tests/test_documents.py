import pandas as pd
from types import SimpleNamespace

from backend.app import assistant
from backend.app.documents import _find_exact_csv_matches
from backend.app.sessions import AssistantSession


def test_exact_csv_search_returns_matching_rows() -> None:
    dataframe = pd.DataFrame(
        [
            {"city": "New York", "temperature": 18},
            {"city": "Tokyo", "temperature": 24},
        ]
    )

    result = _find_exact_csv_matches(dataframe, 'Find "Tokyo" in the spreadsheet')

    assert result is not None
    assert "found 1 row(s)" in result
    assert "city: Tokyo, temperature: 24" in result


def test_assistant_builds_tools_and_returns_agent_response(monkeypatch) -> None:
    captured = {}

    class FakeAgent:
        def invoke(self, payload):
            assert payload["messages"] == [{"role": "user", "content": "Hello"}]
            return {"messages": [SimpleNamespace(content="Hello from the assistant.")]}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return FakeAgent()

    monkeypatch.setattr(assistant, "_get_model", lambda: object())
    monkeypatch.setattr(assistant, "create_agent", fake_create_agent)

    answer = assistant.answer_question(
        [{"role": "user", "content": "Hello"}],
        AssistantSession(),
        None,
    )

    assert answer == "Hello from the assistant."
    assert {tool.name for tool in captured["tools"]} == {
        "search_google",
        "get_weather",
        "get_current_location",
    }
