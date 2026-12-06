# Welcome Survey and User Profile Page: Specification

Owner: Aaron. Status: v1.0, implemented. Last updated 2026-11-30.

This spec matches the survey and profile code in `frontend/` and `backend/`. Section 17 lists every place where the build differs from the first draft, and section 18 explains how to run and test the module.

## 1. Purpose

This module collects a voter's location and political views, and stores them as a profile. Other modules read the profile. This module does not research candidates or measures. It does not recommend how to vote.

## 2. Scope

In scope:
1. Welcome Survey (route `/welcome`).
2. User Profile Page (route `/profile`).
3. Profile store (shared frontend module).
4. Backend endpoints `/geocode`, `/survey/ask`.
5. Profile schema (single source of truth for all modules).

Out of scope:
1. Ballot list, saved list, PDF export (Alex, Dashboard).
2. Research and chatbot (Chris).
3. Comparison and detail view (Varsha).
4. Accounts, sync, server-side user data.

## 3. Glossary

| Term | Meaning |
|---|---|
| Statement | One survey item the user rates. |
| Stance | The user's answer to a statement. |
| Topic | A group of statements on one issue (for example Guns). |
| Axis | `fiscal` or `social`. A statement may feed one axis or none. |
| Tier | A row on the timeline. Tier 1 is most important. Topics in one tier are equally important. |
| Importance unsure | A topic that has answers but was left in "Not placed yet". It has `tier = null`, `unsure = false`, and its id is in `importance_unsure`. |
| Draft | Unconfirmed survey state. |
| Profile | Confirmed result. Only a confirmed profile has `status = "complete"`. |

## 4. Architecture

```
Browser (Next.js)                         Backend (FastAPI, stateless)
  /welcome  Survey UI  ---------------->  POST /geocode      (address -> districts)
  /profile  Profile UI ---------------->  POST /survey/ask   (free-text helper, streamed)
  (browser calls /api/*, Next.js rewrites to the backend)
  profileStore (localStorage)
  getProfile() / useProfile()  <-- other modules read here
```

Rules:
1. The server never stores the profile, the address or helper questions. Request logs must not contain the address.
2. Other modules that need the profile on the server receive it in their request body. The backend validates it with the Pydantic mirror of the schema.
3. The Anthropic key lives only in backend environment variables.

## 5. Data model

### 5.1 Profile (TypeScript shape, mirrored in Pydantic)

```
Profile {
  schema_version: 1
  status: "complete"
  profile_hash: string            // SHA-256 hex of canonical JSON (sorted keys). See section 6.
  updated_at: ISO timestamp
  location: {
    state: "CO"
    county_fips: string
    county_name: string
    districts: { congressional: string, state_senate: string, state_house: string }
    geocoded_at: ISO timestamp
  }
  answers: [ { statement_id: string, stance: -2|-1|0|1|2|null } ]
  context: { first_time_colorado_voter: boolean|null, ... }
  topics: [ {
    topic_id: string
    answered_count: number
    stance: number|null           // mean of answered stance values, -2..2
    stance_label: "disagree"|"mixed"|"agree"|null
    unsure: boolean               // true when every statement in the topic is null
    tier: number|null             // 1 = most important. null when the stance is unsure OR the user left the topic unplaced.
  } ]
  axes: {
    fiscal: { score: -1..1|null, confidence: 0..1, label: string }
    social: { score: -1..1|null, confidence: 0..1, label: string }
  }
  top_issues: [ topic_id ]
  not_sure: [ topic_id ]          // every statement was Not sure (stance unknown)
  importance_unsure: [ topic_id ] // has answers, left in "Not placed yet" (importance unknown)
}
```

Convention: the axis score is negative for liberal, positive for conservative.

### 5.2 Draft (internal to this module)

```
SurveyDraft {
  schema_version: 1
  step: "location" | "statements" | "timeline" | "summary"
  index: number
  location: ... | null
  answers: [...]
  context: {...}
  tiers: { topic_id: number }
}
```

### 5.3 localStorage keys

| Key | Content | Writer |
|---|---|---|
| `kyv.profile.v1` | Profile | Survey, Profile Page only |
| `kyv.survey.draft.v1` | SurveyDraft | Survey only |

Other modules never write these keys.

## 6. Public interface for other modules

