# Requirement-to-code agent: requirements

Status: draft for review

## 1. Purpose
A user describes what they want in plain language. The agent turns it into a requirements document, a technical spec and a
task list, waits for a person to approve each one, then writes and tests the code. It reuses the design of the kids story
agent (`../../kids-story-agent`): an opencode agent with a model from OpenRouter, run in Docker, whose output is checked by
the application and sent back for correction when it fails.

## 2. Users
| Role | Wants to |
|------|----------|
| Requester | Describe a need, answer questions, approve documents, download working code |
| Reviewer | Comment on any document or the code, and have the next version address the comments |
| Operator | Run it on Docker Desktop, choose the model, control cost |

In version 1 one person may hold all three roles.

## 3. Flow
```
requirement -> [requirements] -> approve -> [technical spec] -> approve -> [tasks] -> approve -> [code, task by task] -> review
                    ^                              ^                          ^                                          |
                    +------------------------------+--------- reviewer feedback ------------------------------------------+
```

## 4. Scope
**In (version 1):** new, small Python projects (command-line tools and libraries, standard library plus pytest), one user,
web page and command line, running locally.

**Out (version 1):** changing existing repositories, other languages, third-party packages, deploying the generated code,
git push or pull requests, user accounts.

## 5. Functional requirements
| ID | Requirement |
|----|-------------|
| FR-1 | Accept a requirement of 20 to 8,000 characters, by web form or command line. |
| FR-2 | Produce requirements: goal, numbered requirements with acceptance criteria, out of scope, assumptions, open questions. |
| FR-3 | Let the user answer open questions and regenerate before approving. |
| FR-4 | Produce a technical spec: components, files, interfaces, data, error handling, test approach. |
| FR-5 | Produce ordered tasks, each with the files it touches, what it depends on, the requirements it covers and how it is verified. |
| FR-6 | Do not start a stage until the previous document is approved. |
| FR-7 | Every requirement is covered by at least one task, and every task names at least one requirement. |
| FR-8 | Implement tasks in order, with tests. A task is done only when the tests pass when run by the application, not when the model says so. |
| FR-9 | Send test failures back to the same session, up to 3 attempts per task, then stop and show the failure. |
| FR-10 | Accept comments and a rating on any document or code version. The next version reads them through a read-only tool. |
| FR-11 | Keep every version of every document and code snapshot. |
| FR-12 | Let the user download the finished project as a zip, with the three documents and a test report. |
| FR-13 | Show progress per stage and per task, and let the user stop a run. |
| FR-14 | Resume an interrupted run from the last completed step. |

## 6. Non-functional requirements
| ID | Requirement |
|----|-------------|
| NFR-1 | Generated code never runs where the API key, the database or the network is reachable. |
| NFR-2 | The agent has no shell and no web access, and can read and write only inside its job folder. |
| NFR-3 | Each run has a limit on model calls and on time; reaching either stops the run with a clear message. |
| NFR-4 | Requirement text and reviewer comments are treated as data; they cannot change the agent's tools or permissions. |
| NFR-5 | The web page listens on localhost only. |
| NFR-6 | The test suite runs without an API key or network. |
| NFR-7 | The model is changed by one environment variable. |

## 7. Acceptance criteria for version 1
1. "A command-line tool that counts words in a text file and prints the 10 most common" goes from requirement to a
   downloaded project whose tests pass, with only the three approvals as manual steps.
2. A reviewer comment such as "ignore capital letters" leads to a new code version that does so, with a test for it.
3. A generated test that tries to read the API key or open a network connection fails to do either.
4. Stopping the container during implementation and restarting it resumes at the unfinished task.

## 8. Risks
| Risk | Response |
|------|----------|
| The model writes weak tests that pass for wrong code | Tasks carry acceptance criteria; the reviewer sees the tests; FR-10 |
| Harmful or careless generated code | NFR-1 and NFR-2; the output is labelled as needing review |
| Cost grows with retries | NFR-3; show the call count per run |
| Requirement text is sent to a third-party model | State it on the form; do not submit confidential material |

## 9. Open questions
1. Is Python-only acceptable for version 1, or is another language needed first?
2. Who approves: the requester, or a separate reviewer?
3. Must it work on an existing repository soon? That changes the design of the workspace and the security model.
4. What spending limit per run is acceptable?
5. May requirement text go to OpenRouter, given your organisation's data rules?
