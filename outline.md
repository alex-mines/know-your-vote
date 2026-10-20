# Know Your Vote CO - P4 Outline

Status: draft v0.2. Decisions from the clarification round are folded in; remaining **[OPEN]** items are listed under "Open questions".

## 1. Summary

Web app that helps Colorado voters understand their personal ballot for the 2026 midterm. Three stages:

1. **Welcome survey** - conversational agent builds a structured user profile (location + political leanings).
2. **Ballot overview** - the user's specific ballot, one card per contest/measure.
3. **Detail view** - candidate/measure breakdown, sources, and a "chat about this" research agent that answers with two-sided citations.

## 2. P4 requirements mapping

| P4 requirement | Plan |
|---|---|
| Real user | **[OPEN]** not chosen yet. Candidate personas: first-time CO voter, busy voter who skips down-ballot items, out-of-state transplant. Must interview one before Nov 6 |
| Agent at core (optional) | Survey agent (structured extraction) + research agent (tool use, retrieval, citation). Contest summaries are a fixed workflow. Proposal must justify why each agent needs to be one |
| Measured claim | **Citation faithfulness**: the research agent's claims are supported by the cited passage more often than a no-retrieval single-shot LLM baseline. Runs in GitHub Actions (section 7) |
| Cost | Report cost per session and at 10,000 requests/day |
| Threat model | Trifecta check, see section 8 |
| Repo | README.md, DECISIONS.md, EVAL.md, recorded demo |
| Ownership | One named part per member, e.g. survey agent, ballot data pipeline, research agent, frontend/eval. **[OPEN]** no team yet (join on Canvas by Fri Oct 23) |

## 3. User flow

```
/welcome (survey chat) -> /ballot (overview list) -> /ballot/:contestId (detail) -> chat panel
```

### 3.1 Page 1 - Welcome survey
- Conversational agent, one question at a time, adaptive follow-ups.
- Collects:
  - **Location**: full street address, used once to resolve districts (see 3.2).
  - **Political profile**: multi-axis, political-compass style (economic, social, plus issue salience: housing, water, energy, education, abortion, guns, taxes, etc.).
- Output: structured JSON profile (section 5), shown to the user for review/edit before saving to the browser.
- Ends with "Show my ballot".

### 3.2 Page 2 - Ballot overview
- User's address is resolved once by the backend to a district set (federal, state), then to the contest list. The raw address is discarded after lookup; only district IDs are kept in the profile.
- Show only overview per item: office/measure title, level (federal/state), one-line description. Candidate names as chips for offices.
- Grouped by level; each card clickable.
- No profile-based recommendations here (keeps overview neutral).

### 3.3 Page 3 - Detail view
- **Candidate contests**: per candidate - party, short bio, summary of positions (sourced), link to campaign website, recent news (3-5 articles with outlet + lean label).
- **Ballot measures**: plain-language summary, "if yes / if no" effect, fiscal impact, best arguments for and against (equal weight), supporters/opponents, links to full text and more resources.
- **"Chat about this"** button opens the research agent scoped to this contest.

### 3.4 Chat / research agent
- Example prompts: "Which candidate best fits my profile?", "What does Prop X do to my property taxes?"
- Agent loop: plan -> search/fetch -> read -> synthesize -> cite.
- Every claim carries an inline citation; sources panel shows title, outlet, URL, lean label, and the quoted passage.
- **Balance rule**: sources must span the spectrum (at least one left-leaning and one right-leaning or center source for contested claims); the agent says so when it can't find balance. Unrated domains don't count toward balance.
- **Recommendation policy (decided)**: "best fit" questions return issue-by-issue alignment against the profile, each row cited, with stated uncertainty and no single winner. The app does not endorse.

### 3.5 Scope
- **v1**: federal and statewide contests (US Senate, US House, governor and other statewide offices, statewide ballot measures).
- **Reach goal**: state legislature, judicial retention, then county/local races and measures. Until then, the ballot page links to the county clerk's sample ballot for local items.
- **Timeline decision**: the Nov 3, 2026 midterm precedes the Dec 3/8 presentations, so the final deliverable is a demo on the real 2026 ballot (post-election archive). Real-user use before Nov 3 is only possible if a minimal version ships early.

## 4. Data sources

| Need | Candidate source | Notes |
|---|---|---|
| Ballot by address | Address -> districts via API (Google Civic Information API, Vote Smart API, or Census geocoder + district boundaries); Ballotpedia and CO SOS "My Voter Portal" for reference/verification | **[OPEN]** confirm a working API for 2026 and its terms; Census geocoder is a free fallback for districts |
| Statewide measures, official text | CO Legislative Council "Blue Book" (ballot info booklet), CO SOS | Authoritative and nonpartisan; basis for measure summaries |
| Candidate lists/bios | Ballotpedia, CO SOS candidate filings | |
| Candidate positions | Campaign websites, Vote Smart, news | |
| Campaign finance | TRACER (CO SOS), FEC | Optional enrichment |
| News | News search API (Tavily/Brave/NewsAPI/Bing) | **[OPEN]** provider and budget |
| Source lean | Static domain-to-lean table built from AllSides / Media Bias Fact Check ratings | **Decided.** Label provenance shown; unknown domains shown as "unrated". Ground News is a manual reference only (no public API) |

