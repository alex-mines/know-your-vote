# Comparison Agent



## What it does

The comparison agent takes a user's survey profile and the stored research for one contest, and explains how the two relate. It shows where the user's answers match the contest, where they differ, and what is unknown. Every fact is cited.

It never recommends a vote. The final decision always stays with the user.

## How it fits in the app

```
Browser                          Backend
-------                          -------
Profile (localStorage)  ---->    POST /compare
                                   |
                                   |-- reads stored research (Research Agent, SQLite)
                                   |-- runs the comparison agent
                                   v
"Comparision" panel <----  ComparisonResult (JSON)
```

- The **profile** comes from the survey. It lives only in the browser and is sent with each request.
- The **research** comes from the Research Agent. It is the same for every user and is read from the research store.
- The **result** is shown in the "How this fits you" panel on the Detail View.

## Inputs

| Input | Source | What is used |
|---|---|---|
| Profile | Request body (`SPEC.md` 5.1) | Statement answers, topics, tiers, axes, top issues, not-sure topics, `profile_hash` |
| Research result | `ResearchStore.get_result(contest_id)` (`RESEARCH_SPEC.md` 5) | Claims, quotes, sources, topic tags, gaps, conflicts, balance |

The two are matched by the 12 shared topic IDs (`taxes_spending`, `healthcare`, `education`, and so on).

Key points about the profile:

- Stance is a number from -2 (strongly disagree) to 2 (strongly agree). `null` means Not sure.
- Importance is the topic tier. Tier 1 is the most important.
- Location and context are never sent to the model.

## Output

One result per contest. A measure has one subject. A candidate race has one subject per candidate.

```json
{
  "status": "ok",
  "contest_id": "co-2026-amendment-87",
  "contest_type": "measure",
  "subjects": [
    {
      "name": "Amendment 87",
      "kind": "measure",
      "tally": {"total": 5, "compared": 3, "matches": 2, "differs": 1, "mixed": 0,
                "unclear": 0, "not_answered": 1, "not_in_research": 1, "uncategorized": 1},
      "issues": [
        {
          "topic_id": "taxes_spending",
          "tier": 1,
          "alignment": "differs",
          "explanation": "1 to 3 plain sentences",
          "claim_ids": ["c4", "c5"]
        }
      ],
      "alignment_points": ["..."],
      "difference_points": ["..."],
      "not_answered": ["energy_climate"],
      "not_in_research": ["water_lands"],
      "uncategorized": [{"label": "Rural broadband", "claim_ids": ["c9"]}],
      "narrative": "Short summary. Ends by leaving the decision to the user."
    }
  ],
  "claims": [],
  "sources": [],
  "gaps": [],
  "conflicts": [],
  "balance": {}
}
```

There is no overall verdict label. The result describes the evidence and stops there.

The example is shortened: `issues` shows one entry, and the five fields at the bottom are shown empty.

### Field reference

**Top level: about the request**

| Field | Meaning |
|---|---|
| `status` | `ok`: a comparison was produced. `needs_research`: no research is stored for the contest yet. `needs_profile`: the user has not done the survey. |
| `contest_id` | Which contest this is, in the shared ID scheme. |
| `contest_type` | `measure` or `candidate`. |
| `subjects` | The things compared with the user. One entry for a measure, one per candidate for a race. |

**Inside a subject**

| Field | Meaning |
|---|---|
| `name` | The measure's name or the candidate's name. |
| `kind` | `measure` or `candidate`. |
| `tally` | Counts of how the topics came out. See below. |
| `issues` | The topics that were looked at, one entry each, most important first. |
| `alignment_points` | Short sentences on where the user's answers match. Shown under "Where you align". |
| `difference_points` | Short sentences on where they differ. Shown under "Where you differ". |
| `not_answered` | Topics the research covers, but the user chose Not sure. The user can fix this by answering in the survey. |
| `not_in_research` | Topics the user ranks as top issues, but the sources have no position on. A limit of the sources. |
| `uncategorized` | Research positions with no topic tag, so they could not be matched to any survey topic. Each has a `label` and its `claim_ids`. Shown with citations, never compared. |
| `narrative` | A short plain-English summary. Always ends by leaving the decision to the user. |

**Inside an issue**

| Field | Meaning |
|---|---|
| `topic_id` | Which of the 12 survey topics this is about. |
| `tier` | How important the user ranked the topic. 1 is most important. Used only for ordering. |
| `alignment` | How the user's answers relate to what the measure would do, or to the candidate's position. `matches`: they point the same way. `differs`: they point opposite ways. `mixed`: parts of the topic point both ways. `unclear`: the research does not say enough to tell. |
| `explanation` | 1 to 3 sentences saying why, starting from the user's own answer. |
| `claim_ids` | The research claims that back the explanation. They point into `claims`. |

**Inside the tally**

