# Know Your Vote CO - P4 Outline

Status: draft v0.3. Updated 2026-11-11 to match the submitted proposal ("Project4 Proposal - 598E"), and 2026-11-30 to match what is on `main` (current status: [README.md](README.md)). Where this outline and the proposal disagree, the proposal wins. The survey and profile details live in [SPEC.md](SPEC.md). Remaining **[OPEN]** items are listed under "Open questions".

## 1. Summary

Web app with AI agents that helps Colorado voters understand their personal ballot for the 2026 midterm. Five stages:

1. **Welcome survey** - the user enters their Colorado address, rates a fixed set of statements (stance), and can rank the topics by importance. A helper agent explains statements on request without suggesting an answer. The survey ends with an alignment summary the user confirms or edits.
2. **Ballot overview** - the user's specific ballot (candidates, amendments, propositions). The user saves items to their list.
3. **Detail view** - the research agent's neutral, sourced summary of the selected contest, plus the comparison agent's personalized alignment against the user's profile.
4. **Chatbot** - plain-English follow-up answers about a contest, with sources, on that contest's detail view.
5. **Dashboard** - saved selections, alignment summary, redo survey, and PDF export to use while filling out the mail ballot.

## 2. P4 requirements mapping

| P4 requirement | Plan |
|---|---|
| Real user | A Mines student who is a registered Colorado voter (interviewed for the proposal). Knows the top races, can't place most down-ballot candidates, and finds amendments and propositions hard to understand. Will trust an answer if it cites its sources |
| Agent at core | Two agents: **research agent** (tool use, retrieval, citation; neutral, never sees the profile) and **comparison agent** (personalizes research results against the profile). The survey also has a helper agent for "Ask a question". The proposal's "Two-agent Rationale" justifies why each is an agent and why they are separate |
| Measured claim | **Citation faithfulness**: the research agent's claims are supported by the cited passage more often than a no-retrieval single-shot LLM baseline. Runs in GitHub Actions (section 7) |
| Cost | Report cost per session and at 10,000 requests/day |
| Threat model | Trifecta check, see section 8 |
| Repo | README.md, DECISIONS.md, EVAL.md, recorded demo |
| Ownership | Aaron: Welcome Survey / User Profile Page. Chris: Research Agent / Chatbot. Alex: Ballot View. Varsha: Comparison Agent and Candidate/Prop Detail View |

## 3. User flow

```
/welcome (survey) -> alignment summary -> /ballot (overview) -> /ballot/:contestId (detail + comparison + chatbot) -> /dashboard
                                                                                                         /profile (edit answers)
```

### 3.1 Welcome survey and profile (Aaron)
- Fixed survey: every user gets the same 22 statements, one at a time. Each statement gets a stance (Strongly disagree to Strongly agree). One unscored yes/no question follows. Importance is ranked afterwards, by dragging topics onto a timeline (optional).
- Help options per statement: "Explain this question" (pre-written plain version), "Ask a question" (helper agent; explains both answers, never suggests one), "Not sure" (records no stance; not the same as Neutral).
- Location: Colorado address, resolved once to county and districts. The raw address is discarded after lookup.
- Ends with an alignment summary (fiscal views, social views, top issues, not sure). The user confirms or goes back to edit. The profile can be changed later on the Profile Page.
- Full behavior and the profile schema: [SPEC.md](SPEC.md).

### 3.2 Ballot overview (Alex)
Details: [BALLOTVIEW_SPEC.md](BALLOTVIEW_SPEC.md).
- Districts from the profile resolve to the contest list.
- One item per contest or measure: office or measure number and title, level, official ballot title for measures (no hand-written text). Candidate names shown for offices.
- The user can save items to their list and add or remove them at any time. Each item links to its detail view.
- The overview has no chatbot. Chat is on each item's detail view (sections 3.3 and 3.4).
- The overview list itself stays neutral. Personalized results come from the comparison agent (section 3.3).

### 3.3 Detail view (Varsha, using research agent output)
- **Research summary** (from the research agent, the same for every user):
  - Candidate contests: per candidate - party, short bio, summary of key positions, link to campaign website, recent news with outlet and lean label.
  - Ballot measures: plain-language explanation of the measure text, "if yes / if no" effect, fiscal impact, supporters and opponents (committees and major donors), best arguments for and against with equal weight, links to full text.
  - Every claim cited.
