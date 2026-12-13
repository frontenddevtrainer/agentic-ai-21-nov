# Requirement-to-code agent: tasks

Implements [technical-spec.md](technical-spec.md). Do the milestones in order; each ends with something you can run.

## M0: Prove the risky parts
- [ ] **T01 Check the coder's sandbox.** With real opencode and a scripted model, try to read, search, write and edit outside
  the job folder, including through symlinks. *Done when:* every attempt is refused, and the offered tools match the spec.
  Covers NFR-2. *Depends on:* nothing.
- [ ] **T02 Verifier container.** `verifier/` and the request/report protocol. *Done when:* a passing project passes, and
  hostile tests cannot reach the network, a secret or the database, or outlast the limits. Covers NFR-1. *Depends on:* nothing.

## M1: Requirement to requirements document
- [ ] **T03 Project skeleton.** Folders, Dockerfile, Compose (localhost only), `.env.example`, pytest setup. Covers NFR-5, NFR-6, NFR-7. *Depends on:* T01, T02.
- [ ] **T04 Database.** Tables and functions for runs, versions, tasks, feedback. *Done when:* versions are never overwritten. Covers FR-11. *Depends on:* T03.
- [ ] **T05 Runner.** Adapt `runner.py`: job folder, one agent per stage, retry with errors, time and call limits, key redaction. Covers NFR-3. *Depends on:* T03.
- [ ] **T06 Analyst stage.** Prompt, schema, Markdown and HTML rendering, CLI command. *Done when:* a requirement produces a valid stored document. Covers FR-1, FR-2. *Depends on:* T04, T05.

## M2: Approvals, spec and tasks
- [ ] **T07 Run state machine.** Approve, regenerate, stale later documents. Covers FR-3, FR-6. *Depends on:* T06.
- [ ] **T08 Architect stage.** Prompt, schema, rendering. Covers FR-4. *Depends on:* T07.
- [ ] **T09 Planner stage.** Prompt, schema, coverage and dependency checks. Covers FR-5, FR-7. *Depends on:* T08.
- [ ] **T10 Web page.** Form, run page, answers and approval buttons, origin check, escaping. Covers FR-1, FR-3. *Depends on:* T07.

## M3: Code
- [ ] **T11 Coder agent.** Prompt and config, file checks. *Depends on:* T01, T09.
- [ ] **T12 Task loop.** Implement, verify, retry, snapshot, stop on the third failure. Covers FR-8, FR-9. *Depends on:* T02, T11.
- [ ] **T13 Progress, stop and resume.** Background worker, status page. Covers FR-13, FR-14. *Depends on:* T10, T12.
- [ ] **T14 Download.** Zip with code, documents and test report. Covers FR-12. *Depends on:* T12.

## M4: Feedback and release
- [ ] **T15 Feedback.** Comment form, read-only MCP tool, regenerate from comments, retry if the tool was not called. Covers FR-10, NFR-4. *Depends on:* T10, T12.
- [ ] **T16 Acceptance run.** The four criteria in requirements section 7, with a real model. Record model calls and cost per run. *Depends on:* T13, T14, T15.
- [ ] **T17 README.** Setup, safety limits, what has not been tested. *Depends on:* T16.

## Before starting
Answer the open questions in [requirements.md](requirements.md#9-open-questions). Questions 1 and 3 can change T02, T11 and T12.