```
getProfile(): Profile | null            // null when no complete profile exists
useProfile(): { profile, status, ready } // React hook, updates on change. ready is false until the browser has loaded storage.
onProfileChange(callback)               // fires on save, edit, address change, clear
```

Contract:
1. `null` means no profile. The caller must not crash.
2. `profile_hash` covers: every answer (sorted by statement id), every topic tier, and the location fields `state`, `county_fips` and `districts`. It excludes `updated_at`, `geocoded_at`, `context` and the county name. Use it as a cache key.
3. `status` is `"none"`, `"complete"` or `"outdated"` (saved with an older schema version). `getProfile()` returns `null` for the first and last. `location.districts` is what Alex uses. The raw address never exists after lookup.
4. Varsha reads `topics`, `axes`, `top_issues`, `not_sure`, `importance_unsure`. A topic with `unsure = true` means the stance is unknown. It does not mean neutral. A topic in `importance_unsure` has a known stance but an unknown importance. Treat it as "not stated", not as "least important". A stored profile that lacks `importance_unsure` gets the list rebuilt from `topics` when it loads.
5. Chris must not send `answers` or `location` into any prompt unless a feature needs it. This spec does not require it.

## 7. Content

### 7.1 Topics and axes

| topic_id | Name | Axis |
|---|---|---|
| taxes_spending | Taxes and state spending | fiscal |
| business_labor | Business, wages and regulation | fiscal |
| healthcare | Health care | fiscal |
| education | Public education | fiscal |
| abortion | Abortion access | social |
| immigration | Immigration | social |
| guns | Gun policy | social |
| gender_lgbtq | Gender and LGBTQ issues | social |
| crime_drugs | Crime and drug policy | social |
| energy_climate | Energy and climate | none |
| water_lands | Water and public lands | none |
| elections | Elections and voting | none |

Foreign policy is excluded because Colorado ballots do not decide it.

### 7.2 Statements (draft, about 20)

Format: id, topic, axis direction (+ means Agree is conservative-leaning, - means Agree is liberal-leaning, 0 means no axis), plain text.

| id | topic | dir | statement |
|---|---|---|---|
| s01 | taxes_spending | + | Colorado should lower taxes, even if some state services get less money. |
| s02 | taxes_spending | + | State government should have a firm legal limit on how much money it can keep and spend. |
| s03 | taxes_spending | - | People with higher incomes should pay a higher tax rate than people with lower incomes. |
| s04 | business_labor | + | Colorado should have fewer government rules on businesses. |
| s05 | business_labor | - | The state should require a higher minimum wage. |
| s06 | healthcare | - | The state government should do more to help people pay for health care. |
| s07 | healthcare | + | Health care works best when private companies, not the government, set prices and coverage. |
| s08 | education | - | Colorado should spend more public money on K-12 schools. |
| s09 | education | + | Parents should get public money to send their children to private or charter schools. |
| s10 | abortion | - | Abortion should be legal and easy to access in Colorado. |
| s11 | abortion | + | Colorado should add more limits on abortion. |
| s12 | immigration | - | Local police should not help federal agents enforce immigration law. |
| s13 | immigration | + | Colorado should require police to report people charged with certain crimes who are not lawfully present. |
| s14 | guns | + | Colorado gun laws are too strict. |
| s15 | guns | - | Colorado should require more checks and limits on buying guns. |
| s16 | gender_lgbtq | + | Schools and colleges should set sports teams by sex assigned at birth. |
| s17 | gender_lgbtq | - | Doctors should be able to give medical treatment for gender transition to minors when their parents agree. |
| s18 | crime_drugs | + | Penalties for selling or having fentanyl should be stronger. |
| s19 | crime_drugs | - | Drug use should be treated mainly as a health problem, not a crime. |
| s20 | energy_climate | 0 | Colorado should move away from oil and gas faster, even if energy costs rise. |
| s21 | water_lands | 0 | Protecting public land and water should come before new development. |
| s22 | elections | 0 | Voters should enter an ID number when they return a mail ballot. |

This is 22 statements. Wording must stay neutral. Every topic with an axis has statements in both directions. A test enforces this. Topics `energy_climate`, `water_lands` and `elections` have no axis, so they affect importance and top issues only.

