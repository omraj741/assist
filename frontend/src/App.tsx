import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, FormEvent, KeyboardEvent } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  ArrowDown,
  ArrowUp,
  Check,
  CircleHelp,
  FileText,
  LoaderCircle,
  MapPin,
  Paperclip,
  Plus,
  RefreshCw,
  Sparkles,
  Table2,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import {
  checkHealth,
  clearCsv,
  clearDocuments,
  clearSession,
  getSession,
  sendMessage,
  uploadCsv,
  uploadPdfs,
} from "./api";
import type { ChatMessage, CsvPreview } from "./api";

const STORAGE_KEYS = {
  session: "assist.session",
  messages: "assist.messages",
};

function readMessages(): ChatMessage[] {
  try {
    const stored = localStorage.getItem(STORAGE_KEYS.messages);
    if (!stored) return [];
    const parsed: unknown = JSON.parse(stored);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter(
      (message): message is ChatMessage =>
        message &&
        (message.role === "user" || message.role === "assistant") &&
        typeof message.content === "string",
    );
  } catch {
    return [];
  }
}

function createSessionId(): string {
  return crypto.randomUUID();
}

function App() {
  const [sessionId, setSessionId] = useState(
    () => localStorage.getItem(STORAGE_KEYS.session) ?? createSessionId(),
  );
  const [messages, setMessages] = useState<ChatMessage[]>(readMessages);
  const [input, setInput] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [isUploading, setIsUploading] = useState(false);
  const [error, setError] = useState("");
  const [apiReady, setApiReady] = useState<boolean | null>(null);
  const [documents, setDocuments] = useState<string[]>([]);
  const [csv, setCsv] = useState<CsvPreview | null>(null);
  const [location, setLocation] = useState<GeolocationCoordinates | null>(null);
  const [locationMessage, setLocationMessage] = useState("");
  const [showCsvPreview, setShowCsvPreview] = useState(false);
  const [showAttachments, setShowAttachments] = useState(false);
  const pdfInputRef = useRef<HTMLInputElement>(null);
  const csvInputRef = useRef<HTMLInputElement>(null);
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEYS.session, sessionId);
  }, [sessionId]);

  useEffect(() => {
    localStorage.setItem(STORAGE_KEYS.messages, JSON.stringify(messages));
  }, [messages]);

  useEffect(() => {
    let active = true;
    checkHealth()
      .then(() => active && setApiReady(true))
      .catch(() => active && setApiReady(false));
    getSession(sessionId)
      .then((result) => {
        if (!active) return;
        setDocuments(result.documents);
        setCsv(result.csv);
      })
      .catch(() => {
        if (active) setApiReady(false);
      });
    return () => {
      active = false;
    };
  }, [sessionId]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, isSending]);

  useEffect(() => {
    if (!textareaRef.current) return;
    textareaRef.current.style.height = "auto";
    textareaRef.current.style.height = `${Math.min(textareaRef.current.scrollHeight, 180)}px`;
  }, [input]);

  async function submitMessage(text: string) {
    const content = text.trim();
    if (!content || isSending) return;
    setError("");
    setInput("");
    setIsSending(true);
    const nextMessages = [
      ...messages,
      { role: "user" as const, content },
    ].slice(-40);
    setMessages(nextMessages);
    try {
      const result = await sendMessage(sessionId, nextMessages, location);
      setMessages([...nextMessages, { role: "assistant", content: result.answer }]);
      setApiReady(true);
    } catch (requestError) {
      setError(
        requestError instanceof Error ? requestError.message : "Something went wrong.",
      );
    } finally {
      setIsSending(false);
      textareaRef.current?.focus();
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void submitMessage(input);
  }

  function onInputKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void submitMessage(input);
    }
  }

  async function onPdfFilesSelected(event: ChangeEvent<HTMLInputElement>) {
    const files = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = "";
    if (!files.length) return;
    setError("");
    setIsUploading(true);
    try {
      const result = await uploadPdfs(sessionId, files);
      setDocuments(result.files);
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "PDF upload failed.");
    } finally {
      setIsUploading(false);
    }
  }

  async function onCsvSelected(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    setError("");
    setIsUploading(true);
    try {
      setCsv(await uploadCsv(sessionId, file));
    } catch (uploadError) {
      setError(uploadError instanceof Error ? uploadError.message : "CSV upload failed.");
    } finally {
      setIsUploading(false);
    }
  }

  async function onClearDocuments() {
    setError("");
    try {
      await clearDocuments(sessionId);
      setDocuments([]);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Could not clear PDFs.");
    }
  }

  async function onClearCsv() {
    setError("");
    try {
      await clearCsv(sessionId);
      setCsv(null);
      setShowCsvPreview(false);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : "Could not clear CSV.");
    }
  }

  async function onNewChat() {
    let cleanupWarning = "";
    try {
      await clearSession(sessionId);
    } catch {
      cleanupWarning = "The previous server session could not be cleared and will expire automatically.";
    }
    setSessionId(createSessionId());
    setMessages([]);
    setDocuments([]);
    setCsv(null);
    setInput("");
    setError(cleanupWarning);
    setLocation(null);
    setLocationMessage("");
  }

  function onUseLocation() {
    setLocationMessage("");
    if (!navigator.geolocation) {
      setLocationMessage("Location is not supported by this browser.");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      ({ coords }) => {
        setLocation(coords);
        setLocationMessage("Location is ready for weather and city questions.");
      },
      (geoError) => {
        setLocationMessage(
          geoError.code === geoError.PERMISSION_DENIED
            ? "Location permission was denied. You can still ask about a city."
            : "Could not get your location. You can still ask about a city.",
        );
      },
      { enableHighAccuracy: false, timeout: 10000, maximumAge: 300000 },
    );
  }

  const isEmpty = messages.length === 0;

  return (
    <main className="app-shell">
      <aside className="sidebar">
        <h2 className="sidebar-title">
          Document knowledge
          <span title="Uploaded files are temporary and tied to this browser session.">
            <CircleHelp size={15} />
          </span>
        </h2>

        <section className="upload-section">
          <label>Upload PDF documents</label>
          <button
            className="upload-card"
            onClick={() => pdfInputRef.current?.click()}
            disabled={isUploading}
          >
            <span className="upload-control">
              <span className="upload-action"><Upload size={15} /> Upload</span>
              <span className="upload-size">10 MB per file · PDF</span>
            </span>
          </button>
          {documents.length > 0 && (
            <div className="file-chip-list">
              {documents.map((name) => <span className="file-chip" key={name}>{name}</span>)}
              <button className="icon-button small clear-files" aria-label="Clear PDF documents" onClick={() => void onClearDocuments()}>
                <Trash2 size={14} />
              </button>
            </div>
          )}
        </section>

        <section className="upload-section">
          <label>Upload a CSV file</label>
          <button
            className="upload-card"
            onClick={() => csvInputRef.current?.click()}
            disabled={isUploading}
          >
            <span className="upload-control">
              <span className="upload-action"><Upload size={15} /> Upload</span>
              <span className="upload-size">10 MB per file · CSV</span>
            </span>
          </button>
          {csv && (
            <div className="csv-file-card">
              <div className="csv-card-heading">
                <span className="file-chip">{csv.name}</span>
                <button className="icon-button small" aria-label="Remove CSV" onClick={() => void onClearCsv()}>
                  <X size={14} />
                </button>
              </div>
              <button
                className="preview-link"
                onClick={() => setShowCsvPreview((value) => !value)}
              >
                {showCsvPreview ? "Hide preview" : "Preview data & summary"}
                <ArrowDown size={13} className={showCsvPreview ? "rotate-icon" : ""} />
              </button>
              {showCsvPreview && (
                <div className="csv-preview-content">
                  <div className="csv-preview-table">
                    <table>
                      <thead>
                        <tr>{csv.columns.slice(0, 5).map((column) => <th key={column}>{column}</th>)}</tr>
                      </thead>
                      <tbody>
                        {csv.preview.map((row, index) => (
                          <tr key={index}>
                            {csv.columns.slice(0, 5).map((column) => <td key={column}>{row[column]}</td>)}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  <div className="csv-insights">
                    <strong>Missing values</strong>
                    {Object.entries(csv.missing_values).map(([column, count]) => (
                      <div key={column}><span>{column}</span><b>{count}</b></div>
                    ))}
                    {Object.keys(csv.numeric_stats).length > 0 && (
                      <>
                        <strong>Numeric columns</strong>
                        {Object.entries(csv.numeric_stats).map(([column, stats]) => (
                          <div key={column}>
                            <span>{column}: mean {stats.mean}, min {stats.min}, max {stats.max}</span>
                          </div>
                        ))}
                      </>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}
        </section>

        <div className="sidebar-footer">
          <span className={`connection-indicator ${apiReady ? "connected" : apiReady === false ? "disconnected" : ""}`} />
          <span>{apiReady ? "Assistant connected" : apiReady === false ? "Assistant offline" : "Connecting..."}</span>
        </div>

        <input
          ref={pdfInputRef}
          className="visually-hidden"
          type="file"
          accept=".pdf,application/pdf"
          multiple
          onChange={(event) => void onPdfFilesSelected(event)}
        />
        <input
          ref={csvInputRef}
          className="visually-hidden"
          type="file"
          accept=".csv,text/csv"
          onChange={(event) => void onCsvSelected(event)}
        />
      </aside>

      <section className="main-panel">
        <header className="assistant-heading">
          <div>
            <h1>I'm your personal assistant</h1>
            <p>Ask me about your files, the web, or anything on your mind.</p>
          </div>
          <div className="heading-actions">
            {messages.length > 0 && (
              <button className="new-chat-button" onClick={() => void onNewChat()}>
                <Plus size={15} />
                New conversation
              </button>
            )}
          </div>
        </header>

        <section className="location-notice">
          <div className={`location-notice-icon ${location ? "detected" : ""}`}>
            {location ? <Check size={16} /> : <MapPin size={16} />}
          </div>
          <div className="location-notice-copy">
            <strong>{location ? "Current location detected." : "Location is optional."}</strong>
            <p>
              {location
                ? "Location is ready for weather and city questions. Ask “What is my location?” to find your approximate city."
                : "Share your location when you want local weather or city information."}
            </p>
            {locationMessage && <p className="location-message">{locationMessage}</p>}
          </div>
          <button className="location-button" onClick={onUseLocation}>
            {location ? "Refresh location" : "Use my location"}
            <RefreshCw size={14} />
          </button>
        </section>

        <div className="conversation">
          {!isEmpty && (
            <div className="message-list">
              {messages.map((message, index) => (
                <article className={`message-row ${message.role}`} key={`${index}-${message.role}`}>
                  <div className={`avatar ${message.role}`}>
                    {message.role === "assistant" ? <Sparkles size={15} /> : "Y"}
                  </div>
                  <div className="message-content">
                    <div className="message-author">{message.role === "assistant" ? "Assist" : "You"}</div>
                    {message.role === "assistant" ? (
                      <div className="markdown-body">
                        <ReactMarkdown remarkPlugins={[remarkGfm]}>{message.content}</ReactMarkdown>
                      </div>
                    ) : (
                      <p className="user-text">{message.content}</p>
                    )}
                  </div>
                </article>
              ))}
              {isSending && (
                <article className="message-row assistant">
                  <div className="avatar assistant"><Sparkles size={15} /></div>
                  <div className="message-content">
                    <div className="message-author">Assist</div>
                    <div className="thinking"><span /><span /><span /></div>
                  </div>
                </article>
              )}
              <div ref={bottomRef} />
            </div>
          )}
        </div>

        <div className="composer-wrap">
          {error && (
            <div className="error-banner" role="alert">
              <span>{error}</span>
              <button className="icon-button small" aria-label="Dismiss error" onClick={() => setError("")}><X size={15} /></button>
            </div>
          )}
          {isUploading && <div className="upload-progress"><LoaderCircle size={14} /> Processing file…</div>}
          <form className="composer" onSubmit={onSubmit}>
            <textarea
              ref={textareaRef}
              value={input}
              onChange={(event) => setInput(event.target.value)}
              onKeyDown={onInputKeyDown}
              placeholder="Ask me anything:"
              rows={1}
              aria-label="Message"
              disabled={isSending || isUploading}
            />
            <div className="composer-toolbar">
              <div className="composer-tools">
                <button
                  type="button"
                  className={`tool-button ${showAttachments ? "selected" : ""}`}
                  aria-label="Attach files"
                  title="Attach a PDF or CSV"
                  onClick={() => setShowAttachments((value) => !value)}
                >
                  <Paperclip size={16} />
                </button>
                {showAttachments && (
                  <div className="attachment-menu">
                    <button type="button" onClick={() => { pdfInputRef.current?.click(); setShowAttachments(false); }}>
                      <FileText size={15} /> Add PDF documents
                    </button>
                    <button type="button" onClick={() => { csvInputRef.current?.click(); setShowAttachments(false); }}>
                      <Table2 size={15} /> Analyze a CSV
                    </button>
                  </div>
                )}
                <span className="composer-hint">PDF · CSV</span>
              </div>
              <div className="composer-right">
                <span className="enter-hint">Enter to send · Shift + Enter for new line</span>
                <button
                  className="send-button"
                  type="submit"
                  aria-label="Send message"
                  disabled={!input.trim() || isSending || isUploading}
                >
                  {isSending ? <LoaderCircle size={17} className="spin" /> : <ArrowUp size={18} />}
                </button>
              </div>
            </div>
          </form>
          <p className="disclaimer">
            AI can make mistakes. Check important information. Your API keys stay on the server.
          </p>
        </div>
      </section>
    </main>
  );
}

export default App;
