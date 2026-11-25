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
- Every candidate name and all 14 ballot titles match the Jefferson County 2026 general election sample ballot for the contests on it (all statewide contests, CD 1, 2, 6, 7, SBOE 1 and 7, CU Regent 2, 6, 7).
- Still to check by a person: CD 3, 4, 5, 8 and SBOE 3 against a sample ballot from those districts.