The canonical statement list lives in `frontend/src/content/survey-content.json`. The backend reads the same file. Edit it in one place only.

Each statement also stores two pre-written fields:
1. `plain_text`: a simpler version of the statement.
2. `meaning_note`: two sentences. One says what Agree means. One says what Disagree means. The note never suggests an answer.

### 7.3 Context items (unscored)

| id | type | text |
|---|---|---|
| c01 | yes/no | Is this your first time voting in Colorado? |
Decision: v1 has one context item. It appears after the last statement. Stored in `context`. It does not affect scoring, the summary or the timeline. The progress counter includes it (for example "23 of 23").

## 8. Welcome Survey behavior

### 8.1 Flow

```
Step 1 Location
Step 2 Statements (one at a time)
Step 3 Timeline (topic importance)
Step 4 Summary and confirm
```

A step bar at the top of every step shows the four steps (Location, Statements, Issue order, Summary) and marks the current one. During Step 2 a progress bar under it shows how many items are answered.

### 8.2 Step 1: Location

Pseudocode:
1. Show one address field (street, city, ZIP) and a Continue button.
2. On Continue, call `POST /geocode` with the address.
3. Backend calls the Census geocoder. Backend returns a result or an error code. Backend never logs the address.
4. If the result state is not CO, show: "This address is not in Colorado." Keep the user on this step. Allow editing.
5. If no match, show: "We could not find that address. Check the spelling and try again."
6. If the service fails or times out (5 seconds), show: "The address service is not available. Try again." Show a Retry button.
7. On success, store county and districts in the draft. Discard the raw address from memory.
8. Move to Step 2.

Lookup interface (one function, replaceable):
```
lookup(address) -> { state, county_fips, county_name, congressional, state_senate, state_house }
errors: NOT_IN_CO | NO_MATCH | SERVICE_ERROR
```

### 8.3 Step 2: Statements

Pseudocode:
1. Show one statement at a time. Show progress as "N of total".
2. Show five stance buttons: Strongly disagree, Disagree, Neutral, Agree, Strongly agree.
3. Show three helper actions: Explain this question, Ask a question, Not sure.
4. When the user picks a stance, save it to the draft and advance.
5. A Back button returns to the previous statement and shows the saved answer. The user can change it.
6. Neutral records stance 0. Not sure records `null`. These are different.
7. Yes/no context items show Yes and No buttons only. They appear after the last statement, before the timeline.
8. Layout: the statement's topic name sits above the statement. The five stances form a scale from Strongly disagree to Strongly agree, with larger circles at the ends. Not sure sits apart, under the scale, so it does not read as the middle of the scale. Explain this question and Ask a question are links. Back sits at the top of the card.
9. Keys 1 to 5 pick the five stances in order. The keys do nothing while the user types in a text field, or when Ctrl, Alt or Meta is held. The inline stance picker on the Profile Page has no keys.

Explain this question:
1. Show `plain_text` and `meaning_note` for the current statement.
2. No server call.

Ask a question:
1. User types a question about the current statement. Max 300 characters.
2. Frontend calls `POST /survey/ask` with `{ statement_id, question, thread }`. `thread` holds only earlier turns about this same statement. Max 4 turns.
3. Backend builds the prompt from: fixed system rules, the statement text, `plain_text`, `meaning_note`, and the user question.
4. Backend streams the reply from Haiku 5.5.
5. System rules:
   1. Explain the statement and what Agree and Disagree mean.
   2. Do not say which answer to choose.
   3. Do not give an opinion on the policy.
   4. If the user asks which answer is right, or asks for a voting opinion, refuse in one sentence and offer an explanation instead.
   5. If the question is off topic, say so and return to the statement.
   6. Keep the reply under 120 words.
   7. No tools. No web search. No profile data.
6. Rate limit: 20 requests per client per 10 minutes, in memory. Over the limit returns 429 and the UI shows "Too many questions. Try again later."
7. The thread resets when the user moves to another statement.
8. Nothing is stored on the server.

Example (from the proposal): The user asks "What is TABOR, and how does it relate to this question?" The reply explains TABOR and both answers. It does not suggest an answer.

Not sure:
1. Record `stance = null`. Advance.

Draft and resume:
1. After every answer, write the draft to `kyv.survey.draft.v1`.
2. On page load, if a draft exists, resume at the saved step and index.
3. The draft contains the address-derived location only. It never contains the raw address.

