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
"How this fits you" <----  ComparisonResult (JSON)
```

- The **profile** comes from the survey. It lives only in the browser and is sent with each request.
- The **research** comes from the Research Agent. It is the same for every user and is read through the research service.
- The **result** is shown in the "How this fits you" panel on the Detail View.

## Inputs

| Input | Source | What is used |
|---|---|---|
| Profile | Request body (`SPEC.md` 5.1) | Statement answers, topics, tiers, axes, top issues, not-sure topics, importance-unsure topics, `profile_hash` (not `location`, `context` or `updated_at`) |
| Research result | `await research_service.get(contest_id, cached_only=True, allow_build=lambda: False)` (`RESEARCH_SPEC.md` 5) | Schema v2 research, including nested claims, sources, topic tags, candidate IDs, gaps, conflicts and balance |

Accept stored research only when it is compatible. Map `NOT_BUILT` and incompatible research to `needs_research`. The cached-only comparison lookup never starts a build.

**Source cutoff.** Schema v2 research carries `sources_before`, an ISO date string or null. A value of `"2026-11-03"` means every source was published before November 3, so the research reads as of November 2. The comparison reads the configured cutoff with `app.research.cutoff.sources_before()` (set by `KYV_SOURCES_BEFORE`) and accepts a result only when its `sources_before` equals the cutoff's `.isoformat()`. A missing, null or different value yields `needs_research`, including older v2 results that may cite election calls. With the cutoff `off`, only results built without a cutoff (`sources_before` missing or null) are accepted, the same rule `ResearchService` applies. A direct store read requires the same check.

Match the profile and research by the 12 shared topic IDs (`taxes_spending`, `healthcare`, `education`, and so on). A measure claim uses its own `topic_ids`, including for tagged supporter and opponent claims. A candidate's position applies its `topic_ids` to all of its claims. The measure-wide tags describe the measure as a whole.

Build a claim lookup by ID from the measure sections, supporter and opponent entries, and candidate bios and positions. IDs are unique within a research result. Use the lookup to resolve citations and conflicts. Only topic-tagged measure claims and candidate positions enter the alignment comparison.

New builds always return `outcome: null`. The Detail View must support that value and present the comparison without a passed, failed, won or lost result.

Key points about the profile:

- Stance is a number from -2 (strongly disagree) to 2 (strongly agree). `0` is a real Neutral answer and is compared. `null` means Not sure.
- Importance is the topic tier. Tier 1 is the most important. Tied topics follow the survey topic order.
- A topic that is answered but left unplaced on the timeline (`importance_unsure`) has `tier: null`. It is still compared, listed after the ranked topics under "Importance not stated", and never treated as Not sure or as low priority.
- Location and context are never sent to the model.

## Output

One result per contest. A measure has one subject. A candidate race has one subject per candidate.
Each candidate subject includes the research `candidate_id` so the Detail View can match it to the ballot data.

```json
{
  "status": "ok",
  "contest_id": "co-2026-amendment-87",
  "contest_type": "measure",
  "profile_hash": "830c...",
  "research_built_at": "2026-11-14T10:00:00Z",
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
          "statements": [{"statement_id": "s03", "stance": -2}],
          "contest_detail": "Replaces the flat income tax with graduated rates",
          "alignment": "differs",
          "explanation": "You strongly disagreed with higher tax rates for higher incomes. The measure would introduce graduated rates, so it differs from your answer.",
          "claim_ids": ["c4", "c5"]
        }
      ],
      "alignment_points": ["..."],
      "difference_points": ["..."],
      "not_answered": ["energy_climate"],
      "not_in_research": ["water_lands"],
      "uncategorized": [{"label": "Summary", "claim_ids": ["c9"]}],
      "narrative": "Three of your topics could be compared. Your answers match the measure on two topics and differ on one. The final decision is yours."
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
The `needs_profile` and `needs_research` responses contain only `status` and `contest_id`.

### Field reference