- **Comparison** (from the comparison agent): areas of alignment, differences and trade-offs between the contest and the user's profile, each cited, with stated uncertainty. The user makes the final call.
- **Chatbot** (from the research agent module, section 3.4): follow-up questions about the contest on this page.

### 3.4 Research agent and chatbot (Chris)
- **Input**: only the selected contest (picked in the Ballot View, which opens its detail view and chatbot). The research agent never reads the user's survey answers or profile, so every user gets the same neutral summary.
- **Tools**: `search_web`, `fetch_page`, `get_source_lean`, `get_contest`.
- **Loop**: get the official contest record -> check the cache -> if no cached result, plan -> search -> fetch and read -> synthesize -> cite -> store. The agent decides which searches to run, which pages to read in full, and when it has enough to stop.
- **Output**: key facts, candidate positions or measure details, supporters and opponents, and citations. Stored per contest and passed to the Detail View and the comparison agent.
- **Chatbot**: follow-up questions about a contest ("What would this measure actually do?") answered in plain English with sources the user can click through.
- Every claim carries an inline citation; sources panel shows title, outlet, URL, lean label, and the quoted passage.
- **Balance rule**: sources must span the spectrum. As built, a result counts as balanced when the news and advocacy sources for contested claims include left and right, or center and at least one of left or right (RESEARCH_SPEC.md section 8.4); the result says so when it can't find balance. Unrated domains don't count toward balance.
- **Missing or conflicting information**: report the gap or the disagreement and cite both sources rather than guessing.
- **"Does this fit me?" questions** need the profile, so the research agent does not answer them. The chat says it does not see the profile and points the user to the comparison panel (open question 3, decided).

### 3.5 Comparison agent (Varsha)
- Inputs: the user's profile (topics, axes, top issues, not sure) and the research agent's stored output.
- Tools: profile retrieval, ballot information (research agent output), comparison, citation retrieval.
- **Recommendation policy (decided)**: issue-by-issue alignment against the profile, each row cited, with stated uncertainty and no single winner. Notes nuance when a measure pulls in both directions (proposal Example 5). The app does not endorse.

### 3.6 Dashboard
- Saved selections, alignment summary, redo survey, export final selections as a PDF.

### 3.7 Scope
- **v1**: federal and statewide contests (US Senate, US House, governor and other statewide offices, CU Regent and State Board of Education seats, statewide ballot measures).
- **Reach goal**: state legislature, judicial retention, then county/local races and measures. Until then, the ballot page links to the county clerk's sample ballot for local items.
- **Timeline**: the Nov 3, 2026 midterm took place before the Dec 3/8 presentations, so the final deliverable is a demo on the real 2026 ballot (post-election archive).

## 4. Data sources

| Need | Candidate source | Notes |
|---|---|---|
| Ballot by address | Address -> districts via Census geocoder (implemented, see SPEC.md); contest list via an API (Google Civic Information API, Vote Smart API) or a hand-built statewide list; Ballotpedia and CO SOS "My Voter Portal" for reference/verification | **Decided (2026-11-12), built 2026-11-25.** `shared/contests/co-2026.json` is a static file that a script builds from the SOS certified lists, with Blue Book links (BALLOTVIEW_SPEC.md section 7), because Google Civic expires an election after election day and Vote Smart's public API host no longer resolves. That file is the single source of truth for the Ballot View and the research agent's `get_contest`, with IDs `co-2026-<slug>` (RESEARCH_SPEC.md section 7) |
| Statewide measures, official text | CO Legislative Council "Blue Book" (ballot info booklet), CO SOS | Authoritative and nonpartisan; basis for measure summaries |
| Candidate lists/bios | Ballotpedia, CO SOS candidate filings | |
| Candidate positions | Campaign websites, Vote Smart, news | |
| Measure supporters/opponents | Issue committee filings (TRACER, CO SOS), news coverage, Ballotpedia | Needed for proposal Example 4 |
| Campaign finance | TRACER (CO SOS), FEC | Optional enrichment |
| News | News search API (Tavily/Brave/NewsAPI/Bing) | **Decided (2026-11-12):** Brave, with Tavily also implemented (RESEARCH_SPEC.md Appendix A). Brave's monthly request limit still needs checking |
| Source lean | Static domain-to-lean table built from AllSides Media Bias Ratings (CC BY-NC 4.0, attribution shown). Media Bias/Fact Check is not used: its terms restrict reproduction | **Decided.** Label provenance shown; unknown domains shown as "unrated". Ground News is a manual reference only (no public API) |

