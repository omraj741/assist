from __future__ import annotations

import logging
import os
import re
import threading
import time
from functools import lru_cache
from typing import Any

import requests
from langchain.agents import create_agent
from langchain_core.tools import tool
from langchain_groq import ChatGroq
from openai import OpenAIError

from backend.app.documents import find_csv_context
from backend.app.sessions import AssistantSession


logger = logging.getLogger(__name__)
_NOMINATIM_LOCK = threading.Lock()
_NOMINATIM_LAST_REQUEST = 0.0


@lru_cache(maxsize=1)
def _get_model() -> ChatGroq:
    if not os.getenv("GROQ_API_KEY"):
        raise RuntimeError("GROQ_API_KEY is not configured.")
    return ChatGroq(
        model=os.getenv("GROQ_MODEL", "openai/gpt-oss-20b"),
        temperature=0,
    )


def _search_google(query: str) -> str:
    api_key = os.getenv("SEARCHAPI_API_KEY")
    if not api_key:
        return "Web search is unavailable because SEARCHAPI_API_KEY is not configured."

    response = requests.get(
        "https://www.searchapi.io/api/v1/search",
        params={"engine": "google", "q": query, "api_key": api_key},
        timeout=30,
    )
    response.raise_for_status()
    results = response.json().get("organic_results", [])
    return "\n\n".join(
        f"{item.get('title', '')}\n{item.get('link', '')}\n{item.get('snippet', '')}"
        for item in results[:5]
    ) or "No organic results found."


@tool
def search_google(query: str) -> str:
    """Search Google for current information and return the top results."""
    try:
        return _search_google(query)
    except requests.RequestException:
        logger.exception("Google search request failed.")
        return "Web search failed. Please try again later."


def _get_weather_at_coordinates(latitude: float, longitude: float, place: str) -> str:
    response = requests.get(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "precipitation,weather_code,wind_speed_10m"
            ),
            "timezone": "auto",
        },
        timeout=15,
    )
    response.raise_for_status()
    weather_data = response.json()
    current = weather_data["current"]
    units = weather_data.get("current_units", {})
    conditions = {
        0: "clear sky",
        1: "mainly clear",
        2: "partly cloudy",
        3: "overcast",
        45: "fog",
        48: "depositing rime fog",
        51: "light drizzle",
        53: "moderate drizzle",
        55: "dense drizzle",
        56: "light freezing drizzle",
        57: "dense freezing drizzle",
        61: "slight rain",
        63: "moderate rain",
        65: "heavy rain",
        66: "light freezing rain",
        67: "heavy freezing rain",
        71: "slight snow",
        73: "moderate snow",
        75: "heavy snow",
        77: "snow grains",
        80: "slight rain showers",
        81: "moderate rain showers",
        82: "violent rain showers",
        85: "slight snow showers",
        86: "heavy snow showers",
        95: "thunderstorm",
        96: "thunderstorm with slight hail",
        99: "thunderstorm with heavy hail",
    }
    condition = conditions.get(current["weather_code"], "unknown conditions")
    return (
        f"Current weather for {place} at {current['time']}: {condition}, "
        f"{current['temperature_2m']}{units.get('temperature_2m', '°C')}, "
        f"feels like {current['apparent_temperature']}"
        f"{units.get('apparent_temperature', '°C')}, "
        f"humidity {current['relative_humidity_2m']}"
        f"{units.get('relative_humidity_2m', '%')}, "
        f"wind {current['wind_speed_10m']}"
        f"{units.get('wind_speed_10m', ' km/h')}, "
        f"precipitation {current['precipitation']}"
        f"{units.get('precipitation', ' mm')}."
    )


def _get_city_name_from_coordinates(latitude: float, longitude: float) -> str | None:
    global _NOMINATIM_LAST_REQUEST

    with _NOMINATIM_LOCK:
        elapsed = time.monotonic() - _NOMINATIM_LAST_REQUEST
        if elapsed < 1:
            time.sleep(1 - elapsed)
        response = requests.get(
            "https://nominatim.openstreetmap.org/reverse",
            params={
                "lat": round(latitude, 4),
                "lon": round(longitude, 4),
                "format": "jsonv2",
                "zoom": 10,
                "addressdetails": 1,
                "accept-language": "en",
            },
            headers={"User-Agent": "PersonalAssistant/1.0"},
            timeout=15,
        )
        _NOMINATIM_LAST_REQUEST = time.monotonic()

    response.raise_for_status()
    address = response.json().get("address", {})
    city = next(
        (
            address[key]
            for key in ("city", "town", "village", "municipality", "borough", "county")
            if address.get(key)
        ),
        None,
    )
    if not city:
        return None

    parts = [city]
    for key in ("state", "country"):
        value = address.get(key)
        if value and value not in parts:
            parts.append(value)
    return ", ".join(parts)


def _is_location_question(query: str) -> bool:
    lowered = query.lower().replace("’", "'")
    return any(
        re.search(pattern, lowered)
        for pattern in (
            r"\bwhere\s+am\s+i(?:\s+located)?\b",
            r"\bwhat(?:'s| is)\s+my\s+(?:current\s+)?location\b",
            r"\bmy\s+(?:current\s+)?location\b",
            r"\bwhat\s+(?:city|town)\s+am\s+i\s+in\b",
            r"\bwhich\s+city\s+am\s+i\s+in\b",
            r"\bwhat\s+is\s+my\s+city\b",
        )
    )


def _is_weather_question(query: str) -> bool:
    return bool(
        re.search(
            r"\b(?:weather|temperature|temp|outside|out\s+side|rain|wind|humidity)\b",
            query,
            flags=re.IGNORECASE,
        )
    )


