# Ballot View: Specification

Owner: Alex. Status: v0.1, implemented: the contest file and its build script, the county clerk table, the resolver, the saved list store, the `/ballot` page, the "Researched" badge and the `/dashboard` page with PDF export, with their tests. The detail route it links to is not built (Varsha), so opening an item shows a 404. The badge was checked against a running research backend with the prebuilt results on 2026-11-30 (RESEARCH_SPEC.md status line). County links are only partly checked (section 5.2). The printed PDF has not been checked by hand in a browser. Last updated 2026-12-01.

This spec covers the Ballot View and the shared contest list. It follows the submitted proposal and [outline.md](outline.md) section 3.2, except for chat placement (section 8.5). The profile it reads is in [SPEC.md](SPEC.md). The research agent and chatbot are in [RESEARCH_SPEC.md](RESEARCH_SPEC.md). Items marked **[OPEN]** need a decision, and most of them need a teammate (section 16).

## 1. Purpose

This module turns the user's districts into their ballot and shows it as a neutral list. The user saves items to their list and opens any item's detail view. This module does not research contests, compare them with the profile, or recommend how to vote.

## 2. Scope

In scope:
1. Contest list `shared/contests/co-2026.json` (single source for the Ballot View and the research agent's `get_contest`).
2. County clerk table `shared/contests/co-county-clerks.json`.
3. Resolver: districts to contests (shared frontend module).
4. Ballot View page (route `/ballot`).
5. Saved list store (shared frontend module).
6. "Researched" badge from the research cache.
7. Dashboard (route `/dashboard`) and PDF export (outline section 3.6, section 8.10). Owner: Alex (decided 2026-12-01).

Out of scope:
1. Vote choices per contest. The Dashboard lists saved contests; it does not record how the user plans to vote (decided 2026-12-01).
2. Detail view and comparison (Varsha). This module only links to `/ballot/{contest_id}`.
3. Research agent, chat agent, chat stream and chat panel component (Chris). The panel is on the Detail View (section 8.5).
4. Survey, profile and geocoding (Aaron). This module only reads `location`.
5. State legislature, judicial retention, county and local contests (reach goals, outline section 3.7). Local items get a link to the county sample ballot instead (section 8.8).
6. Election results (section 15).

## 3. Glossary

| Term | Meaning |
|---|---|
| Contest | One ballot item: a candidate race or a ballot measure. Same meaning as RESEARCH_SPEC.md. |
| Contest ID | Stable string ID for a contest, `co-2026-` plus a lowercase slug (section 7.2). |
| Contest file | `shared/contests/co-2026.json`. The record for every v1 contest. |
| Statewide contest | A contest every Colorado voter sees. Its `district` is `null`. |
| District contest | A contest only voters in one district see. Its `district` names the district. |
| Ballot | The contests that apply to one user: every statewide contest plus the district contests that match the user's districts. |
| Ballot order | The order the CO Secretary of State certified, for contests and for candidates within a contest. |
| Saved list | The contest IDs the user saved. Stored in the browser only. |
| Group | A heading in the list: Federal, State, Measures (section 8.7). |

## 4. Architecture

```
Browser (Next.js)                                         Backend (FastAPI)
  /ballot  Ballot View
    useProfile()            <- profileStore (Aaron)
    contestsFor(districts)  <- shared/contests/co-2026.json (imported at build)
    saved list              <- localStorage kyv.ballot.saved.v1
    badge per item  ------------------------------------>  GET /research/{id}?cached_only=1 (Chris)
    row click -> /ballot/{contest_id} (Varsha)
  (browser calls /api/*, Next.js rewrites to the backend)

Research agent get_contest(id)  <- shared/contests/co-2026.json (same file)
```

Rules:
1. The server never receives the profile, the districts or the saved list from this module. Resolving the ballot runs in the browser.
2. The contest file is static. It changes only by a commit. Nothing writes it at runtime.
3. The contest file holds official text only. No hand-written descriptions, summaries or labels (section 11).
4. This module adds no backend endpoints.

## 5. Data model

### 5.1 Contest file (`shared/contests/co-2026.json`)

```
ContestFile {
  schema_version: 1
  election: { date: "2026-11-03", name: "2026 Colorado General Election" }
  sources: [ { name: string, url: string, retrieved_at: ISO date } ]   // SOS candidate list, SOS measure list, Blue Book
  contests: [ Contest ]           // in ballot order
}

Contest {
  id: string                      // section 7.2
  type: "candidate" | "measure"
  level: "federal" | "state"
  title: string                   // offices: office name ("US Senate"). Measures: number and official short title ("Amendment 81: ...").
  number: string | null           // measures only ("81", "136", "JJ")
  ballot_title: string | null     // measures only: the full official ballot title, verbatim. null for offices.
  ballot_title_table: { caption: string, columns: [string], rows: [[string]], note: string | null } | null
                                  // the table a ballot title refers to ("...the following table"), verbatim. Only Amendment 87 in 2026.
  district: { kind: "congressional", id: string } | null   // null = statewide
  candidates: [ { id: string, name: string, party: string, running_mate: string | null } ]   // candidate contests only, in ballot order. [] for measures.
  official_urls: [ string ]       // SOS page, Blue Book page, measure text
}
```

Field rules:
1. `title` matches the RESEARCH_SPEC.md section 7 field. `ballot_title`, `running_mate` and the `ContestFile` wrapper are additions. `backend/app/research/contests.py` already accepts the wrapper and passes extra fields to the agent unchanged (checked 2026-11-16). Chris documents them in RESEARCH_SPEC.md section 7 (section 16, item 1).
1a. Candidate `id` follows RESEARCH_SPEC.md section 7: `<contest id>--<name slug>`, for example `co-2026-us-senate--jane-doe`. The slug is the name in lowercase ASCII with every run of other characters turned into one hyphen. A ticket uses the top candidate's name. The file always gives `id` explicitly, so the frontend and the detail view read it and never derive it. `contests.py` rejects the file if an `id` does not start with its contest ID or repeats within the contest.
2. `party` is the party name exactly as the SOS list prints it. Unaffiliated candidates use the SOS wording.
3. `running_mate` is set for the Governor and Lieutenant Governor ticket only. Otherwise `null`.
4. `district.id` is the bare district number as a string, exactly as `POST /geocode` returns it (`"7"`, not `"07"` or `"District 7"`). Section 8.1 depends on an exact string match.
5. `district.kind` is `"congressional"` in v1. RESEARCH_SPEC.md also allows `state_senate` and `state_house`, which are reserved for the state legislature reach goal.
6. Write-in candidates are not included.
7. `ballot_title_table` is part of the official ballot title when set. A view that shows `ballot_title` shows the table with it. Every other contest has `null`. Like `ballot_title`, it is an addition to the RESEARCH_SPEC.md section 7 record that `contests.py` passes through unchanged.
8. Names are as printed on the ballot. Where the SOS list page differs from the ballot, the ballot wins (`NAME_AS_PRINTED` in the build script).

### 5.2 County clerk table (`shared/contests/co-county-clerks.json`)

Built 2026-11-29. `shared/contests/build/README.md` records the sources. Only part of the table is checked: 25 clerk links refused an automated check and still need to be opened by hand, and `sample_ballot_url` is set for 10 counties. For the other 54, `null` means no link was confirmed, not that the county has none.

```
{ "<county_fips>": { name: string, clerk_url: string, sample_ballot_url: string | null } }
```

1. Keyed by the 5-digit `county_fips` from the profile (for example `"08059"` for Jefferson).
2. All 64 counties. Source: the SOS county clerk directory.
3. `sample_ballot_url` is `null` when the county has no stable sample ballot page. Section 8.8 then uses `clerk_url`.

### 5.3 localStorage keys

| Key | Content | Writer |
|---|---|---|
| `kyv.ballot.saved.v1` | `{ schema_version: 1, contest_ids: [string], updated_at: ISO timestamp }` | Ballot View only |

Other modules never write this key. They read it through section 6.

## 6. Public interface for other modules

```
CONTESTS: Contest[]                         // the contest file, in ballot order
getContest(id): Contest | null              // null for an unknown ID
contestsFor(districts): Contest[]           // the user's ballot, in ballot order (section 8.1)
getSavedContestIds(): string[]              // in ballot order
useSavedContests(): { ids, ready }          // React hook, updates on change
onSavedChange(callback)                     // fires on save, unsave, drop, clear, and a change in another tab

congressionalDistrictFound(districts): boolean   // false when the district is empty or matches no contest (section 12)
GROUPS, groupOf(contest), groupContests(contests)   // the section 8.7 groups

// For the Ballot View and the app, not for other modules
saveContest(id), unsaveContest(id), clearSaved()
syncSavedWithProfile(profile): string[]     // section 8.4 step 4; returns the dropped IDs
bindSavedToProfile(): () => void            // syncs now and on every profile change; returns an unsubscribe
```

Contract:
1. `getContest(id)` returns `null` for an unknown ID. The caller must not crash. Varsha's detail view uses it for `/ballot/{contest_id}`.
2. `contestsFor` is pure. It reads nothing but its argument and the contest file.
3. The saved list only ever holds IDs that are on the user's current ballot (section 8.4).
4. The Dashboard (section 8.10) reads the saved list here. It never writes `kyv.ballot.saved.v1`.
5. The research agent reads the contest file directly through `get_contest`. It never reads the saved list or the districts.

## 7. Contests and IDs

### 7.1 v1 contest set

| Group | Contests | district |
|---|---|---|
| Federal | US Senate | `null` |
| Federal | US House, districts 1 to 8 | `congressional` |
| State | Governor and Lieutenant Governor (one ticket), Attorney General, Secretary of State, Treasurer | `null` |
| State | CU Board of Regents seats on the 2026 ballot | `congressional`, or `null` for an at-large seat |
| State | State Board of Education seats on the 2026 ballot | `congressional`, or `null` for an at-large seat |
| Measures | All 14 statewide amendments and propositions | `null` |

Which Regent and Board of Education seats are on the ballot comes from the SOS certified candidate list. This spec does not list them. The 2026 file has CU Regent districts 2, 6, 7 and State Board of Education districts 1, 3, 7, with no at-large seat.

Ballot Issue 7A (Front Range Passenger Rail District) is not included. It is a regional measure, not one of the 14 statewide measures, and voters in the 13 counties it covers see it through the county sample ballot link (section 8.8).

### 7.2 ID scheme

`co-2026-` plus a lowercase slug, as in RESEARCH_SPEC.md section 7.

| Contest | ID |
|---|---|
| US Senate | `co-2026-us-senate` |
| US House, district N | `co-2026-us-house-N` |
| Governor and Lieutenant Governor | `co-2026-governor` |
| Attorney General | `co-2026-attorney-general` |
| Secretary of State | `co-2026-secretary-of-state` |
| Treasurer | `co-2026-treasurer` |
| CU Regent, district N | `co-2026-cu-regent-N` |
| CU Regent, at large | `co-2026-cu-regent-at-large` |
| State Board of Education, district N | `co-2026-state-board-of-education-N` |
| Amendment N | `co-2026-amendment-N` |
| Proposition N | `co-2026-proposition-N` (lowercase, for example `co-2026-proposition-jj`) |

IDs never change after the file is merged. Chris's research store and the saved list both key on them.

### 7.3 Building the file

Pseudocode:
1. Download the SOS certified candidate list and certified measure list for the 2026 general election. Download the 2026 Blue Book.
2. Record each source in `sources` with its URL and `retrieved_at`.
3. Enter contests in ballot order. Enter candidates in ballot order with party as printed.
4. For measures, copy `title` (number and short title) and `ballot_title` verbatim from the SOS list. Use the Blue Book for `official_urls`.
5. An agent may transcribe from the PDFs. A person then checks every name, party, number and ballot title against the SOS source.
6. Run the validation test (section 14, item 1).

Steps 1 to 4 are scripted in `shared/contests/build/build_contests.py`; its README has the download commands and the checks done for the 2026-11-25 build. The script checks candidate order against the SOS lot drawing and stops on a difference.

## 8. Ballot View behavior

### 8.1 Resolver

```
contestsFor(districts):
    result = []
    for contest in CONTESTS (ballot order):
        if contest.district is null: add contest
        else if contest.district.kind == "congressional"
             and contest.district.id == districts.congressional: add contest
    return result
```

The match is an exact string comparison. No trimming and no number parsing. A mismatch in format is a bug in the file, and the validation test catches it.

### 8.2 Page layout

Access: `/ballot` requires a complete profile. The route guard (SPEC.md section 10) already redirects to `/welcome` when there is none.

Pseudocode:
1. While `useProfile().ready` is false, show "Loading your ballot...". Do not resolve yet.
2. If `profile` is `null` after ready, show nothing and let the route guard redirect. Do not crash.
3. Resolve `contestsFor(profile.location.districts)`.
4. Show, top to bottom:
   1. Election banner (section 8.9).
   2. Location line: "{county_name} County, congressional district {congressional}." with a link to `/profile` to change the address.
   3. Filter (section 8.7).
   4. The list, under group headings (section 8.7). One item per contest (section 8.3).
   5. County sample ballot link (section 8.8).

### 8.3 List item

Each item shows:
1. Title.
2. Candidate contests: each candidate's name and party in ballot order. A ticket shows "{name} and {running_mate}". Measures: `ballot_title`.
3. "Researched" badge when section 8.6 finds a cached result.
4. A Save toggle (section 8.4).

Behavior:
1. Clicking the item opens `/ballot/{contest_id}` (Varsha's detail view).
2. The Save toggle does not open the detail view.
3. Long ballot titles are clamped to three lines with a "Show full title" toggle. The full text is always in the page for screen readers.

### 8.4 Saved list

Pseudocode:
1. Save: add the ID to `contest_ids` if absent. Write `kyv.ballot.saved.v1`. Fire `onSavedChange`.
2. Unsave: remove the ID. Write. Fire.
3. `contest_ids` is always stored in ballot order, not in the order the user saved them.
4. On page load and on every `onProfileChange`:
   1. If the profile is `null` (cleared), remove `kyv.ballot.saved.v1` and fire `onSavedChange`. This is this module's part of "Clear all my data" (SPEC.md section 9).
   2. Otherwise compute the ballot. Drop every saved ID that is not on it. Drop every ID that `getContest` does not know. If anything was dropped, write and fire.
5. The drop needs no confirmation here. The Profile Page already warns: "Your ballot may change. Saved ballot items that no longer apply will be removed." (SPEC.md section 9).
6. The page shows a count: "{N} saved".

As built in `savedStore.ts`:
1. Saving an ID that is not on the current profile's ballot does nothing.
2. A call that changes nothing does not write or fire.
3. A blocked or failed write throws `StorageUnavailableError`, as in `profileStore.ts`.
4. A profile that is outdated or corrupt counts as cleared, because `getProfile()` returns `null` for it.
5. `AppShell` calls `bindSavedToProfile()`, not the Ballot View page. "Clear all my data" runs on `/profile`, so the call has to be active there too. This is the "page load" in step 4: it runs when the app loads on any route.

### 8.5 Chat

The Ballot View has no chat panel, chat button or chat binding. Chat is on each contest's Detail View (`/ballot/{contest_id}`), so every chat stays on one contest (decided 2026-11-24, confirmed 2026-11-29). A user reaches it by opening an item (section 8.3). The chat request and panel behavior are in RESEARCH_SPEC.md section 9.

### 8.6 "Researched" badge

Pseudocode:
1. After the list renders, call `GET /api/research/{id}?cached_only=1` once for each contest on the ballot.
2. 200: show the badge "Researched".
3. 404 `NOT_BUILT`, any other error, or a timeout: show no badge. Show no error.
4. The badge never blocks the list. The list renders first.
5. A call never starts a build (`cached_only=1` guarantees this).

The badge means "a sourced summary is ready". It says nothing about the contest itself.

### 8.7 Groups and filter

Groups, always in this order:

| Group | Rule |
|---|---|
| Federal | `type == "candidate"` and `level == "federal"` |
| State | `type == "candidate"` and `level == "state"` |
| Measures | `type == "measure"` |

1. Items keep ballot order within each group.
2. A group with no items is hidden.
3. The filter is a row of toggle buttons: All, Federal, State, Measures. All is the default. One is active at a time.
4. The filter is not stored. It resets on reload.

### 8.8 County sample ballot link

1. Look up `profile.location.county_fips` in the county clerk table.
2. Show at the bottom of the list: "Local races and measures are not in this app. See {name} County's sample ballot." The link goes to `sample_ballot_url`, or to `clerk_url` when that is `null`.
3. If the county is missing from the table, show the same sentence with a link to the SOS county clerk directory.

### 8.9 Election banner

Text (final): "This is the ballot for the November 3, 2026 general election. The election has already taken place."

1. The banner shows on every load.
2. The list shows no results. Outcomes belong to the research and detail views (RESEARCH_SPEC.md section 19, item 4).

### 8.10 Dashboard

Route `/dashboard`, linked from the main navigation. Built in `components/Dashboard.tsx`.

Top to bottom:
1. Heading "Your dashboard", the election banner (section 8.9), and the county and congressional district.
2. Buttons "Export PDF" and "Redo survey".
3. "Saved ballot items": the saved list in the section 8.7 groups and ballot order, with a count "{N} saved". Each item shows its title (linked to `/ballot/{contest_id}`), every candidate with party and running mate, or a measure's full ballot title and table. The title is never clamped, so the printed page has all of it. With nothing saved, the section says so and links to `/ballot`.
4. "Your alignment summary": the profile's `SummaryPanel` (SPEC.md), unchanged.
5. The county sample ballot link (section 8.8).

Rules:
1. Reads the profile and the saved list. Writes neither (section 6, contract 4). Saving and unsaving stay on the Ballot View.
2. Updates live through `useSavedContests()`, so a district change or "Clear all my data" shows at once.
3. "Export PDF" calls `window.print()`. The `@media print` rules in `globals.css` hide the navigation and every `.no-print` element, and the user picks "Save as PDF". No PDF library. The button is disabled when nothing is saved.
4. "Redo survey" clears the draft and opens `/welcome`, as on the Profile Page.
5. No vote choices are recorded (section 2, out of scope item 1).

## 9. Routing

| Profile state | `/ballot` | `/ballot/{contest_id}` | `/dashboard` |
|---|---|---|---|
| None or outdated | Redirect to `/welcome` (existing guard) | Redirect to `/welcome` (existing guard) | Redirect to `/welcome` (existing guard) |
| Complete | Ballot View | Detail view (Varsha) | Dashboard |

This module changes no routing rules. `/` already redirects to `/ballot` for a complete profile (`frontend/src/lib/routing.ts`).

## 10. Backend endpoints

None. This module calls:
1. `GET /research/{contest_id}?cached_only=1` (RESEARCH_SPEC.md section 11), for the badge.

## 11. Neutrality rules

1. Every text in the list comes from the SOS or the Blue Book: titles, ballot titles, candidate names and parties.
2. Contests and candidates appear in ballot order. No sorting, ranking or random order.
3. Every candidate in a contest has the same layout and the same weight.
4. The list shows no party colors, logos or icons. Party is plain text.
5. The list never shows the profile, alignment or a recommendation. Personalized content appears only in the comparison panel (Varsha).
6. The badge describes the research cache, not the contest.

## 12. Error and edge cases

| Case | Behavior |
|---|---|
| `districts.congressional` is empty | Show statewide contests only. Show: "We could not find your congressional district. Check your address on your profile." with a link to `/profile`. |
| `districts.congressional` matches no contest (for example `"9"`) | Same as empty. |
| Profile not ready | "Loading your ballot...". No resolve, no saved-list drop. |
| Profile cleared while the page is open | Saved list removed (section 8.4). The route guard redirects. |
| Address change to a new district | The ballot recomputes. Saved IDs no longer on it are dropped (section 8.4). |
| Saved list holds an unknown ID (file changed) | Dropped on load. |
| Corrupt JSON in `kyv.ballot.saved.v1` | Treat as an empty saved list. Overwrite on the next save. Do not crash. |
| localStorage blocked | The existing blocking message (SPEC.md section 13) already covers the app. |
| Research endpoint down | No badges. The list works. |
| Two tabs | Last write wins. The storage event updates the other tab, as in `profileStore.ts`. |

## 13. Integration summary

| Teammate | Gives this module | Gets from this module |
|---|---|---|
| Aaron, Survey and Profile | `useProfile()`, `onProfileChange`, `location.districts`, `location.county_fips`, `location.county_name` | Nothing. This module never writes the profile keys. |
| Chris, Research and Chat | `GET /research/{id}?cached_only=1` | The contest file and the ID scheme, for `get_contest`. |
| Varsha, Comparison and Detail | The detail route `/ballot/{contest_id}`, where chat lives (section 8.5) | `getContest(id)`, with each candidate's `id` (the `candidate_id` in `ResearchResult`). Navigation from each list item. |
| Dashboard (Alex, section 8.10) | Nothing | `getSavedContestIds()`, `useSavedContests()`, `onSavedChange`, `getContest(id)`. |

## 14. Testing

Items 1 to 5 are in `contestFile.test.ts`, `countyClerks.test.ts`, `contests.test.ts`, `savedStore.test.tsx` and `BallotList.test.tsx`. Item 6 is a recorded check. The component tests have no layout engine. The three-line clamp, card clicks and the phone width were also checked by hand-run script in headless Edge on 2026-11-29, with no research backend running.

1. Validation test for the contest file (frontend vitest):
   1. `schema_version` is 1. Every `sources` entry has a URL and `retrieved_at`.
   2. Every contest ID is unique and matches `^co-2026-[a-z0-9]+(?:-[a-z0-9]+)*$` (the same pattern as `contests.py`; a double hyphen is reserved for candidate IDs).
   2a. Every candidate has an `id` that equals `<contest id>--<slug of name>` by the rule in section 5.1, rule 1a, and is unique within its contest.
   3. Exactly 14 measures. Exactly 8 US House contests, with `district.id` `"1"` to `"8"`.
   4. Every `district.id` matches `^[1-8]$`. Every `district.kind` is `"congressional"`.
   5. Candidate contests have at least one candidate and `ballot_title = null`. Measures have no candidates, and `number` and `ballot_title` are set.
   6. `running_mate` is set only on `co-2026-governor`.
   7. Counts for Regent and Board of Education seats are locked to the SOS list when the file is built.
2. Validation test for the county table: 64 entries, keys are 5-digit FIPS starting with `08`, and every entry has `clerk_url`.
3. Resolver tests:
   1. The shared fixture (`shared/fixtures/profile.sample.json`, district 7) returns every statewide contest plus `co-2026-us-house-7`, in ballot order.
   2. Empty and unknown district return the statewide contests only.
   3. No other district's House race appears.
4. Saved list tests: save, unsave, ballot order, drop on district change, removal on clear, corrupt JSON, unknown ID.
5. Component tests: groups and filter, item click navigates, Save does not navigate, badge on 200 and none on 404 or error, county link fallback, banner text.
6. Geocoder format: verified 2026-11-16 with a live Census call (1500 Illinois St, Golden): congressional `BASENAME = "7"`, state senate `"22"`, state house `"27"`, county GEOID `"08059"`. Matches section 5.1, rule 4.

Regression policy: the same as SPEC.md section 18. Every behavior has a test, and each test was seen failing once by breaking the code on purpose.

## 15. Resolved decisions

| Item | Decision |
|---|---|
| Contest data source | Hand-built file from the SOS certified lists and the Blue Book. Google Civic expires elections after election day, and Vote Smart's public API host no longer resolves (checked 2026-11-12). |
| v1 contests | Federal, statewide executive, CU Regent, State Board of Education, 14 statewide measures. |
| State legislature, judicial retention, local | Reach goals. Local items get the county sample ballot link. |
| Candidate order | Official ballot order. |
| Item text | Official text only. No hand-written descriptions. |
| Post-election framing in the list | Banner, no results. |
| Item click | Opens the detail view. |
| Chat placement | On each contest's Detail View, not the Ballot View (decided 2026-11-24, confirmed 2026-11-29). |
| Saved list storage | `kyv.ballot.saved.v1` in localStorage. Saved IDs no longer on the ballot are dropped automatically. |
| Optional features in v1 | "Researched" badge, county sample ballot link, groups and filter. |
| Write-in candidates | Not included. |
| Validation test location | Frontend vitest. |

## 16. Open questions

1. ~~**Contest record additions**~~ **Done 2026-11-30:** RESEARCH_SPEC.md section 7 documents `ballot_title`, `ballot_title_table`, `number`, `district` and `running_mate`, and points here (section 5.1) for the full file definition.
2. ~~**Chat panel component**~~ **Decided 2026-11-29:** Chris builds the panel UI that consumes the SSE stream. It goes on the Detail View (section 8.5).
3. ~~**Dashboard and PDF export owner**~~ **Decided 2026-12-01:** Alex. Built as section 8.10, saved contests only, PDF by the browser's print dialog.
4. **Badge calls** (Chris): one `cached_only` call per contest is about 25 calls per page load. A batch endpoint such as `GET /research?cached_only=1&ids=...` would replace them.
5. **Detail route** (Varsha): confirm `/ballot/{contest_id}` and that it handles an unknown ID with `getContest(id) = null`.

## 17. Repository layout

```
shared/contests/co-2026.json            contest list and IDs (shared with the research agent)
shared/contests/co-county-clerks.json   county FIPS to clerk and sample ballot URLs
shared/contests/build/                  build_contests.py and README: rebuilds co-2026.json from the SOS pages
frontend/scripts/sync-contests.mjs      copies both JSON files into frontend/src/content/
frontend/src/lib/
  contests.ts       CONTESTS, getContest, contestsFor, groups
  savedStore.ts     saved list store, useSavedContests, onSavedChange
  countyClerks.ts   sample ballot link lookup (section 8.8)
  researched.ts     badge lookup (section 8.6)
  types.ts          Contest types
  __tests__/contests.test.ts, savedStore.test.tsx, contestFile.test.ts, countyClerks.test.ts
frontend/src/components/
  BallotList.tsx, BallotItem.tsx, BallotFilter.tsx, ElectionBanner.tsx, CountyLink.tsx
  AppShell.tsx      also binds the saved list to the profile (section 8.4)
  Dashboard.tsx     the Dashboard (section 8.10)
  __tests__/BallotList.test.tsx, Dashboard.test.tsx
frontend/src/app/ballot/page.tsx        the Ballot View
frontend/src/app/dashboard/page.tsx     the Dashboard
frontend/src/app/globals.css            also the print stylesheet for Export PDF
```

Implementation note: Next.js does not resolve files outside `frontend/`, so `npm run dev`, `build` and `typecheck` first copy `co-2026.json` and `co-county-clerks.json` from `shared/contests/` into `frontend/src/content/` (gitignored). `shared/` stays the single source, and Vitest reads it directly. Use `npm run dev`, not `next dev`, so the copy runs.

## 18. Plan to Nov 23

This is the original plan, kept for the record. The status at the top of this spec is current.

| Dates | Work |
|---|---|
| Nov 12 - 13 | Agree on the contest record and IDs with Chris (section 16, item 1). Confirm the geocoder district format. |
| Nov 13 - 16 | Build `co-2026.json` and the county table from the SOS lists and the Blue Book. Validation tests. |
| Nov 16 - 19 | Resolver, saved list store and their tests. |
| Nov 19 - 23 | Ballot View page: list, groups and filter, banner, county link, badge. Component tests. Hand off to integration. |
