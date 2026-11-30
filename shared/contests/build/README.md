# Building co-2026.json

`build_contests.py` rebuilds `shared/contests/co-2026.json` from the Colorado SOS pages (BALLOTVIEW_SPEC.md section 7.3). The downloads are not committed.

```sh
mkdir -p /tmp/sos && cd /tmp/sos
curl -sSL -o candidates.html https://www.coloradosos.gov/pubs/elections/vote/generalCandidates.html
curl -sSL -o measures.html   https://www.coloradosos.gov/pubs/elections/Initiatives/ballot/contacts/2026.html
curl -sSL -o drawing.xlsx    https://www.sos.state.co.us/pubs/elections/vote/files/2026/20260728MajorMinorPartyDrawing.xlsx
cd -
python -I shared/contests/build/build_contests.py /tmp/sos shared/contests/co-2026.json
```

What the script does:
1. Candidates come from the official candidate list page. Write-ins (`Write in? = Y`) and withdrawn candidates (struck through) are left out.
2. Each contest's candidate order is checked against the July 28 lot drawing (major parties, then minor parties, then unaffiliated). The script stops on any difference.
3. `NAME_AS_PRINTED` corrects names where the list page differs from the ballot. The ballot wins.
4. Measures come from the SOS measures page: designation, short title, ballot title, and the table Amendment 87's title refers to (`ballot_title_table`). Ballot Issue 7A is regional and left out.
5. Update `RETRIEVED` when you re-download.

Checks done for the 2026-11-25 build, outside the script:
- Measure order matches the 2026 Blue Book table of contents.
- Every candidate name, running mate and ballot title was found on a 2026 general election county sample ballot. Every contest is covered by at least one:

| Sample ballot | Contests checked |
|---|---|
| [Jefferson County](https://www.jeffco.us/DocumentCenter/View/59222/2026-GEN-Sample-Ballot-PDF) (JEFFCO SAMPLE 2026-09-30) | Statewide offices, CD 1, 2, 6, 7, SBOE 1 and 7, CU Regent 2, 6, 7, all 14 measures |
| [Larimer County](https://www.larimer.gov/sites/default/files/2026ge-larimer-county-sample-ballot.pdf) | Statewide offices, CD 2, 4, 8, CU Regent 2, all 14 measures |
| [El Paso County](https://epc-assets.elpasoco.com/wp-content/uploads/sites/5/SampleBallot_EN_Prod.pdf) | Statewide offices, CD 4, 5, 7, SBOE 7, CU Regent 7, all 14 measures |
| [Pueblo County, composite](https://county.pueblo.org/sites/default/files/2026-10/EVERYTHING%20v1r_0.pdf) | Statewide offices, CD 3, SBOE 3, all 14 measures |

Notes:
- The match ignores spacing and punctuation, because the PDFs' extracted text loses some of both. It confirms each name and title is on the ballot, not its order; order is checked by the script against the lot drawing.
- The El Paso PDF uses a shifted font encoding (every character 29 code points low). Decoded, it matches, except that curly apostrophes don't decode; the text on each side of every apostrophe matches.
- Party labels come from the SOS list (spec section 5.1, rule 2). Ballots print them shorter ("Republican"), so they were not compared.

# co-county-clerks.json

The county clerk table (BALLOTVIEW_SPEC.md section 5.2), built 2026-11-29. It was generated once; no build script is committed.

Sources:
- `name` and `clerk_url`: the county list on the SOS [county election offices page](https://www.coloradosos.gov/pubs/elections/Resources/CountyElectionOffices.html), links as listed there.
- Keys: county FIPS codes from the [Census 2020 county code file](https://www2.census.gov/geo/docs/reference/codes2020/cou/st08_co_cou2020.txt), joined by county name. All 64 names matched.

Clerk link check: each link was requested once by a script. 39 returned HTTP 200 (their page content was not reviewed beyond the title). These 25 refused the request with HTTP 403 and are **not checked**; open them in a browser:
Chaffee, Conejos, Costilla, Crowley, Dolores, Gilpin, Hinsdale, Jackson, Kiowa, Kit Carson, Larimer, Las Animas, Lincoln, Mineral, Moffat, Morgan, Otero, Phillips, Pueblo, Rio Grande, Saguache, San Juan, Sedgwick, Washington, Weld.

`sample_ballot_url` is set only where a county-wide page or document for the 2026 general election was found: Adams, Archuleta, El Paso, Fremont, Jefferson, Larimer, Ouray, Pitkin, Pueblo, Routt. El Paso, Jefferson, Larimer and Pueblo are the sample ballots used to check the contest file above.

It is `null` for the other 54, and the page then links to `clerk_url`. **`null` means none was confirmed, not that the county has none.** The search covered only links on the pages that loaded. Custer, Logan, Montrose and Teller showed separate files by ballot style or area. Delta, Mesa and Prowers had candidate pages whose ballot content could not be confirmed.
