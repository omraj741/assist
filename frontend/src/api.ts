export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

export type CsvPreview = {
  name: string;
  rows: number;
  columns: string[];
  preview: Record<string, string>[];
  missing_values: Record<string, number>;
  numeric_stats: Record<string, Record<string, string>>;
};

const apiBaseUrl = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/$/, "");

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${apiBaseUrl}${path}`, init);
  } catch {
    throw new Error("Cannot reach the assistant API. Check that the backend is running.");
  }

  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as
      | { detail?: string }
      | null;
    throw new Error(body?.detail ?? `Request failed (${response.status}).`);
  }

  return (await response.json()) as T;
}

export function checkHealth(): Promise<{ status: string }> {
  return request("/api/health");
}

export function sendMessage(
  sessionId: string,
  messages: ChatMessage[],
  location: GeolocationCoordinates | null,
): Promise<{ answer: string }> {
  return request(`/api/sessions/${sessionId}/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      messages,
      location: location
        ? { latitude: location.latitude, longitude: location.longitude }
        : null,
    }),
  });
}

export function uploadPdfs(
  sessionId: string,
  files: File[],
): Promise<{ files: string[] }> {
  const body = new FormData();
  files.forEach((file) => body.append("files", file));
  return request(`/api/sessions/${sessionId}/documents`, {
    method: "POST",
    body,
  });
}

export function uploadCsv(sessionId: string, file: File): Promise<CsvPreview> {
  const body = new FormData();
  body.append("file", file);
  return request(`/api/sessions/${sessionId}/csv`, {
    method: "POST",
    body,
  });
}

export function clearDocuments(sessionId: string): Promise<{ status: string }> {
  return request(`/api/sessions/${sessionId}/documents`, { method: "DELETE" });
}

export function clearCsv(sessionId: string): Promise<{ status: string }> {
  return request(`/api/sessions/${sessionId}/csv`, { method: "DELETE" });
}

export function clearSession(sessionId: string): Promise<{ status: string }> {
  return request(`/api/sessions/${sessionId}`, { method: "DELETE" });
}

export function getSession(
  sessionId: string,
): Promise<{ documents: string[]; csv: CsvPreview | null }> {
  return request(`/api/sessions/${sessionId}`);
}
