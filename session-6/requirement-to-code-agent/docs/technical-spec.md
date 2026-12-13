# Requirement-to-code agent: technical spec

Status: draft for review. Implements [requirements.md](requirements.md).

## 1. What is reused from the kids story agent
| Story agent | Here |
|-------------|------|
| `opencode run` in a throw-away folder | Same, one agent per stage |
| `schema.py`: validate, send errors back with `--continue` | Same for the three documents; test output plays that role for code |
| `render.py`: the model writes JSON, the app renders it | Same: documents are stored as JSON and rendered to HTML and Markdown |
| `db.py`: SQLite | Extended with runs, versions and tasks |
| `feedback_mcp.py`: read-only tool for one chosen record | Same pattern for reviewer comments |
| Docker, non-root, localhost only | Same, plus a separate container that runs tests |

Copy the code and adapt it. Do not build a shared library until both agents have settled.

## 2. Architecture
```
 browser / CLI
      |
   app container  (has the API key, the database, network)
      |  orchestrator -> opencode (agents: analyst, architect, planner, coder) -> OpenRouter
      |                      | MCP: read_feedback (read-only, this run only)
      |  SQLite /data/r2c.db
      |
   shared volume /work/<job>   (project files only)
      |
   verifier container  (network_mode: none, no secrets, no database, read-only root)
         runs pytest on a copy of the job, writes report.json
```

The verifier is separate because a test is arbitrary code written by a model. Running it in the app container, even with a
cleaned environment, would leave it the same user as the process that holds the key (NFR-1).

## 3. Agents
| Agent | Input | Output file | opencode tools |
|-------|-------|-------------|----------------|
| `analyst` | requirement, answers | `requirements.json` | write |
| `architect` | approved requirements | `spec.json` | write |
| `planner` | requirements, spec | `tasks.json` | write |
| `coder` | one task, spec, the project files | files in `project/` | read, glob, grep, write, edit |

All agents: no bash, webfetch, task or skill; `external_directory: deny`; project config, sharing and updates disabled.
The feedback tool is added only when the run has comments.

Notes from opencode 1.18.32, seen in the story agent:
- `write` and `edit` share one permission: `edit` is still offered with `"edit": false`.
- `skill` is offered unless it is switched off.
- `$PWD`, not the working directory, decides where files are written.
- A local MCP server's tools are named `<server>_<tool>`.

## 4. Data model (SQLite)
```
runs     (id, title, requirement, status, stage, model_calls, created_at)
versions (id, run_id, kind: requirements|spec|tasks|code, number, content_json, approved_at, created_at)
tasks    (id, run_id, tasks_version_id, key, position, status: pending|running|passed|failed, attempts, report)
feedback (id, version_id, rating, comment, created_at)
```
Code versions store a manifest; the files are kept as a zip in `/data/snapshots/<version id>.zip`. Versions are never
updated in place (FR-11).

## 5. Run states
```
draft -> requirements_review -> spec_review -> tasks_review -> implementing -> code_review -> done
                                                                    |
                                                     failed / stopped (resumable)
```
Approving a version moves the run forward. Regenerating an earlier document marks the later ones stale.
One worker thread runs one job at a time; the web page polls the run's status with a plain page refresh.

## 6. Document schemas
```json
{"title": "", "goal": "",
 "requirements": [{"id": "R1", "text": "", "acceptance": [""]}],
 "out_of_scope": [""], "assumptions": [""], "open_questions": [""]}
```
```json
{"overview": "", "files": [{"path": "", "purpose": ""}],
 "interfaces": [{"name": "", "signature": "", "behaviour": ""}],
 "data": "", "errors": "", "testing": ""}
```
```json
{"tasks": [{"key": "T1", "title": "", "description": "", "covers": ["R1"], "depends_on": [],
            "files": [""], "tests": [""]}]}
```
The app checks types and size limits, unique ids, that `covers` and `depends_on` refer to real ids, no dependency cycles,
and full requirement coverage (FR-7). Errors are worded so the model can fix them.

## 7. Implementing a task
1. Copy the last passing project into a new job folder.
2. Run `coder` with the task, its requirements and the spec.
3. Check the files: relative paths only, no symlinks, allowed extensions, at most 200 files and 2 MB.
4. Ask the verifier to run all tests.
5. Pass: save a snapshot and mark the task passed. Fail: send the trimmed test output back with `--continue`.
6. After 3 failed attempts, stop the run and show the report.

**Verifier protocol.** The app writes the files to `/work/<job>/project` and then creates `request`. The verifier copies the
project to a `tmpfs`, runs `pytest -q` with a time, memory and process limit, and writes `report.json`
(`passed`, `tests_run`, `output` capped at 8 KB). Zero tests run counts as a failure. The app treats the report as
untrusted text.

Limit: the code under test can falsify its own report (for example by replacing pytest internals). "Tests pass" is
therefore evidence, not proof, and a person still reviews the code.

## 8. Web and command line
| Route | Purpose |
|-------|---------|
| `GET /` | New requirement form and list of runs |
| `POST /runs` | Create a run |
| `GET /runs/<id>` | Current stage, documents, tasks, progress |
| `POST /runs/<id>/approve`, `/regenerate`, `/stop`, `/resume` | Move the run |
| `POST /versions/<id>/feedback` | Comment and rating |
| `GET /runs/<id>/download` | Zip of project, documents and test report |

CLI: `python -m r2c "<requirement>" [--auto-approve]`, `serve`, `resume <id>`. `--auto-approve` is for testing and demos.

State-changing requests check the `Origin` header, so another web page cannot approve or start runs. All model and user
text is HTML-escaped, and pages carry a strict Content-Security-Policy.

## 9. Configuration
`OPENROUTER_API_KEY`, `R2C_MODEL`, `R2C_MAX_CALLS_PER_RUN` (default 40), `R2C_TASK_TIMEOUT` (seconds), `R2C_MAX_TASKS`
(default 12). A call limit counts `opencode run` invocations; one invocation can make several model requests, so also set
a spending limit on the OpenRouter key.

## 10. Layout
```
requirement-to-code-agent/
  app/r2c/        orchestrator, runner, schemas/, db, feedback_mcp, verifier_client, render, server, __main__
  opencode/       opencode.json, analyst.md, architect.md, planner.md, coder.md
  verifier/       Dockerfile, verify.py
  tests/          unit tests, fake opencode, scripted model server
  docker-compose.yml, Dockerfile, .env.example, README.md
```

## 11. Testing
Unit tests for schemas, state changes, path checks and rendering. Pipeline tests with a fake `opencode`. One offline test
with the real opencode against a scripted model server. Security tests that run hostile generated code in the verifier.
