from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Literal
from uuid import UUID

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from openai import OpenAIError
from pydantic import BaseModel, Field
from pypdf.errors import PdfReadError

from backend.app.assistant import answer_question
from backend.app.documents import (
    MAX_UPLOAD_BYTES,
    create_csv_index,
    create_pdf_index,
    csv_preview,
)
from backend.app.sessions import delete_session, get_session


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Personal Assistant API",
    version="1.0.0",
    description="Python API for the React personal assistant.",
)

cors_origins = [
    origin.strip()
    for origin in os.getenv(
        "CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["Content-Type"],
)


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20_000)


class Location(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)


class ChatRequest(BaseModel):
    messages: list[ChatMessage] = Field(min_length=1, max_length=40)
    location: Location | None = None


def _validate_session_id(session_id: str) -> str:
    try:
        return str(UUID(session_id))
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid session ID.") from error


async def _read_upload(upload: UploadFile, allowed_extension: str) -> bytes:
    filename = upload.filename or ""
    if Path(filename).suffix.lower() != allowed_extension:
        raise HTTPException(
            status_code=400,
            detail=f"Only {allowed_extension} files are supported.",
        )
    content = await upload.read(MAX_UPLOAD_BYTES + 1)
    if not content:
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Files must be {MAX_UPLOAD_BYTES // (1024 * 1024)} MB or smaller.",
        )
    return content


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/sessions/{session_id}")
def session_info(session_id: str) -> dict[str, object]:
    session = get_session(_validate_session_id(session_id))
    with session.lock:
        csv = (
            csv_preview(session.csv_name, session.csv_dataframe)
            if session.csv_name and session.csv_dataframe is not None
            else None
        )
        return {"documents": session.document_names, "csv": csv}


@app.post("/api/sessions/{session_id}/chat")
def chat(session_id: str, request: ChatRequest) -> dict[str, str]:
    session_id = _validate_session_id(session_id)
    if request.messages[-1].role != "user":
        raise HTTPException(
            status_code=422,
            detail="The last chat message must be from the user.",
        )
    if sum(len(message.content) for message in request.messages) > 60_000:
        raise HTTPException(
            status_code=413,
            detail="The conversation is too long. Start a new conversation and try again.",
        )

    session = get_session(session_id)
    location = (
        request.location.model_dump()
        if request.location is not None
        else None
    )
    try:
        with session.lock:
            answer = answer_question(
                [message.model_dump() for message in request.messages],
                session,
                location,
            )
    except RuntimeError as error:
        if str(error) == "GROQ_API_KEY is not configured.":
            raise HTTPException(
                status_code=503,
                detail="The assistant is not configured. Set GROQ_API_KEY on the backend.",
            ) from error
        logger.exception("The assistant could not complete the request.")
        raise HTTPException(
            status_code=502,
            detail="The assistant service did not return a response.",
        ) from error
    except (OpenAIError, requests.RequestException, ValueError) as error:
        logger.exception("The assistant provider request failed.")
        raise HTTPException(
            status_code=502,
            detail="An AI or search service request failed. Check the backend configuration.",
        ) from error

    return {"session_id": session_id, "answer": answer}


@app.post("/api/sessions/{session_id}/documents")
async def upload_documents(
    session_id: str,
    files: list[UploadFile] = File(...),
) -> dict[str, object]:
    session_id = _validate_session_id(session_id)
    if not files:
        raise HTTPException(status_code=400, detail="Choose at least one PDF file.")
    if len(files) > 10:
        raise HTTPException(status_code=400, detail="Upload no more than 10 PDFs at once.")

    upload_data = []
    for upload in files:
        content = await _read_upload(upload, ".pdf")
        upload_data.append((upload.filename or "document.pdf", content))

    try:
        vector_store, names = create_pdf_index(upload_data)
    except (ValueError, OSError, PdfReadError) as error:
        raise HTTPException(status_code=400, detail=f"Could not read the PDFs: {error}") from error
    except OpenAIError as error:
        logger.exception("Could not create embeddings for uploaded PDFs.")
        raise HTTPException(
            status_code=502,
            detail="Could not create document embeddings. Check OPENAI_API_KEY.",
        ) from error

    session = get_session(session_id)
    with session.lock:
        session.document_store = vector_store
        session.document_names = names
    return {"files": names}


@app.delete("/api/sessions/{session_id}/documents")
def clear_documents(session_id: str) -> dict[str, str]:
    session = get_session(_validate_session_id(session_id))
    with session.lock:
        session.document_store = None
        session.document_names = []
    return {"status": "cleared"}


@app.post("/api/sessions/{session_id}/csv")
async def upload_csv(session_id: str, file: UploadFile = File(...)) -> dict[str, object]:
    session_id = _validate_session_id(session_id)
    content = await _read_upload(file, ".csv")
    name = file.filename or "uploaded.csv"

    try:
        vector_store, dataframe = create_csv_index(name, content)
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except OpenAIError as error:
        logger.exception("Could not create embeddings for uploaded CSV.")
        raise HTTPException(
            status_code=502,
            detail="Could not create CSV embeddings. Check OPENAI_API_KEY.",
        ) from error

    session = get_session(session_id)
    with session.lock:
        session.csv_store = vector_store
        session.csv_dataframe = dataframe
        session.csv_name = name
    return csv_preview(name, dataframe)


@app.delete("/api/sessions/{session_id}/csv")
def clear_csv(session_id: str) -> dict[str, str]:
    session = get_session(_validate_session_id(session_id))
    with session.lock:
        session.csv_store = None
        session.csv_dataframe = None
        session.csv_name = None
    return {"status": "cleared"}


@app.delete("/api/sessions/{session_id}")
def clear_session(session_id: str) -> dict[str, str]:
    delete_session(_validate_session_id(session_id))
    return {"status": "cleared"}
