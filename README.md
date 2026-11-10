# Know Your Vote CO

Web app with AI agents that helps Colorado voters understand their personal ballot for the 2026 midterm. Built for CSCI 498E/598E P4 (group full-stack agent project, Colorado School of Mines, Fall 2026).

Status: the Welcome Survey and User Profile Page are built. See [SPEC.md](SPEC.md) for how they work and how to run and test them. See [outline.md](outline.md) for the full project plan.

## Project plan

1. **Welcome survey.** A conversational agent builds a structured profile: address (used once to resolve districts, then discarded) and a political-compass-style profile with issue priorities.
2. **Ballot overview.** The user's federal and statewide contests, one neutral card per item.
3. **Detail view.** Candidates with sourced position summaries, campaign links and recent news; for ballot measures, plain-language summary, arguments for and against, and resources.
4. **Chat about this.** A research agent answers questions such as "which candidate best fits my profile?" with inline citations. Sources must span the political spectrum (rated via a static AllSides/Media Bias Fact Check domain table). Answers give issue-by-issue alignment, not an endorsement.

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

TBD.