### 8.4 Step 3: Timeline

Purpose: rank topic importance by relative order only. Placing topics is optional.

Which topics appear: every topic with at least one answered statement (`stance != null`). Topics where every statement is Not sure are excluded. They get `tier = null` and appear in `not_sure`. When no topic qualifies, the whole timeline step is skipped.

Layout:
1. A vertical track. Top label: "Most important". Bottom label: "Least important". An arrow runs between the labels. No numbers, no scale marks.
2. Topic cards start in a tray above the track, titled "Not placed yet".
3. The user drags a card onto the track.
4. Dropping a card into an existing row places it in the same tier as the other cards. Cards in one row are equally important. They sit side by side and wrap when the row is full.
5. Dropping a card in a gap between rows, or past an end, creates a new row.
6. Moving the last card out of a row removes the empty row.
7. Continue is always enabled. The user does not have to place every topic.
8. The page max width is 1280 pixels. Every card has the same fixed size, in the tray and on the track. Rows fill the track width. The track never scrolls sideways. More tiers make the page taller. The layout targets desktop browsers only. There is no mobile layout.
8a. Drop targets are always visible:
   1. Each row shows a dashed "Drop here to tie" slot after its cards.
   2. A dashed slot at the bottom of the track creates a new row. It reads "Drag an issue here" when the track is empty and "New row" otherwise.
   3. The gaps between rows widen and show a dashed line while a card is dragged.
9. The timeline uses drag and drop only. It has no buttons and no keyboard controls. A card is only its draggable name:
   1. Drag a card from the tray onto a row or a gap to place it.
   2. Drag a placed card to another row or gap to move it.
   3. Drag a placed card onto the tray area to take it off the track.
   4. Drag a row by its grip of dots on the left to move the whole row. Dropping it in a gap moves it there. Dropping it on another row swaps the two rows. Dropping it on the tray does nothing. The tie slots hide while a row is dragged.
10. A topic left in the tray means the user is not sure how important it is. It gets `tier = null` and its id goes in `importance_unsure`. It never counts toward top issues.

Feedback text (shown under the timeline, updated after every drop, announced politely to screen readers). Topic names are listed in a fixed order, joined as "A", "A and B", or "A, B and C":
1. When at least one row exists: "You place A as your most important issue." The word issue is plural ("issues") when the top row holds more than one topic.
2. When at least two rows exist: "You place Z as your least important issue." This uses the bottom row and the same plural rule. With only one row, this line is not shown.
3. When the tray is not empty: "You are not sure how important X is." The verb is "are" when the tray holds more than one topic.
4. With no rows and an empty tray, no text is shown.

Stored value: dense integer tiers. The top row is 1. Next is 2. No gaps. The user never sees these numbers.

Pseudocode for normalizing tiers:
```
columns = ordered list of non-empty rows, top to bottom
for index, column in columns (starting at 1):
    for topic in column: topic.tier = index
```

### 8.5 Step 4: Summary and confirm

Computation (all in code, no LLM):

Topic stance:
```
values = stances of answered statements in the topic
topic.stance = mean(values)
topic.stance_label = "disagree" if mean < -0.5, "agree" if mean > 0.5, else "mixed"
```
Note: topic stance reflects agreement with the statements, not left or right. Axis scores handle direction.

Axis score for axis A in {fiscal, social}:
```
items = answered statements with axis A
if items is empty: score = null, confidence = 0
else:
   for each item: signed = (stance / 2) * direction      // direction is +1 or -1
   score = mean(signed)                                   // -1 liberal ... +1 conservative
   confidence = answered_items / total_items_with_axis_A
```
Decision: axis scores are not weighted by tier in v1. The timeline affects top issues only.

Axis label:
```
if score is null:           "Not enough answers"
if abs(score) < 0.2:        "Mixed"
if 0.2 <= abs < 0.6:        "Leans " + (liberal if score<0 else conservative)
if abs >= 0.6:              "Strongly " + (liberal if score<0 else conservative)
```
Thresholds 0.2 and 0.6 are final for v1. Tests lock them.

