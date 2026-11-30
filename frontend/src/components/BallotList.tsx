"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { BallotFilter, type FilterValue } from "./BallotFilter";
import { BallotItem } from "./BallotItem";
import { CountyLink } from "./CountyLink";
import { ElectionBanner } from "./ElectionBanner";
import { congressionalDistrictFound, contestsFor, groupContests } from "@/lib/contests";
import { StorageUnavailableError, useProfile } from "@/lib/profileStore";
import { useResearched } from "@/lib/researched";
import { PROFILE_ROUTE } from "@/lib/routing";
import { saveContest, unsaveContest, useSavedContests } from "@/lib/savedStore";
import type { ProfileLocation } from "@/lib/types";

// The Ballot View (BALLOTVIEW_SPEC.md section 8.2). The ballot is resolved in the browser; the only
// requests are the badge lookups, which send a contest ID and nothing about the user.
export function BallotList() {
  const { profile, ready } = useProfile();
  if (!ready) return <p>Loading your ballot...</p>;
  // The route guard redirects (SPEC.md section 10).
  if (!profile) return null;
  return <Ballot location={profile.location} />;
}

const SAVE_ERROR = "Your browser could not save your list. Free some storage space and try again.";

function Ballot({ location }: { location: ProfileLocation }) {
  const [filter, setFilter] = useState<FilterValue>("all");
  const [error, setError] = useState<string | null>(null);
  const saved = useSavedContests();
  const contests = useMemo(() => contestsFor(location.districts), [location.districts]);
  const researched = useResearched(contests.map((c) => c.id));
  const districtFound = congressionalDistrictFound(location.districts);
  const groups = groupContests(contests).filter((g) => filter === "all" || g.id === filter);
  const savedIds = new Set(saved.ids);

  function toggle(id: string) {
    try {
      if (savedIds.has(id)) unsaveContest(id);
      else saveContest(id);
      setError(null);
    } catch (caught) {
      if (!(caught instanceof StorageUnavailableError)) throw caught;
      setError(SAVE_ERROR);
    }
  }

  return (
    <div className="stack ballot">
      <h1>Your ballot</h1>
      <ElectionBanner />
      {districtFound ? (
        <p>
          {location.county_name} County, congressional district {location.districts.congressional}.{" "}
          <Link href={PROFILE_ROUTE}>Change address</Link>
        </p>
      ) : (
        <p role="alert" className="notice">
          We could not find your congressional district. <Link href={PROFILE_ROUTE}>Check your address on your profile.</Link>
        </p>
      )}
      <BallotFilter value={filter} onChange={setFilter} />
      {saved.ready && <p role="status">{saved.ids.length} saved</p>}
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      {groups.map((group) => (
        <section key={group.id} aria-labelledby={`group-${group.id}`}>
          <h2 id={`group-${group.id}`}>{group.label}</h2>
          <ul className="ballot-list">
            {group.contests.map((contest) => (
              <BallotItem
                key={contest.id}
                contest={contest}
                saved={savedIds.has(contest.id)}
                researched={researched.has(contest.id)}
                onToggleSave={() => toggle(contest.id)}
              />
            ))}
          </ul>
        </section>
      ))}
      <CountyLink countyFips={location.county_fips} countyName={location.county_name} />
    </div>
  );
}
