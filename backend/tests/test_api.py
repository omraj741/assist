from uuid import uuid4

from fastapi.testclient import TestClient

from backend.app import assistant
from backend.app import main
from backend.app.main import app


client = TestClient(app)


def test_health_endpoint() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_chat_explains_missing_groq_key(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assistant._get_model.cache_clear()
    try:
        response = client.post(
            f"/api/sessions/{uuid4()}/chat",
            json={"messages": [{"role": "user", "content": "Hello"}]},
        )
    finally:
        assistant._get_model.cache_clear()

    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]


def test_chat_requires_last_message_from_user() -> None:
    response = client.post(
        f"/api/sessions/{uuid4()}/chat",
        json={"messages": [{"role": "assistant", "content": "Hello"}]},
    )
    assert response.status_code == 422
    assert "last chat message" in response.json()["detail"]


def test_chat_rejects_oversized_conversation_history() -> None:
    messages = [
        {"role": role, "content": "x" * 16_000}
        for role in ("user", "assistant", "user", "assistant", "user")
    ]
    response = client.post(
        f"/api/sessions/{uuid4()}/chat",
        json={"messages": messages},
    )
    assert response.status_code == 413
    assert "conversation is too long" in response.json()["detail"]


def test_chat_passes_shared_location_to_assistant(monkeypatch) -> None:
    received = {}

    def fake_answer_question(messages, session, location):
        received["location"] = location
        return "Your approximate city is Pune."

    monkeypatch.setattr(main, "answer_question", fake_answer_question)
    response = client.post(
        f"/api/sessions/{uuid4()}/chat",
        json={
            "messages": [{"role": "user", "content": "my location"}],
            "location": {"latitude": 18.52, "longitude": 73.85},
        },
    )

    assert response.status_code == 200
    assert received["location"] == {"latitude": 18.52, "longitude": 73.85}
    assert response.json()["answer"] == "Your approximate city is Pune."


def test_chat_returns_clear_answer_when_reverse_geocoding_fails(monkeypatch) -> None:
    def fail_lookup(latitude, longitude):
        raise assistant.requests.Timeout("request timed out")

    monkeypatch.setattr(assistant, "_get_city_name_from_coordinates", fail_lookup)
    response = client.post(
        f"/api/sessions/{uuid4()}/chat",
        json={
            "messages": [{"role": "user", "content": "What city am I in?"}],
            "location": {"latitude": 0, "longitude": 0},
        },
    )

    assert response.status_code == 200
    assert response.json()["answer"] == (
        "I couldn't look up your city right now. Please try again shortly, "
        "or ask about a city by name."
    )


def test_pdf_endpoint_rejects_non_pdf_files() -> None:
    response = client.post(
        f"/api/sessions/{uuid4()}/documents",
        files=[("files", ("notes.txt", b"not a PDF", "text/plain"))],
    )
    assert response.status_code == 400
    assert "Only .pdf files" in response.json()["detail"]


def test_pdf_endpoint_reports_invalid_pdf() -> None:
    response = client.post(
        f"/api/sessions/{uuid4()}/documents",
        files=[("files", ("broken.pdf", b"not a PDF", "application/pdf"))],
    )
    assert response.status_code == 400
    assert "Could not read the PDFs" in response.json()["detail"]
