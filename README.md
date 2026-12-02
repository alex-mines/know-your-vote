# Know Your Vote CO

Web app with AI agents that helps Colorado voters understand their personal ballot for the 2026 midterm. Built for CSCI 498E/598E P4 (group full-stack agent project, Colorado School of Mines, Fall 2026).

Status on `main` as of 2026-12-01:

| Part | Status |
|---|---|
| Welcome Survey and User Profile Page | Built. [SPEC.md](SPEC.md) covers how they work and how to run and test them. |
| Research agent and chat | Backend built: `GET /research/{contest_id}`, `POST /chat` with web search, and a prebuild script. The Ballot View calls `GET /research` for its "Researched" badge. The chat panel component (`ChatPanel.tsx`) is built, but no page shows it until the Detail View exists. See [RESEARCH_SPEC.md](RESEARCH_SPEC.md). |
| Evaluation | 30-question set, runner and judge built in `backend/eval/`. Full run results in [EVAL.md](EVAL.md). No GitHub Actions workflow yet. |
| Ballot View | Built: contest file, county clerk table, resolver, saved list and the `/ballot` page. Opening an item shows a 404 until the Detail View exists, and county links are only partly checked. See [BALLOTVIEW_SPEC.md](BALLOTVIEW_SPEC.md). |
| Comparison agent and Detail View | Not on `main`. |
| Dashboard and PDF export | Built: `/dashboard` lists the saved contests with their official text, the alignment summary and "Redo survey". "Export PDF" prints the page through the browser. See [BALLOTVIEW_SPEC.md](BALLOTVIEW_SPEC.md) section 8.10. |

To run and test what is built, see [SPEC.md](SPEC.md) section 18. See [outline.md](outline.md) for the full project plan.

## Project plan

1. **Welcome survey.** The user enters their address (used once to resolve districts, then discarded), rates a fixed set of statements for stance, and can rank the topics by importance. A helper agent explains statements without suggesting answers. The survey ends with an alignment summary the user confirms or edits.
2. **Ballot overview.** The user's federal and statewide contests, one neutral item per contest. The user saves items to their list.
3. **Detail view.** A research agent's neutral, sourced summary (candidate positions, or measure details with supporters and opponents) plus a comparison agent's issue-by-issue alignment with the user's profile. The research agent never sees the profile. Sources must span the political spectrum (rated via a static domain table of AllSides Media Bias Ratings, CC BY-NC 4.0). No endorsements.
4. **Chatbot.** Plain-English answers about a contest, with sources, on that contest's detail view.
5. **Dashboard.** Saved selections, alignment summary, and PDF export to use while filling out the mail ballot.

Stack: FastAPI backend, React/Next.js frontend, Claude via the Anthropic API. The profile is stored only in the browser (`localStorage`); the server keeps no user data.

Scope: federal and statewide contests for v1; county and local races are a reach goal. The Nov 3, 2026 election precedes the presentation, so the final demo runs on archived 2026 data.

## Course requirements (P4, 30% of final grade)

- **Real product for a real user** outside the class, with at least one user conversation before the proposal.
- **Measured claim** backed by a small evaluation that runs in GitHub Actions. Ours: the research agent's claims are supported by their cited passages more often than a no-retrieval baseline (citation faithfulness). Any multi-agent design must also beat a single agent.
- **Cost report:** cost per task and at 10,000 requests/day.
- **Threat model:** which of the lethal trifecta (private data, untrusted external content, outbound actions) the system has, and mitigations.
- **Public GitHub repo** with `README.md`, `DECISIONS.md`, `EVAL.md`, and a recorded demo.
- **Team:** 3-4 students; each member owns one named part, visible in the commit history.
- **Live presentation** Thu Dec 3 or Tue Dec 8, each member presenting their own part, plus an AI-assisted repo review.

## Deadlines

| Date | Deliverable |
|---|---|
| Fri Oct 23, 11:59 pm | Join a team on Canvas |
| Fri Nov 6, 11:59 pm | Proposal PDF (max 5 pages): user and problem, five real examples, what we build (and why an agent, if any), ownership, plan |
| Thu Dec 3 / Tue Dec 8 | Live presentation |

Canvas is the system of record for deadlines.

## Team and ownership

| Part | Owner |
|---|---|
| Welcome Survey / User Profile Page | Aaron |
| Research Agent / Chatbot | Chris |
| Ballot View, Dashboard and PDF export | Alex |
| Comparison Agent and Candidate/Prop Detail View | Varsha |