## 5. Data model (draft)

The user profile schema is defined in [SPEC.md](SPEC.md) section 5 and is the single source of truth.

The contest record is defined in [BALLOTVIEW_SPEC.md](BALLOTVIEW_SPEC.md) section 5.1. The research agent output is `ResearchResult` in [RESEARCH_SPEC.md](RESEARCH_SPEC.md) section 5, schema version 2, agreed with Varsha 2026-11-14: it adds a stable `candidate_id` per candidate and `topic_ids` on each measure claim.

## 6. Architecture (draft)

- **Frontend**: React/Next.js. Routes `/welcome`, `/profile`, `/ballot`, `/ballot/:contestId`, `/dashboard`, plus a chat panel with streamed responses on the detail view. On `main`: `/welcome`, `/profile`, `/ballot` and `/dashboard`, plus the chat panel component, which no page shows until the detail route exists.
- **Backend**: Python (FastAPI), stateless with respect to users: the client sends the profile in the request body when a feature needs it (comparison agent only). Implemented: `/health`, `/geocode`, `/survey/ask`, `/research/{contest_id}`, `/chat` (streaming). Planned: `/compare`. The ballot is resolved in the browser from `shared/contests/co-2026.json` (BALLOTVIEW_SPEC.md).
- **Agents**:
  - Survey helper: answers "Ask a question" about one statement; never suggests an answer (SPEC.md section 8.3).
  - Research agent: tools `search_web`, `fetch_page`, `get_source_lean`, `get_contest`; citation-enforcing output schema; no profile input; results cached per contest and reused across users.
  - Comparison agent (not on `main`): reads the profile from the request and the research agent's cached output; produces the personalized comparison.
- **Storage**: profile lives only in the browser's `localStorage` (no accounts, no server-side user data) with a "clear my data" button. The contest list is a committed JSON file. SQLite holds fetched pages, run logs, sources and research results (RESEARCH_SPEC.md section 10).
- **LLM**: Claude via Anthropic API. Haiku 5.5 for the survey helper, Opus 5.5 for research builds and chat, Sonnet 5.5 for the evaluation judge.

## 7. Evaluation (draft, finalize after the eval lectures)

**Claim**: the research agent's answers are supported by their cited passages (citation faithfulness) at a higher rate than a single-shot LLM answer with no retrieval.
- Metric (decided 2026-11-25, RESEARCH_SPEC.md section 16): the share of atomic claims supported by the contest's stored sources, scored the same way for both systems by an LLM judge. For the chat, a second rate counts cited claims supported by a source they cite. A human spot check on a sample is planned.
- Baseline: same model, same question, no tools.
- Secondary (reported, not the claim): source balance rate; ballot accuracy on test addresses.

Test set: 30 questions across 9 contests, built in `backend/eval/` with the runner and judge. Not built: the ~10 test addresses spanning CO regions and the GitHub Actions run. The full run (2026-11-30) is in [EVAL.md](EVAL.md); the 5-question pilot is RESEARCH_SPEC.md Appendix H.

## 8. Risks and threat model

