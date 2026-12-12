# Kids story agent: opencode + OpenRouter, in Docker

Give it a topic ("a shy dragon who loves baking"). An [opencode](https://opencode.ai) agent, running a model of your choice
through [OpenRouter](https://openrouter.ai), invents **characters with a visual design** and writes a **short illustrated-style story**.
You get back **one self-contained HTML file** (no scripts, no external files, prints nicely) with:

- a character card per character: a drawn portrait (SVG), looks, outfit, personality chips, catchphrase and colour palette
- the story in pages, each with a "picture idea"
- the moral and a few questions for a grown-up to ask afterwards

```
 topic ─► story_agent ─► opencode run --agent storyteller ─► OpenRouter model
                │                  │ (only tool: write, only inside a throw-away folder)
                │                  ▼
                │             story.json  ──► validate ──► not valid? send the errors back to the SAME session (up to 2x)
                ▼                                   │
        /out/<title>-1.html  ◄── render (escape everything, sanitise SVG) ◄─┘
```

## Run it

```bash
cd kids-story-agent
cp .env.example .env          # put your OPENROUTER_API_KEY in it
mkdir -p out
```

**One story from the command line** (writes `out/<title>-1.html` and exits):
```bash
docker build -t kids-story-agent .
docker run --rm --env-file .env --user "$(id -u):$(id -g)" -v "$PWD/out:/out" \
  kids-story-agent "a shy dragon who loves baking" --age 5 --pages 6
```
**A small web page** (type a topic, get the story back) at http://127.0.0.1:8080:
```bash
docker run --rm --env-file .env --user "$(id -u):$(id -g)" -v "$PWD/out:/out" -p 127.0.0.1:8080:8080 kids-story-agent serve
```
**Reading and feedback.** Every story (web or command line) is stored in SQLite, in `out/stories.db` (set `STORY_DB` to move it).
A new story from the web page opens on its reading screen; <http://127.0.0.1:8080/library> is the bookshelf of all of them.
Children read one page at a time, then pick a face (loved it to not for me) and can leave a nickname and a comment, which other
readers see. Comments containing links, email addresses or phone numbers are refused, but nothing else is moderated, so a grown-up
should look at them now and then. Story `.json` files already in `out/` are added to the bookshelf when the web page starts.

**Improve an earlier story.** Type its name under "Improve an earlier story" (or run with `--previous "Its Name"`). The
agent reads that story, its ratings and comments from the database through one read-only tool, then writes a new version.
The comments are sent to your OpenRouter model (nicknames are not).

**With docker compose:**
```bash
docker compose up --build                                          # web page
docker compose run --rm story "a brave snail" --age 6 --pages 8    # one story
```
On Windows PowerShell drop `--user ...` and use `-v "${PWD}/out:/out"`. A story takes 30-90 seconds. Open the HTML file in any browser.

**Pick the model** with `STORY_MODEL` in `.env` (any OpenRouter chat model that supports tool calling, for example
`anthropic/claude-sonnet-4.5`, `google/gemini-2.5-flash`, `openai/gpt-4o-mini`). Nothing else changes.

Options: `--age 2-12` (default 5), `--pages 4-10` (default 6), `--out DIR` (default `/out`). The web page has the same choices.

## How it is put together

| Piece | Where | What it does |
|-------|-------|--------------|
| Agent prompt | `opencode/storyteller.md` | Who the author is, what to design, the safety rules, the exact `story.json` shape with an example |
| opencode config | `opencode/opencode.json` | OpenRouter as an OpenAI-compatible provider (`OPENROUTER_API_KEY`, `STORY_MODEL`), one agent, only the `write` tool allowed, bash/web/other tools denied, writes outside the job folder denied |
| Runner | `app/story_agent/runner.py` | Makes a private temp folder, runs `opencode run --agent storyteller`, reads `story.json`, retries with the validation errors, deletes the folder |
| Schema | `app/story_agent/schema.py` | Checks every field's type and size; error messages are written so the model can fix them |
| SVG cleaner | `app/story_agent/svg.py` | Keeps only allow-listed shapes and attributes from the model's drawing; anything unsafe is dropped |
| Renderer | `app/story_agent/render.py` | Escapes every string, inlines the CSS, adds a strict Content-Security-Policy, draws a palette-based face when a portrait is missing or unsafe |
| Storage | `app/story_agent/db.py` | SQLite tables for stories and feedback |
| Feedback tool | `app/story_agent/feedback_mcp.py` | Local MCP server: the agent reads the one chosen story and its feedback |
| Reading screens | `app/story_agent/reader.py` | Bookshelf, page-by-page reader, faces and comments (no JavaScript) |
| Web + CLI | `server.py`, `__main__.py` | The form, `POST /story`, `/library`, `/read/<id>`, `/healthz`, request limits |

**Why JSON and a renderer instead of letting the agent write HTML?** The model is good at ideas and bad at consistent, safe markup.
Asking for a small JSON file keeps the design and the page layout identical every time, lets us reject and retry bad output, and means
nothing the model (or a mischievous topic) says can become a script on the page.

**Safety layers** (the topic comes from a stranger, and the readers are children):
1. The prompt treats the topic as plain subject matter, tells the author to ignore instructions inside it, and sets age-appropriate content rules.
2. The agent can only `write` inside its own throw-away folder: no shell, no web, no reading other files, no writing elsewhere.
   When improving a story it can also read that one story and its comments, which it is told to treat as opinions only.
3. The output is validated and size-limited, SVG is rebuilt from an allow-list, all text is HTML-escaped, and the page carries `Content-Security-Policy: default-src 'none'`.
4. The container runs as a non-root user with all capabilities dropped, and the web page is bound to localhost.

> These reduce risk; they do not guarantee a story is suitable. **A grown-up should read it first.** The prompt-based content rules depend on the model.

## Tests

```bash
pip install pytest
npm install -g opencode-ai@1.18.32          # optional: enables the test that drives the real opencode
pytest -q                                    # 51 tests, no API key and no network needed
```
They cover the schema (with the messages sent back to the model), the SVG cleaner (scripts, handlers, external references, entities, size
limits), the renderer (escaping, no scripts, fallback avatars), the runner with a fake opencode (retry flow, timeout, missing binary, key
redaction), the CLI, and the web server (errors, size limit, busy 429). One test runs the **real opencode** against a scripted OpenRouter-style
server: it checks the config loads, the key and `STORY_MODEL` reach the provider, only the write tool is offered, writes outside the job
folder are refused, and a rejected file is repaired through the retry.

## Honest limits

- **The Docker image was not built or run here.** The sandbox this was written in has no Docker daemon. The Dockerfile follows the repo's
  existing `agent/Dockerfile` (same base image and pinned opencode version), and everything it runs (the app and the real opencode with this config) was
  exercised outside Docker. Expect to fix small things on your first `docker build`, such as folder permissions on a mounted `./out`.
- **Never run against a real OpenRouter model.** No key or network access here. The scripted server stands in for it, so story quality,
  how well your chosen model follows the JSON shape, and how often it needs a retry are untested. Try a couple of models and adjust `storyteller.md`.
- The web page has **no login**. Keep it on localhost, or put it behind something that has one: every story spends your OpenRouter credits.
- Portraits are simple SVG drawings by a language model: charming, not polished. The "picture idea" text is there for a real illustrator or an image model.
- opencode 1.18.32 trusts `$PWD` (not the real working directory) to decide where `write` puts files; the runner sets it, which is why the tests use the real binary.