Top issues:
```
tiers = distinct tier numbers, ascending (1 first)
selected = []
for tier in tiers:
    selected += topics in this tier
    if length(selected) >= 3: stop
top_issues = first 5 of selected, in stable topic order
if length(selected) > 5: show a note "Several issues tied."
```
If fewer than 3 topics exist in total, top_issues holds all of them.

Summary screen shows, in this order:
1. Views chart: a square chart with fiscal across (liberal left, conservative right) and social up and down (conservative top, liberal bottom). One dot marks the two axis scores. Faint bands mark the Mixed zone (below 0.2) and dashed lines mark the Strongly threshold (0.6). When one axis is null, a dashed line at the known score replaces the dot. When both are null, nothing is plotted. Under the chart, one chip per axis shows the axis label and "N of M answers".
2. Fiscal views: one bar per fiscal topic. The bar grows left for liberal and right for conservative, sized by the topic's mean signed answer (-1 to +1). A topic with no answers shows "Not sure". The templated sentence follows as a caption.
3. Social views: same.
4. Top issues: topic names in tier order, as chips. Ties shown side by side.
5. Not sure: topic names whose stance is unknown, as chips.
6. Not sure how important: topic names left unplaced, as chips. This section is hidden when the list is empty.
7. Buttons: "Looks right, save" and "Edit my answers".

Template wording (final):
1. Lean: "You lean conservative on fiscal issues. Your answers pointed that way on taxes and state spending, and health care." Strong lean uses "You lean strongly conservative". Up to three topics are named. A topic is named only when its answers pointed the same way as the lean, strongest first.
2. Mixed: "Your social answers were mixed. They pointed in different directions across abortion access and immigration."
3. No data: "There were not enough answers to describe your fiscal views."

Templates name only the topics of the user's own answers. They never use loaded words. They never say what the user should do.

Edit my answers: returns to Step 2 at the first statement with the draft answers filled in. The user then moves forward through the timeline again. Placements for topics that still have answers are kept. New topics start in the tray. Topics with no answers leave the track.

Back button: on the timeline it returns to the last item. On the summary it returns to the timeline (or to the last item when there is no timeline).

Confirm:
1. Build the Profile with `status = "complete"`.
2. Compute `profile_hash`.
3. Write `kyv.profile.v1`.
4. Delete the draft.
5. Fire `onProfileChange`.
6. Navigate to the ballot route (Alex).

## 9. User Profile Page (`/profile`)

Access: if no complete profile exists, redirect to `/welcome`.

Header: "Your profile", the county and districts on one line, and "Last saved" with the date of `updated_at`.

Section menu: a menu that sticks to the top of the window links to each section below. It marks the section in view.

Sections:
1. **Summary**: the same summary as Step 4, computed live from the stored answers.
2. **Your answers**: all statements grouped by topic. Each topic is a group that opens and closes, and shows "N of M answered". Groups start closed. Each statement shows the current stance. A Change button opens an inline stance picker with the same helper actions as the survey.
3. **Issue order**: the same timeline control, prefilled from stored tiers.
4. **Location**: county and district numbers as a list. A Change address button.
5. **Actions**: Redo survey. Clear all my data sits in a separate danger area.

Save bar: a bar that sticks to the bottom of the window appears when there are unsaved edits to answers or issue order. It holds Discard changes and Save changes. After a save it shows "Your changes are saved." for four seconds and then hides.

Editing answers:
1. User presses Change on a statement and picks a stance (or Not sure). The page recomputes the summary, topics and tiers immediately in a working copy. Nothing is stored until the user presses Save changes. Discard changes restores the stored values.
2. A topic that gains its first answer appears in the tray. It stays "not sure how important" until the user drags it onto the track. Topics whose stance becomes unsure leave the timeline and tiers are re-normalized.
3. Save changes appears in the save bar when there are edits. Topics left in the tray are allowed. Save writes `kyv.profile.v1`, recomputes `profile_hash` and fires `onProfileChange`.

Changing address:
1. User enters a new address. Same flow and errors as Step 1.
2. If districts or county differ, show: "Your ballot may change. Saved ballot items that no longer apply will be removed."
3. On confirm, replace `location`, recompute `profile_hash`, save, fire `onProfileChange`. If the districts did not change, the location saves at once with no warning, and the hash stays the same.
3a. An address change saves the stored answers and tiers only. It never saves unsaved answer edits.
4. Alex's module listens for the event and drops items no longer on the ballot. Its saved list store does this through `bindSavedToProfile()` (BALLOTVIEW_SPEC.md section 8.4), which `AppShell` calls, so it runs on every route. The same applies to "Clear all my data" below: it removes the saved list.

