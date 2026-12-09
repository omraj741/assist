# Assist — Personal AI

A React chat interface backed by a Python API. The assistant can answer general questions with Groq, search the web with SearchApi, check current weather, and answer questions about uploaded PDF and CSV files. It does not use PostgreSQL or MCP Toolbox.

## What you need

- Python 3.10 or newer
- Node.js 20 or newer
- A Groq API key (required for chat)
- An OpenAI API key (required for PDF/CSV uploads and embeddings)
- A SearchApi API key (optional; required for web search)

Weather lookups use Open-Meteo and do not require an API key. Browser location is optional and is requested only when you click **Use my location**.

## Run locally on Windows

Open two PowerShell terminals in the project folder.

### 1. Configure backend keys

If you do not already have a project-root `.env` file, create one from the example:

```powershell
if (-not (Test-Path .env)) {
  Copy-Item .env.example .env
}
```

Edit `.env` and add your own keys. Never commit or share this file.

### 2. Install and start the Python API

In the first terminal:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python -m uvicorn backend.app.main:app --reload --host 127.0.0.1 --port 8000
```

The API health check is at `http://127.0.0.1:8000/api/health`.

### 3. Install and start the React frontend

In the second terminal:

```powershell
Set-Location frontend
npm install
npm run dev
```

Open the local URL printed by Vite, usually `http://localhost:5173`.

## API and frontend configuration

The Python API reads secrets from the project-root `.env` file or the deployment platform’s secret settings:

```dotenv
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-20b
SEARCHAPI_API_KEY=your_searchapi_api_key
OPENAI_API_KEY=your_openai_api_key
CORS_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
```

`GROQ_API_KEY` is required for chat. `OPENAI_API_KEY` is needed only for file indexing. `SEARCHAPI_API_KEY` enables web search. Set `CORS_ORIGINS` to the exact deployed frontend origin when hosting the API and frontend separately.

For a frontend hosted separately from the API, set `VITE_API_BASE_URL` in the frontend build environment to the API’s public HTTPS URL (for example, `https://api.example.com`). Do not put provider API keys in frontend environment variables.

## Deploy

The project can be deployed as two services:

1. Deploy the Python API as a web service from the repository root.
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn backend.app.main:app --host 0.0.0.0 --port $PORT`
   - Configure `GROQ_API_KEY`, optional `SEARCHAPI_API_KEY`, optional `OPENAI_API_KEY`, and `CORS_ORIGINS` as private service variables.
2. Deploy `frontend/` as a static Vite site.
   - Build command: `npm install && npm run build`
   - Publish directory: `dist`
   - Set `VITE_API_BASE_URL` to the API’s HTTPS URL before building.

Alternatively, run both services on one VPS and put an HTTPS reverse proxy in front of them. The API has no database dependency; uploaded-file indexes and chat sessions are held in server memory and expire after about an hour. They are lost when the API restarts, so this setup is intended for a single API instance. Add persistent storage and user authentication before relying on it for durable or multi-user history.

The API limits uploads to 10 MB per file and CSVs to 10,000 rows. Uploaded PDF/CSV content is sent to OpenAI’s embedding API to enable file search. The API does not include sign-in or request rate limiting; before making it publicly available, add access controls and usage limits to protect your service-provider quotas. CORS settings alone are not authentication.

## Tests

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
```

Build-check the frontend:

```powershell
Set-Location frontend
npm run build
```