def _has_explicit_weather_place(query: str) -> bool:
    return bool(
        re.search(
            r"\b(?:in|for|near|at)\s+(?!my\b|here\b|there\b|outside\b|today\b|"
            r"tomorrow\b|now\b|currently\b|the\b|me\b)[a-z]",
            query,
            flags=re.IGNORECASE,
        )
    )


def _answer_location_question(
    query: str,
    location: dict[str, float] | None,
) -> str | None:
    if _is_location_question(query):
        if not location:
            return "Your location has not been shared. Use the location button, or ask about a city."
        try:
            city_name = _get_city_name_from_coordinates(
                location["latitude"],
                location["longitude"],
            )
        except requests.RequestException as error:
            logger.warning(
                "Reverse geocoding failed (%s).",
                type(error).__name__,
            )
            return (
                "I couldn't look up your city right now. Please try again shortly, "
                "or ask about a city by name."
            )
        if not city_name:
            return "I couldn't determine a city for your shared location. You can ask about a city by name."
        return f"Your approximate city is {city_name}."

    if _is_weather_question(query) and not _has_explicit_weather_place(query):
        if not location:
            return "I don't have your location yet. Use the location button or ask about a city."
        place = "your shared location"
        try:
            city_name = _get_city_name_from_coordinates(
                location["latitude"],
                location["longitude"],
            )
        except requests.RequestException:
            logger.exception("Could not look up the city for the shared location.")
        else:
            if city_name:
                place = city_name
        return _get_weather_at_coordinates(
            location["latitude"],
            location["longitude"],
            place,
        )

    return None


def _build_tools(
    session: AssistantSession,
    location: dict[str, float] | None,
) -> list[Any]:
    tools: list[Any] = [search_google]

    @tool
    def get_weather(city: str = "") -> str:
        """Get current weather for a named city, or the user's shared location."""
        city = city.strip()
        if city:
            response = requests.get(
                "https://geocoding-api.open-meteo.com/v1/search",
                params={"name": city, "count": 1, "language": "en", "format": "json"},
                timeout=15,
            )
            response.raise_for_status()
            locations = response.json().get("results", [])
            if not locations:
                return f"No matching location found for '{city}'."
            result = locations[0]
            place = ", ".join(
                part
                for part in (result.get("name"), result.get("admin1"), result.get("country"))
                if part
            )
            return _get_weather_at_coordinates(
                result["latitude"],
                result["longitude"],
                place,
            )

        if not location:
            return "Current location is unavailable. Share your location or provide a city."
        return _get_weather_at_coordinates(
            location["latitude"],
            location["longitude"],
            "your shared location",
        )

    @tool
    def get_current_location() -> str:
        """Find the approximate city for the user's shared browser location."""
        if not location:
            return "Current location is unavailable. Use the location button first."
        city_name = _get_city_name_from_coordinates(
            location["latitude"],
            location["longitude"],
        )
        if not city_name:
            return "I couldn't determine a city name for the shared location."
        return f"Your approximate city is {city_name}."

    tools.extend([get_weather, get_current_location])

    if session.document_store is not None:
        @tool
        def retrieve_documents(query: str) -> str:
            """Search the user's uploaded PDF documents for relevant information."""
            documents = session.document_store.similarity_search(query=query, k=4)
            return "\n\n".join(document.page_content for document in documents) or (
                "No relevant document text found."
            )

        tools.append(retrieve_documents)

    if session.csv_store is not None and session.csv_dataframe is not None:
        @tool
        def retrieve_csv_context(query: str) -> str:
            """Search the uploaded CSV, checking exact quoted values first."""
            return find_csv_context(
                session.csv_store,
                session.csv_dataframe,
                query,
            )

        tools.append(retrieve_csv_context)

    return tools


def answer_question(
    messages: list[dict[str, str]],
    session: AssistantSession,
    location: dict[str, float] | None,
) -> str:
    latest_user_message = next(
        (
            message["content"]
            for message in reversed(messages)
            if message.get("role") == "user"
        ),
        "",
    )
    location_or_weather_answer = _answer_location_question(
        latest_user_message,
        location,
    )
    if location_or_weather_answer is not None:
        return location_or_weather_answer

    model = _get_model()
    tools = _build_tools(session, location)
    system_prompt = (
        "You are a helpful personal assistant. Use search_google for current facts and "
        "web research. Use get_weather for current weather, and get_current_location "
        "only when the user asks where they are and has shared browser location. "
        "Never invent search results, weather, or location. "
    )
    if session.document_store is not None:
        system_prompt += (
            "For questions about uploaded PDFs, call retrieve_documents and answer "
            "from the retrieved text. "
        )
    if session.csv_store is not None:
        system_prompt += (
            "For questions about the uploaded CSV, call retrieve_csv_context. "
            "Do not infer dataset-wide facts from a few retrieved rows unless the "
            "provided summary contains the needed statistics. "
        )
    system_prompt += (
        "For other requests, answer directly. If a capability is unavailable, explain "
        "that clearly instead of pretending it worked."
    )

    agent = create_agent(
        model=model,
        tools=tools,
        system_prompt=system_prompt,
    )
    result = agent.invoke({"messages": messages})
    response_messages = result.get("messages", [])
    if not response_messages:
        raise RuntimeError("The assistant returned no response.")

    content = response_messages[-1].content
    if isinstance(content, str):
        answer = content.strip()
    elif isinstance(content, list):
        answer = "\n".join(
            block["text"]
            for block in content
            if isinstance(block, dict) and isinstance(block.get("text"), str)
        ).strip()
    else:
        answer = ""
    if not answer:
        raise RuntimeError("The assistant returned an empty response.")
    return answer