Redo survey:
1. Starts the survey with empty answers. The location step shows the current county and a Keep this location button next to the address form.
2. The old profile stays in place until the new one is confirmed.
3. A Cancel and keep my current profile button deletes the draft, keeps the old profile and opens `/profile`.

Clear all my data:
1. Confirmation dialog. On confirm, remove both keys. Fire `onProfileChange`.
2. Decision: each module clears its own stored data when it receives the `onProfileChange` event. This module does not delete other modules' keys.
3. Navigate to `/welcome`.

## 10. Routing

| Profile state | `/` | `/welcome` | `/profile` | Any other app route |
|---|---|---|---|---|
| None, no draft | Survey | Survey | Redirect to `/welcome` | Redirect to `/welcome` |
| None, draft | Survey, resumed | Survey, resumed | Redirect to `/welcome` | Redirect to `/welcome` |
| Complete | Redirect to ballot | Survey (redo mode) | Profile Page | Allowed |

## 11. Backend endpoints

### POST /geocode
Request: `{ address: string }`
Response 200: `{ state, county_fips, county_name, congressional, state_senate, state_house }`
Errors: 422 `NOT_IN_CO`, 404 `NO_MATCH`, 502 `SERVICE_ERROR`. The body is `{"detail": {"code": "..."}}`. Request validation failures (address shorter than 3 or longer than 200 characters) return the default FastAPI 422 body.
Rules: no address in logs, including the geocoder client's own request logs. 5 second upstream timeout. The Census benchmark is `Public_AR_Current` and layers are `all`.

### POST /survey/ask
Request: `{ statement_id: string, question: string (max 300), thread: [ {role, text} ] (max 4 turns) }`
Response: streamed text.
Errors, all as `{"detail": {"code": "..."}}`: 400 `INVALID_STATEMENT`, 429 `RATE_LIMITED`, 502 `MODEL_ERROR` (model failed before the first token), 502 `HELPER_UNAVAILABLE` (no API key). Request validation failures return the default 422.
Rules: Haiku 5.5 (`claude-haiku-5-5`, override with `KYV_HELPER_MODEL`). No tools. Prompt as in section 8.3. Nothing stored. `thread` entries accept roles `user` and `assistant` only, up to 1500 characters each. If the model fails after it has started, the client keeps the partial text.
The rate limit key is the last entry of `X-Forwarded-For` (the Next.js proxy appends the real client address). Set `KYV_TRUST_FORWARDED=0` to use the socket address instead.

## 12. Neutrality rules

1. Statement text is neutral. Each topic has statements in both directions.
2. Explain text never recommends an answer.
3. Summary templates describe the user's own answers only.
4. The helper refuses to pick an answer.
5. Every summary screen carries the line: "This summary describes your answers. It is not a voting recommendation."
6. The views chart and the topic bars use one colour for both sides. They never use party colours. The chart names only the ends of each axis. It never names quadrants or ideologies.

## 13. Error and edge cases

| Case | Behavior |
|---|---|
| User answers Not sure to every statement | No axes, no timeline. Summary shows all topics under Not sure. Profile saves. Comparison Agent must handle empty axes. |
| localStorage blocked or full | Show a blocking message that the app needs browser storage. |
| Schema version mismatch on load | Discard the draft. For a stored profile, show "Your saved profile is outdated" and send the user to Redo. |
| Corrupt JSON in storage | Treat as no profile. Do not crash. |
| Geocoder returns a different state | `NOT_IN_CO`. |
| User opens survey in two tabs | Last write wins. Storage event updates the other tab. |

## 14. Integration summary

| Teammate | Reads | Gets |
|---|---|---|
| Alex, Ballot View | `getProfile().location` | County and district IDs. Listens to `onProfileChange`. |
| Chris, Research and Chat | Nothing required | The profile stays out of the Research Agent. |
| Varsha, Comparison and Detail | `topics`, `axes`, `top_issues`, `not_sure`, `importance_unsure`, `profile_hash` | Neutral, deterministic profile. Use `profile_hash` as cache key. |

