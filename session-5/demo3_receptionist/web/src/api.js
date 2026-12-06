// Thin client for the FastAPI layer. All calls go through /api (Vite proxy in dev, nginx in Docker).
const BASE = "/api";

async function request(path, { token, method = "GET", body } = {}) {
  const res = await fetch(BASE + path, {
    method,
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {}
    const err = new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    err.status = res.status;
    throw err;
  }
  return res.status === 204 ? null : res.json();
}

export const getPersonas = () => request("/personas");
export const signIn = (user) => request("/token", { method: "POST", body: { user } });
export const sendChat = (token, message, sessionId) =>
  request("/chat", { token, method: "POST", body: { message, session_id: sessionId ?? null } });
export const endChat = (token, sessionId) => request(`/chat/${sessionId}`, { token, method: "DELETE" });