**Top level: about the request**

| Field | Meaning |
|---|---|
| `status` | `ok`: a comparison was produced. `needs_research`: no compatible research is stored for the contest. `needs_profile`: no usable survey profile was provided. |
| `contest_id` | Which contest this is, in the shared ID scheme. |
| `contest_type` | `measure` or `candidate`. |
| `profile_hash` | The hash from the submitted profile. |
| `research_built_at` | The timestamp from the stored research result. |
| `subjects` | The things compared with the user. One entry for a measure, one per candidate for a race. |

**Inside a subject**

| Field | Meaning |
|---|---|
| `name` | The measure's name or the candidate's name. |
| `kind` | `measure` or `candidate`. |
| `candidate_id` | Stable ID copied from the research for each candidate. Omitted for measures. |
| `tally` | Counts of how the topics came out. See below. |
| `issues` | The topics that were looked at, one entry each, most important first. Ties follow the survey topic order. Topics with importance not stated come last. |
| `alignment_points` | Short sentences on where the user's answers match. Shown under "Where you align". |
| `difference_points` | Short sentences on where they differ. Shown under "Where you differ". |
| `not_answered` | Topics the research covers, but the user chose Not sure. The user can fix this by answering in the survey. |
| `not_in_research` | Topics the user ranks as top issues, but the sources have no position on. A limit of the sources. |
| `uncategorized` | Candidate positions and claims in the measure's summary, effects, fiscal impact and argument sections with empty `topic_ids`. Each has a `label` and its `claim_ids`. Bios, outcome and untagged supporter and opponent claims are excluded. |
| `narrative` | A short plain-English summary. Always ends by leaving the decision to the user. |

**Inside an issue**

| Field | Meaning |
|---|---|
| `topic_id` | Which of the 12 survey topics this is about. |
| `tier` | How important the user ranked the topic. 1 is most important. Used only for ordering. `null` when the user answered the topic but did not state its importance; those issues come last. |
| `statements` | The survey answers the alignment rests on: those the research addresses, leaving out Neutral answers. For an `unclear` issue, the answers the explanation starts from. Each entry has a `statement_id` from the survey and the user's exact non-null `stance` from the submitted profile. |
| `contest_detail` | A short description of the measure or candidate position supported by the issue's claims. |
| `alignment` | How the user's answers relate to what the measure would do, or to the candidate's position. Derived by code from the model's judgment of each answer (see How it works). `matches`: every counted answer points the same way. `differs`: every counted answer points the opposite way. `mixed`: counted answers point both ways. `unclear`: no answer on the topic is addressed by the research, or the only answers are Neutral. |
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

The panel shows the tally as, for example, "3 of 5 topics could be compared: 2 match, 1 differs." When there are uncategorized entries, it shows them with citations and explains their absence from the topic tally. For example, "1 research item could not be matched to a survey topic. It is listed below and excluded from the topic count."

**Bottom: copied from the research result**

| Field | Meaning |
|---|---|
| `claims` | Claims referenced by the subjects and copied conflicts, assembled from the nested research by ID with their exact quotes. |
| `sources` | The pages those quotes come from: title, link, outlet and lean. |
| `gaps` | Things the research agent looked for and could not find. All of them are copied. |
| `conflicts` | Places where two sources disagree. All of them are copied. |
| `balance` | How many sources came from the left, center and right, and whether that mix is balanced. |

### Who writes what

- **The model** judges what the contest does about each answered statement as written, independent of the user (`supports`, `opposes`, `both`, `not_addressed`), and writes each issue's `contest_detail`, `explanation` and `claim_ids`, plus `alignment_points`, `difference_points` and `narrative`. It cites by claim ID only, never in the text.
- **The code** supplies subject identity, derives each issue's `alignment` and `statements` from the model's per-answer judgments, fills `tally`, `not_answered`, `not_in_research` and `uncategorized`, resolves `claims` and `sources`, and copies `gaps`, `conflicts` and `balance` from research. Quotes and links come from the stored research.