## 5. Data model (draft)

```json
UserProfile {
  "location": { "zip": "", "county": "", "districts": { "cd": "", "state_senate": "", "state_house": "", "school": "" } },
  "compass": { "economic": -1..1, "social": -1..1, "authority": -1..1 },
  "issue_priorities": [{ "issue": "", "weight": 1-5, "stance": "" }],
  "confidence": { "<axis>": 0..1 },
  "updated_at": ""
}
Contest { id, level, type: "candidate"|"measure", title, description, candidates[], sources[] }
Candidate { name, party, bio, positions[{issue, summary, source}], website, news[] }
Measure { id, title, summary, yes_effect, no_effect, fiscal_impact, arguments_for[], arguments_against[], resources[] }
Source { url, title, outlet, lean, lean_provenance, retrieved_at, quote }
```

## 6. Architecture (draft)

- **Frontend**: React/Next.js. Three routes plus chat panel with streamed responses.
- **Backend**: Python (FastAPI), stateless with respect to users: the client sends the profile (districts, compass, priorities) with each `/chat` request. Endpoints: `/survey` (agent turns), `/ballot`, `/contest/:id`, `/chat` (streaming).
- **Agents**:
  - Survey agent: conversation + structured-output tool that updates the profile; stop condition when required fields are filled.
  - Research agent: tools `search_web`, `fetch_page`, `get_source_lean`, `get_contest`; citation-enforcing output schema; profile passed in as context.
  - Contest-summary pipeline: **fixed workflow** (not an agent) that precomputes detail-page summaries and caches them.
- **Storage**: profile lives only in the browser's `localStorage` (no accounts, no server-side user data) with a "clear my data" button. SQLite/Postgres holds only cached contests, summaries and sources.
- **LLM**: Claude via Anthropic API; cheaper model for summaries, stronger for the research agent.

## 7. Evaluation (draft, finalize after the eval lectures)

**Claim**: the research agent's answers are supported by their cited passages (citation faithfulness) at a higher rate than a single-shot LLM answer with no retrieval.
- Metric: fraction of atomic claims judged supported by the cited passage (LLM judge, human spot check on a sample).
- Baseline: same model, same question, no tools.
- Secondary (reported, not the claim): source balance rate; ballot accuracy on test addresses.

Test set: ~20-30 questions across candidates and measures, plus ~10 test addresses spanning CO regions. Run in GitHub Actions.

## 8. Risks and threat model

- **Neutrality/persuasion**: an AI nudging votes is sensitive. Mitigations: balance rule, alignment-not-verdict policy, visible reasoning, "informational, not endorsement" disclaimer.
- **Hallucinated positions/citations**: enforce quote-grounded citations; refuse when no evidence.
- **Prompt injection** from fetched web pages: treat pages as data; no outbound actions; flag instruction-like text.
- **Privacy**: address used once for district lookup, never stored or logged server-side (scrub from request logs); profile stored only in the user's browser. Check the lookup API's own retention terms.
- **Trifecta check**: private data = profile/address (kept client-side); untrusted content = fetched web pages; outbound action = none (read-only app, no email/posting tools). Two of three legs at most, and the profile is sent to the server per chat request.
- **Stale/incorrect data**: show retrieved-at dates; link to the official SOS source.
- **Source lean labels** are themselves contested: show label provenance.
- **Election timing**: midterm is Nov 3, 2026, before the presentations; demo runs on archived 2026 data.

## 9. Milestones (aligned to course dates)

| Date | Milestone |
|---|---|
| Fri Oct 23 | Team joined on Canvas; user chosen |
| Fri Nov 6 | Proposal PDF (user interview done, 5 real examples, ownership, plan) |
| Mid Nov | Ballot data pipeline + survey agent working end to end |
| Tue Nov 24 | Research agent + eval harness (optional dry run in lecture 25) |
| Thu Dec 3 / Tue Dec 8 | Live presentation, repo, EVAL.md, cost and threat model |

## 10. Out of scope (v1)

Voter registration/ballot return, polling place lookup, non-Colorado states, user accounts, cross-device sync, endorsements. County/local races are a reach goal.

## Open questions

1. **Real user**: choose and interview one before Nov 6.
2. **Team**: join on Canvas by Oct 23; assign owned parts.
3. **Ballot-lookup API**: confirm a working address-to-district API (Google Civic availability, Vote Smart, or Census geocoder).
4. **News search provider** and budget.

## Decisions log

| Topic | Decision |
|---|---|
| Timeline | Demo on the 2026 ballot |
| Ballot lookup | Address via API, discarded after lookup |
| Recommendations | Issue-by-issue alignment, no winner |
| Source lean | Static domain table, provenance shown |
| Persistence | Browser localStorage only (lost if browser data is cleared; no cross-device sync; accepted for v1) |
| Stack | FastAPI + React/Next.js |
| Claim | Citation faithfulness vs. no-retrieval baseline |
| Scope | Federal + statewide; local as reach goal |
