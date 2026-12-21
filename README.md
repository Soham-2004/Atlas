# Atlas

A security review needs two more days. Does the release have to move too?

I built Atlas to make that decision easier to check. It follows the dependencies in a project plan and shows which dates would move. You can edit the proposal, approve it or keep the current plan. Every approved change gets a new version.

![Nova Launch showing the security review moving from September 13 to 15 and the release moving from September 19 to 21](docs/screenshots/review.png)

## Try it locally

You'll need Python 3.11+, uv, Node 22.13+, npm and Make. Run these commands from the project root in a macOS or Linux terminal.

```sh
uv sync --locked --extra dev
npm ci --prefix web
make live-demo
```

Open [localhost:3000](http://localhost:3000) or the address printed by the web server. The Python service listens on port 8765. The demo uses sample projects and scripted model replies, so it runs without an API key.

## Review a change

Open **Change review** and look at the two blue dates on the work items. Security and release move together. The migration guide has no deadline, so it only appears in **Work plan**.

Try changing the proposed release to September 23. **Check date** runs the date rules and redraws the schedule. Until you click **Approve new plan**, version 6 still stands. After approval, open **Versions** to see who approved the revision and what triggered it.

![Version history for Nova Launch](docs/screenshots/versions.png)

[Work plan](docs/screenshots/plan.png) · [Dependencies](docs/screenshots/dependencies.png) · [Evidence log](docs/screenshots/evidence.png) · [Phone layout](docs/screenshots/mobile.png)

## Run the planning graph

**Live graph** starts a separate planning exercise. Pick an assignment and click **Run graph**. The Python service runs the planning steps, saves a checkpoint in SQLite and waits for a decision. Refresh the page at that point. The same draft should still be there.

An edited deadline goes back through the critic. Approval resumes the run and commits the plan. Rejection ends the run without writing a version.

![A paused planning run with the proposed work, reviewer controls and execution trace](docs/screenshots/graph.png)

## Tools used

| Feature | Tools | Source |
| --- | --- | --- |
| Planning and checkpoints | Python, LangGraph, SQLite | [Planning service](src/agentic_project_manager/bridge/service.py) |
| Plan validation | Pydantic | [Planning](src/agentic_project_manager/planning/) |
| Schedule and review screens | React, TypeScript, vinext | [Web app](web/app/page.tsx) |
| Project history | Drizzle ORM, Cloudflare D1 | [Review API](web/app/api/control-room/route.ts) |
| Follow-up messages | Python, SQLite | [Slack sandbox](src/agentic_project_manager/communication/sandbox.py) |

## What the demo tests

The web review uses a local D1 database. It runs its own date and approval rules. The Python graph has its own SQLite history. Approving a change in one won't change the other.

The [evaluation](docs/screenshots/evaluation.png) replays 30 scripted episodes with 300 messages and 60 changes. I use it to check routing, approval rules and how the metrics are calculated. Those scores can't tell you how well a live model would plan a new project.

```sh
uv run --extra dev python -m pytest -q
npm --prefix web run lint
npm --prefix web test
```

The Slack sandbox writes to a local database. No messages leave the machine. The demo assumes a single trusted user and has no role enforcement. Keep it on localhost. See [known limitations](docs/known-failures.md).

## Background

I built Atlas for an IBM challenge and used Codex for implementation. This version includes the redesigned review interface and the original planning and evaluation code.