## Rules

1. **Neutral.** Show both sides. Never say how to vote and never give an overall verdict. End by leaving the decision to the user.
2. **Cited.** Every fact about the contest points to a claim in the research result. Nothing is invented.
3. **Honest about gaps.** Missing or conflicting information is reported, not guessed. A candidate's position is never assumed from their party.
4. **Not sure is not Neutral.** Not sure answers and topics marked Not sure (`unsure = true`) are never compared; those topics are listed under `not_answered`. A Neutral (`0`) answer is compared, and so is an answered topic whose importance was not stated. A Neutral answer points neither way, so it never makes a topic match or differ.
5. **No web access.** The agent reads only the profile and the stored research. It never starts a research build.
6. **Fair to candidates.** Every candidate gets the same fields and tone, in the same order as the research. No ranking.
7. **Tiers order, they do not score.** Tier 1 topics are shown first. No weights or scores are calculated from tiers.
8. **Private.** The server does not store or log the profile.
9. **Attribution.** Wherever the panel displays a lean label, show the AllSides attribution from `backend/data/source_lean.json` with links to its ratings page and the CC BY-NC 4.0 license. Show `unrated` as “Not rated.”

## How it works

1. Load the profile and the stored schema v2 research.
2. In code, index the nested claims and match research to answered survey topics in tier order. Gather the evidence and build the unknown and uncategorized lists.
3. Make one structured model call for the whole contest. For every answered statement in each topic, the model says what the contest would do about the statement as written, without using the user's answer: `supports`, `opposes`, `both`, or `not_addressed` when the research says nothing about what the statement asks. It also writes the explanations and summaries. The user's preferences come only from the existing profile (`answers` with each `statement_id` and `stance`); no new questions are asked.
4. In code, derive each topic's alignment. Python combines each position with the user's stance from the profile: agreed and `supports`, or disagreed and `opposes`, points the same way; agreed and `opposes`, or disagreed and `supports`, points the opposite way. Statements marked `not_addressed` and Neutral (`0`) answers are left out. If nothing is left, the topic is `unclear`. If every remaining answer points the same way, it `matches`; if every one points the opposite way, it `differs`; otherwise (including `both`) it is `mixed`. An answer the research does not address never changes the label.
5. In code, assemble the citations and calculate the tally from the validated issues and lists.
6. Validate the response before returning it. Claim IDs must resolve to research evidence. Topic IDs must be valid for the subject. Each issue must judge every answered statement of its topic exactly once; each statement ID must belong to that topic, and its stance must exactly match a non-null answer in the submitted profile. Text the user reads must not contain claim IDs, statement IDs, URLs or em dashes. Retry the model once with validation errors if its output is invalid.

No LLM call is made when there is no profile, no stored research, or no topic can be compared.

## API

```
POST /compare
{ "contest_id": "co-2026-amendment-87", "profile": { ... } }
```

Returns the output above. An unknown contest ID returns 404 `UNKNOWN_CONTEST`.

In Python: `await compare(profile, contest_id)` returns a `ComparisonResult`.

## Code layout

```
backend/app/comparison/
  agent.py      comparison flow, model call and validation
  schemas.py    output models (Pydantic)
  data.py       research service access, survey content and evidence preparation
  prompts.py    system prompt
backend/tests/comparison/                    tests and fixtures
frontend/src/components/ComparisonPanel.tsx  "How this fits you" panel
```

## Configuration

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Model access, backend only | none |
| `KYV_COMPARISON_MODEL` | Model used by the agent | `claude-sonnet-5-5` |
| `KYV_SOURCES_BEFORE` | Research source publication cutoff, exclusive. Shared with the Research agent (`app.research.cutoff`). `off` disables the cutoff; then only research built without one is used. | `2026-11-03` |

## Caching