| Field | Example | Meaning |
|---|---|---|
| `total` | 5 | Topics relevant to this subject: the topics the research covers plus the user's top issues. |
| `compared` | 3 | Topics with enough information on both sides. Always `matches + differs + mixed`. |
| `matches` | 2 | Topics where the answers match. |
| `differs` | 1 | Topics where they differ. |
| `mixed` | 0 | Topics that point both ways. |
| `unclear` | 0 | Topics the research touches, but not clearly enough to judge. |
| `not_answered` | 1 | Length of the `not_answered` list. |
| `not_in_research` | 1 | Length of the `not_in_research` list. |
| `uncategorized` | 1 | Length of the `uncategorized` list. Counted beside the tally, not inside `total`. |

The counts always add up: `total = compared + unclear + not_answered + not_in_research`. In the example, 5 = 3 + 0 + 1 + 1. The code checks this before returning.

The panel shows the tally as, for example: "3 of 5 topics could be compared: 2 match, 1 differs." When `uncategorized` is not zero, it adds a line such as: "1 position from the research could not be matched to a survey topic. It is listed below but not counted above." This way the user does not assume all the research was compared.

**Bottom: copied from the research result**

| Field | Meaning |
|---|---|
| `claims` | The full text of every claim cited above, with the exact quote from the source. |
| `sources` | The pages those quotes come from: title, link, outlet and lean. |
| `gaps` | Things the research agent looked for and could not find. |
| `conflicts` | Places where two sources disagree. |
| `balance` | How many sources came from the left, center and right, and whether that mix is balanced. |

### Who writes what

- **The model** writes only `issues`, `alignment_points`, `difference_points` and `narrative`, and cites by claim ID.
- **The code** fills `tally`, `not_answered`, `not_in_research` and `uncategorized`, and copies the five bottom fields from the research result. Quotes and links are never written by the model.

## Rules

1. **Neutral.** Show both sides. Never say how to vote and never give an overall verdict. End by leaving the decision to the user.
2. **Cited.** Every fact about the contest points to a claim in the research result. Nothing is invented.
3. **Honest about gaps.** Missing or conflicting information is reported, not guessed. A candidate's position is never assumed from their party.
4. **Not sure is not Neutral.** Skipped topics are never compared. They are listed under `not_answered`.
5. **No web access.** The agent reads only the profile and the stored research. It never starts a research build.
6. **Fair to candidates.** Every candidate gets the same fields and tone, in the same order as the research. No ranking.
7. **Tiers order, they do not score.** Tier 1 topics are shown first. No weights or scores are calculated from tiers.
8. **Private.** The server does not store or log the profile.

## How it works

The agent runs a short tool-use loop (at most 8 turns) with four tools:

| Tool | Purpose |
|---|---|
| `get_user_profile()` | Returns the parts of the profile the model may see |
| `get_ballot_information(contest_id)` | Returns the stored research for the contest |
| `compare_positions(topic_ids)` | Matches research to profile topics and returns them in tier order (no LLM, no weights) |
| `get_citations(claim_ids)` | Returns claim text, quotes and source details |

Steps:

1. Load the profile and the research.
2. Match them by topic, most important topic first.
3. Judge each match (`matches`, `differs`, `mixed`, `unclear`) and write a short explanation.
4. Code counts the tally and fills the unknown and uncategorized lists.
5. Return the JSON, which is validated before it leaves the backend. Any unknown claim, topic or statement ID is rejected.

No LLM call is made when there is no profile, no stored research, or no topic can be compared.

## API

```
POST /compare
{ "contest_id": "co-2026-amendment-87", "profile": { ... } }
```

Returns the output above. An unknown contest ID returns 404 `UNKNOWN_CONTEST`.

In Python: `compare(profile, contest_id) -> ComparisonResult`.

## Code layout

```
backend/app/comparison/
  agent.py      tool-use loop and compare()
  tools.py      the four tools
  schemas.py    output models (Pydantic)
  data.py       access to the research store and survey content
  prompts.py    system prompt
backend/tests/comparison/                    tests and fixtures
frontend/src/components/ComparisonPanel.tsx  "How this fits you" panel
```

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Model access, backend only | none |
| `KYV_COMPARISON_MODEL` | Model used by the agent | `claude-sonnet-5-5` |

## Caching

Results are cached in memory by `(profile_hash, contest_id, research built_at, prompt version)`. Editing the profile changes `profile_hash`, so the old result is no longer used. Nothing is written to disk.

## Testing

Tests use pytest with a fake model client. One live test runs only with `pytest -m live`. The main cases:

- Amendment 87 with a fiscally conservative, socially liberal profile: taxes `differs`, education and health care `matches`.
- The tally is computed by code, `compared` equals `matches + differs + mixed`, and `total` equals `compared + unclear + not_answered + not_in_research`.
- A position with no topic tag appears in `uncategorized`, is counted only in `tally.uncategorized`, and never changes `total`.
- Not-sure topics appear in `not_answered` and are never compared.
- Topics with no research position appear in `not_in_research`, not in `not_answered`.
- Issues are in tier order, and no weight or score appears in the output.
- Unknown claim IDs are rejected.
- No research gives `needs_research`. No profile gives `needs_profile`.
- A candidate race gives one subject per candidate.
- The output has no vote recommendation and no overall verdict.

