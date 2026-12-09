from __future__ import annotations

import io
import re
from typing import Any

import pandas as pd
from langchain_core.documents import Document
from langchain_core.vectorstores import InMemoryVectorStore
from langchain_openai import OpenAIEmbeddings
from langchain_text_splitters import RecursiveCharacterTextSplitter
from pypdf import PdfReader


MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_CSV_ROWS = 10_000
EMBEDDING_MODEL = "text-embedding-3-large"


def _create_embeddings() -> OpenAIEmbeddings:
    return OpenAIEmbeddings(model=EMBEDDING_MODEL)


def create_pdf_index(files: list[tuple[str, bytes]]) -> tuple[Any, list[str]]:
    documents: list[Document] = []
    for name, content in files:
        reader = PdfReader(io.BytesIO(content))
        for page_number, page in enumerate(reader.pages, start=1):
            page_text = page.extract_text() or ""
            if page_text.strip():
                documents.append(
                    Document(
                        page_content=page_text,
                        metadata={"source": name, "page": page_number},
                    )
                )

    if not documents:
        raise ValueError("The uploaded PDF files contain no readable text.")

    chunks = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
    ).split_documents(documents)
    if not chunks:
        raise ValueError("The uploaded PDF files contain no readable text.")

    return InMemoryVectorStore.from_documents(
        documents=chunks,
        embedding=_create_embeddings(),
    ), [name for name, _ in files]


def _find_exact_csv_matches(dataframe: pd.DataFrame, query: str) -> str | None:
    quoted_phrases = re.findall(r'["“]([^"”]+)["”]', query)
    for phrase in quoted_phrases:
        normalized_phrase = re.sub(r"\s+", " ", phrase).strip().casefold()
        if not normalized_phrase:
            continue

        match_mask = pd.Series(False, index=dataframe.index, dtype=bool)
        for column_position in range(dataframe.shape[1]):
            values = (
                dataframe.iloc[:, column_position]
                .astype("string")
                .fillna("")
                .str.replace(r"\s+", " ", regex=True)
                .str.casefold()
            )
            match_mask |= values.str.contains(
                re.escape(normalized_phrase),
                regex=True,
                na=False,
            )

        matches = dataframe.loc[match_mask]
        if matches.empty:
            continue

        formatted_rows = []
        for match_number, (_, row) in enumerate(matches.head(10).iterrows(), start=1):
            fields = ", ".join(
                f"{column}: {value}"
                for column, value in zip(dataframe.columns, row.tolist())
                if not pd.isna(value)
            )
            formatted_rows.append(f"Match {match_number}: {fields}")

        return (
            f"Exact CSV match for {phrase!r}: found {len(matches)} row(s).\n"
            + "\n".join(formatted_rows)
        )

    return None


def create_csv_index(
    name: str,
    content: bytes,
) -> tuple[Any, pd.DataFrame]:
    if not content:
        raise ValueError("The CSV file is empty.")

    try:
        dataframe = pd.read_csv(io.BytesIO(content), encoding="utf-8-sig")
    except (
        pd.errors.EmptyDataError,
        pd.errors.ParserError,
        UnicodeDecodeError,
    ) as error:
        raise ValueError(f"Could not read the CSV file: {error}") from error

    if dataframe.empty:
        raise ValueError("The CSV file contains no data rows.")
    if len(dataframe) > MAX_CSV_ROWS:
        raise ValueError(f"CSV files may contain at most {MAX_CSV_ROWS:,} data rows.")

    row_documents = [
        Document(
            page_content=", ".join(
                f"{column}: {value}"
                for column, value in row.items()
                if not pd.isna(value)
            ),
            metadata={"source": name, "row": index + 1},
        )
        for index, row in dataframe.iterrows()
    ]
    numeric_columns = dataframe.select_dtypes(include="number")
    overview = [
        f"CSV file {name} contains {len(dataframe)} rows "
        f"and {len(dataframe.columns)} columns.",
        "Column types:\n" + dataframe.dtypes.to_string(),
        "Missing values per column:\n" + dataframe.isna().sum().to_string(),
    ]
    if not numeric_columns.empty:
        overview.append(
            "Numeric column statistics:\n"
            + numeric_columns.describe().transpose().to_string()
        )
    row_documents.append(
        Document(
            page_content="\n\n".join(overview),
            metadata={"source": name, "type": "summary"},
        )
    )

    chunks = RecursiveCharacterTextSplitter(
        chunk_size=1000,
        chunk_overlap=200,
    ).split_documents(row_documents)
    if not chunks:
        raise ValueError("The CSV file contains no readable content.")

    vector_store = InMemoryVectorStore.from_documents(
        documents=chunks,
        embedding=_create_embeddings(),
    )
    return vector_store, dataframe


def csv_preview(name: str, dataframe: pd.DataFrame) -> dict[str, Any]:
    numeric_columns = dataframe.select_dtypes(include="number")
    numeric_stats: dict[str, dict[str, str]] = {}
    if not numeric_columns.empty:
        stats = numeric_columns.describe().transpose()
        for column, row in stats.iterrows():
            numeric_stats[str(column)] = {
                key: f"{value:g}" for key, value in row.items()
            }

    preview = dataframe.head(100).fillna("").astype(str)
    return {
        "name": name,
        "rows": len(dataframe),
        "columns": [str(column) for column in dataframe.columns],
        "preview": preview.to_dict(orient="records"),
        "missing_values": {
            str(column): int(count)
            for column, count in dataframe.isna().sum().items()
        },
        "numeric_stats": numeric_stats,
    }


def find_csv_context(
    vector_store: Any,
    dataframe: pd.DataFrame,
    query: str,
) -> str:
    exact_matches = _find_exact_csv_matches(dataframe, query)
    if exact_matches:
        return exact_matches
    relevant_docs = vector_store.similarity_search(query=query, k=6)
    return "\n\n".join(doc.page_content for doc in relevant_docs) or (
        "No matching CSV content found."
    )