Results are cached in memory by `(profile_hash, contest_id, research built_at, configured sources_before, prompt version)`. Normalize the configured cutoff to an ISO date or null when off. Check research compatibility before returning a cached comparison. Profile edits and cutoff changes invalidate the old comparison. The cache is bounded in size, and nothing is written to disk.

## Testing

Tests use pytest with a fake model client. Live tests call the real model and run only with `pytest -m live` (they need `ANTHROPIC_API_KEY`).

Fixtures in `backend/tests/comparison/fixtures/`:

| File | What it is |
|---|---|
| `co-2026-amendment-84.json`, `co-2026-amendment-87.json`, `co-2026-proposition-134.json` | Real research results from the Research agent, built with `sources_before: "2026-11-03"` and `outcome: null` |
| `research_amendment_87.json`, `research_us_senate.json` | Hand-written research for edge cases. The Senate race stands in until real candidate research exists |
| `profile_fiscal_con_social_lib.json` | Fiscally conservative, socially liberal test profile (proposal example 5) |
| `profile_fiscal_lib_social_con.json` | The mirror profile, generated with the frontend's `buildProfile` |
| `profile_edge_cases.json` | Varsha's edge-case profile (P3) for the single-agent comparison: Not sure topics, a Neutral-only topic and a top issue the research does not cover |
| `expected_alignments.json` | Hand-labeled alignments for both profiles against the three real results: the acceptable labels per topic, the key claims and the reason. Used by the live test and the baseline evaluation |

The main cases:

- Amendment 87 with a fiscally conservative, socially liberal profile: taxes `differs`, education and health care `matches`.
- The tally is computed by code, `compared` equals `matches + differs + mixed`, and `total` equals `compared + unclear + not_answered + not_in_research`.
- Untagged candidate positions and measure-section claims appear in `uncategorized` and leave `total` unchanged. Untagged background claims are excluded.
- Nested claims and conflicts resolve by ID, and measure claims match only their own tags.
- Not-sure topics appear in `not_answered` and are never compared.
- Topics with no research position appear in `not_in_research`, not in `not_answered`.
- Issues are in tier order (ties in survey topic order, importance not stated last), and no weight or score appears in the output.
- Neutral (`0`) answers and answered topics with importance not stated are compared.
- Unknown claim IDs and topic IDs are rejected. Invalid statement references, wrong-topic statements, skipped answers, altered stances, answered statements left unjudged or judged twice, a model-written `alignment`, and claim or statement IDs in the text are rejected.
- The alignment derivation: answers not addressed by the research and Neutral answers never count; the full rule table is tested.
- Missing, old-schema or cutoff-incompatible research gives `needs_research` without a model call or build. No profile gives `needs_profile`.
- With an active cutoff (the default, a custom date), missing, null and mismatched `sources_before` are rejected and matching dates are accepted. With `off`, only research built without a cutoff is accepted. Changing the cutoff invalidates a cached comparison.
- The Detail View renders current research with `outcome: null` and no election-result status.
- A candidate race gives one subject per candidate with the original `candidate_id`.
- A valid comparison uses one model call for the contest. The panel displays AllSides attribution alongside lean ratings.
- The output has no vote recommendation and no overall verdict.
- Real research: each fixture loads, every citation and conflict resolves, and a full comparison copies claims, sources, gaps, conflicts and balance unchanged. A claim ID equal to a source ID (Amendment 84) stays a claim. An untagged yes-effect claim (Proposition 134, `y3`) lands in `uncategorized`.
- Hand-labeled set: the code-built topic order, `not_answered` and `not_in_research` match the labels exactly. The live test checks that the model's alignments are among the acceptable labels.

## Resolved questions

1. **Neutral answers.** A Neutral (`0`) answer points neither way, so it is left out of the alignment. A topic whose only answers are Neutral is `unclear` (for example Neutral on mail ballot ID numbers vs. Amendment 84).
2. **Answers the research does not address.** They are left out of the alignment instead of making a topic `mixed` (for example a voucher answer vs. a measure that funds K-12 schools).