- **Neutrality/persuasion**: an AI nudging votes is sensitive. Mitigations: research agent never sees the profile, balance rule, alignment-not-verdict policy, visible reasoning, "informational, not endorsement" disclaimer.
- **Hallucinated positions/citations**: enforce quote-grounded citations; refuse when no evidence.
- **Prompt injection** from fetched web pages: treat pages as data; no outbound actions. Flagging instruction-like text is planned, not built.
- **Privacy**: address used once for district lookup, never stored or logged server-side (scrub from request logs); profile stored only in the user's browser. Check the lookup API's own retention terms.
- **Trifecta check**: private data = profile (kept client-side, sent only to the comparison agent); untrusted content = fetched web pages (read only by the research agent, which has no profile); outbound action = none (read-only app, no email/posting tools; the research and chat agents do send search queries and page fetches, and words from a chat question can end up in a query). The research agent holds one leg (untrusted content); the comparison agent holds the profile plus research output derived from web pages, with no outbound actions.
- **Stale/incorrect data**: show retrieved-at dates; link to the official SOS source.
- **Source lean labels** are themselves contested: show label provenance.
- **Election timing**: the midterm was Nov 3, 2026, before the presentations; demo runs on archived 2026 data.

## 9. Plan to Dec 3 (from the proposal)

| Dates | Milestone |
|---|---|
| Nov 2 - Nov 11 | Prior research: survey questions; research agent queries; what candidate information to collect and from where; ballot data source (API) |
| Nov 11 - Nov 23 | Individual module drafts: survey generates a profile; ballot view takes an address and shows ballot items; research agent takes a contest and collects a sourced summary; comparison agent takes a profile and a summary and produces a personalized summary |
| Nov 23 - Nov 25 | Integration: connect modules, single frontend, bug fixing, start presentation draft |
| Nov 25 - Dec 3 | Presentation and demo; keep fixing bugs up to the presentation |
| Thu Dec 3 / Tue Dec 8 | Live presentation, repo, EVAL.md, cost and threat model |

## 10. Out of scope (v1)

Voter registration/ballot return, polling place lookup, non-Colorado states, user accounts, cross-device sync, endorsements. County/local races are a reach goal.

## Open questions

1. ~~**Contest-list source**~~ **Decided 2026-11-12**: hand-built list and ID scheme in BALLOTVIEW_SPEC.md section 7, shared with the research agent's `get_contest`.
2. ~~**News search provider**~~ **Decided 2026-11-12:** Brave. Brave's monthly request limit still needs checking.
3. ~~**Chatbot routing for "does this fit me?" questions**~~ **Decided 2026-11-14:** the chat points the user to the comparison panel.
4. ~~**Post-election framing**~~ **Decided 2026-11-20:** research and chat use only sources from before election day and report no outcome (RESEARCH_SPEC.md section 8.8).
5. ~~**Two agents vs. one**~~ **Done 2026-12-05:** the single-agent comparison is in EVAL.md ("Single-agent comparison"). Originally: the course requires a multi-agent design to beat a single agent (README). Section 7 only compares against a no-retrieval baseline, so the eval also needs a single-agent comparison (one agent doing research and comparison together).

## Decisions log

| Topic | Decision |
|---|---|
| Timeline | Demo on the 2026 ballot (post-election archive) |
| Ballot lookup | Address via Census geocoder, discarded after lookup |
| Survey | Fixed statement set with stance + importance; helper agent explains, never suggests (SPEC.md) |
| Agents | Research agent (neutral, no profile) + comparison agent (personalized); summaries come from the research agent, not a fixed workflow |
| Recommendations | Issue-by-issue alignment, no winner |
| Source lean | Static domain table, provenance shown |
| Persistence | Browser localStorage only (lost if browser data is cleared; no cross-device sync; accepted for v1) |
| Stack | FastAPI + React/Next.js |
| Claim | Citation faithfulness vs. no-retrieval baseline |
| Scope | Federal + statewide; local as reach goal |
| Contest list | Static file built by script from the SOS certified lists, with Blue Book links (BALLOTVIEW_SPEC.md) |
| News search | Brave, with Tavily as an alternative (2026-11-12) |
| "Does this fit me?" in chat | Points to the comparison panel (2026-11-14) |
| Research date | Only sources from before election day; no outcomes (2026-11-20) |
| Candidate order | Official ballot order |
| Post-election framing in the ballot list | Banner, no results |
| Chat placement | On each contest's detail view, not the ballot overview (decided 2026-11-24, confirmed 2026-11-29) |
| Ownership | Aaron survey/profile, Chris research/chatbot, Alex ballot view, Varsha comparison/detail view |
