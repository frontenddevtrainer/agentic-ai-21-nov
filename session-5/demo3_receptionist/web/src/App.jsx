import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import { endChat, getPersonas, sendChat, signIn } from "./api.js";

const EXAMPLES = {
  kiosk: [
    "Hi, I'm Jordan Lee - I'm here to see Sam.",
    "Where does Elena from HR sit?",
    "Is the Delta boardroom free this afternoon?",
    "Please book Aurora for me at 3pm.",
  ],
  dana: [
    "Book Aurora tomorrow from 14:00 to 15:00 for 'Roadmap follow-up'.",
    "Do I have any packages or visitors today?",
    "The projector in Boreal is broken - please report it.",
    "What is Priya's mobile number?",
  ],
  riley: [
    "Who is expected today and who has already checked in?",
    "A DHL package just arrived for Sam - log it and let him know.",
    "Show me all open tickets and mark the cold-room one resolved.",
    "Register Alex Kim from Initech to see Marcus at 16:00.",
  ],
};

const nf = new Intl.NumberFormat();
function money(c) {
  if (c == null) return "cost n/a";
  return "$" + (c < 0.01 ? c.toFixed(4) : c.toFixed(3));
}

function UsageLine({ usage }) {
  if (!usage) return null;
  return (
    <div className="usage" title="Summed over the lead and every specialist that ran">
      {nf.format(usage.total_tokens)} tokens ({nf.format(usage.input_tokens)} in / {nf.format(usage.output_tokens)} out) · {money(usage.cost)}
    </div>
  );
}

function Steps({ steps }) {
  if (!steps?.length) return null;
  return (
    <details className="steps">
      <summary>Behind the scenes ({steps.length} tool calls)</summary>
      {steps.map((s, i) => (
        <div key={i} className="step">
          <strong>{s.agent}</strong> called <code>{s.tool}</code>{" "}
          <span className={s.denied ? "denied" : "ok"}>{s.denied ? "denied" : "ok"}</span>
          {Object.keys(s.args || {}).length > 0 && <pre>{JSON.stringify(s.args, null, 2)}</pre>}
          {s.result && <small>{s.result}</small>}
        </div>
      ))}
    </details>
  );
}

export default function App() {
  const [personas, setPersonas] = useState([]);
  const [user, setUser] = useState(null);
  const [auth, setAuth] = useState(null); // {access_token, role, user}
  const [messages, setMessages] = useState([]);
  const [sessionId, setSessionId] = useState(null);
  const [sessionUsage, setSessionUsage] = useState(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const bottom = useRef(null);

  useEffect(() => {
    getPersonas()
      .then((p) => {
        setPersonas(p);
        if (p.length) setUser(p[0].user);
      })
      .catch((e) => setError(`Cannot reach the API: ${e.message}`));
  }, []);

  // Sign in whenever the persona changes, and start a fresh conversation.
  useEffect(() => {
    if (!user) return;
    let live = true;
    setAuth(null);
    setMessages([]);
    setSessionId(null);
    setSessionUsage(null);
    signIn(user)
      .then((a) => live && setAuth(a))
      .catch((e) => live && setError(e.message));
    return () => {
      live = false;
    };
  }, [user]);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function send(text) {
    const message = text.trim();
    if (!message || busy || !auth) return;
    setInput("");
    setError(null);
    setBusy(true);
    setMessages((m) => [...m, { role: "user", content: message }]);
    try {
      const r = await sendChat(auth.access_token, message, sessionId);
      setSessionId(r.session_id);
      setSessionUsage(r.session_usage);
      setMessages((m) => [...m, { role: "assistant", content: r.answer, steps: r.steps, usage: r.usage }]);
    } catch (e) {
      setError(`Sorry, something went wrong: ${e.message}`);
      setMessages((m) => m.slice(0, -1));
      setInput(message);
    } finally {
      setBusy(false);
    }
  }

  function reset() {
    if (sessionId && auth) endChat(auth.access_token, sessionId).catch(() => {});
    setMessages([]);
    setSessionId(null);
    setSessionUsage(null);
    setError(null);
  }

  const current = personas.find((p) => p.user === user);

  return (
    <div className="layout">
      <aside>
        <h1>🛎️ Helio front desk</h1>
        <label htmlFor="persona">Sign in as</label>
        <select id="persona" value={user ?? ""} onChange={(e) => setUser(e.target.value)} disabled={busy}>
          {personas.map((p) => (
            <option key={p.user} value={p.user}>
              {p.label}
            </option>
          ))}
        </select>
        {current && (
          <p className="role">
            Role: <strong>{current.role}</strong>
          </p>
        )}
        <h2>Try one</h2>
        {(EXAMPLES[user] || []).map((ex) => (
          <button key={ex} className="example" onClick={() => send(ex)} disabled={busy || !auth}>
            {ex}
          </button>
        ))}
        {sessionUsage && (
          <div className="session-usage">
            <h2>This conversation</h2>
            <div className="total">{money(sessionUsage.cost)}</div>
            <div>
              {nf.format(sessionUsage.total_tokens)} tokens
              <br />
              {nf.format(sessionUsage.input_tokens)} in / {nf.format(sessionUsage.output_tokens)} out
            </div>
          </div>
        )}
        <button className="ghost" onClick={reset} disabled={busy}>
          New conversation
        </button>
      </aside>

      <main>
        <div className="messages">
          {messages.length === 0 && <p className="empty">How can we help?</p>}
          {messages.map((m, i) => (
            <div key={i} className={`msg ${m.role}`}>
              <div className="bubble">
                {m.role === "assistant" ? <ReactMarkdown>{m.content}</ReactMarkdown> : m.content}
              </div>
              {m.role === "assistant" && <UsageLine usage={m.usage} />}
              {m.role === "assistant" && <Steps steps={m.steps} />}
            </div>
          ))}
          {busy && (
            <div className="msg assistant">
              <div className="bubble typing">The front desk team is on it…</div>
            </div>
          )}
          <div ref={bottom} />
        </div>
        {error && <div className="error">{error}</div>}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="How can we help?"
            disabled={busy || !auth}
            autoFocus
          />
          <button type="submit" disabled={busy || !auth || !input.trim()}>
            Send
          </button>
        </form>
      </main>
    </div>
  );
}