## 15. Testing

1. Unit tests for scoring: axis scores, labels, topic stance, top issue selection, tier normalization, `profile_hash` stability.
2. Unit tests for edge cases in section 13.
3. Helper tests check that the system prompt forbids picking an answer. They use a fake helper, so they do not test how the model replies to "which answer should I pick".
4. Geocoder tests with a mocked Census response for CO, non-CO, no match and timeout.
5. There is no single end-to-end test. Component tests cover its steps separately: completing the survey saves a profile, a saved draft resumes, and changing an answer on the Profile Page saves a new hash.

## 16. Resolved decisions

| Item | Decision |
|---|---|
| Second context item | None. One item in v1. |
| Weight axis scores by tier | No. |
| Clear all data and other modules' data | Each module clears its own data on `onProfileChange`. |
| Statement list | 22 statements, as in section 7.2. |
| Label thresholds | 0.2 and 0.6. |
| Helper rate limit | 20 per client per 10 minutes. |
| Foreign policy | Excluded. |

## 17. Deviations from the first draft

1. Statement s17 flipped direction so that the gender and LGBTQ topic has statements in both directions (section 12 rule 1).
2. Summary sentences name topics, not individual statements (section 8.5).
3. `useProfile()` also returns `ready`. It stops integration code from treating "storage not read yet" as "no profile".
4. `profile_hash` excludes `geocoded_at`, `context` and the county name (section 6).
5. The timeline is drag and drop only, with no buttons, no keyboard controls and no mobile layout (2026-11-16 feedback).
5a. Placing topics on the timeline is optional. Unplaced topics are recorded in `importance_unsure`.
5b. The timeline shows feedback sentences such as "You place Gun policy as your most important issue." (section 8.4).
6. The browser calls the backend through a Next.js rewrite at `/api/*`. No CORS setup is needed.
7. Profile page edits use an explicit Save changes and Discard changes pair.
8. Redo mode shows Keep this location and Cancel and keep my current profile buttons.
9. The timeline step has a Back button. The summary Back button goes to the timeline.
10. Backend error bodies use `{"detail": {"code": ...}}`.

## 18. Repository layout, running and testing

This covers the whole repository. Module details are in BALLOTVIEW_SPEC.md and RESEARCH_SPEC.md.

```
frontend/   Next.js app (survey, profile, route guard, Ballot View, Dashboard, chat panel, tests)
  src/content/survey-content.json   single source for topics, statements, context items
  src/lib/        pure logic: scoring, summary, timeline, surveyFlow, profileStore, routing, api,
                  contests, savedStore, countyClerks, researched, chat
  src/components/ UI components and their tests
  scripts/sync-contests.mjs         copies the contest file and county table into src/content/
backend/    FastAPI app (geocode, helper, profile mirror, research agent and chat, tests)
  app/research/   research agent, chat, store
  eval/           evaluation questions, runner and judge
shared/contests/    co-2026.json and its build script, co-county-clerks.json
shared/fixtures/profile.sample.json  profile written by the frontend test, validated by the backend test
```

Run:
1. Backend: `cd backend && uv sync && ANTHROPIC_API_KEY=... uv run uvicorn app.main:app --port 8000`. This is enough for the survey and profile. Research builds also need a search key (RESEARCH_SPEC.md section 11): put the keys in `backend/.env` (see `.env.example`) and run `uv run --env-file .env uvicorn app.main:app --port 8000`.
2. Frontend: `cd frontend && npm install && npm run dev` (set `BACKEND_URL` if the backend is not on port 8000). Use `npm run dev`, not `next dev`, so the contest file is copied first.

Test:
1. `cd frontend && npm test` and `npm run typecheck`.
2. `cd backend && uv run pytest`.
3. Regenerate the shared fixture after a deliberate profile shape change: `cd frontend && npm run fixture`. Then run both suites.

Regression policy: every behavior in this spec has a test. Each fix was checked by breaking the code on purpose (a mutation check) and confirming that a test fails. Add a test with every new behavior and confirm it fails without the change.

Known gaps:
1. The Anthropic call is covered by a fake client only. No live model call runs in tests.
2. Drag and drop is tested with synthetic events, not a real browser. Because the timeline has no keyboard alternative, it is not usable without a mouse.
