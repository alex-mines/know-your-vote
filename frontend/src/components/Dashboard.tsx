"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { TitleTable } from "./BallotItem";
import { CountyLink } from "./CountyLink";
import { ElectionBanner } from "./ElectionBanner";
import { SummaryPanel } from "./SummaryPanel";
import { getContest, groupContests } from "@/lib/contests";
import { clearDraft, useProfile } from "@/lib/profileStore";
import { BALLOT_ROUTE, WELCOME_ROUTE } from "@/lib/routing";
import { useSavedContests } from "@/lib/savedStore";
import type { Contest, Profile } from "@/lib/types";

// The Dashboard (BALLOTVIEW_SPEC.md section 8.10). Reads the saved list and the profile, writes neither
// (section 6, contract 4). "Export PDF" prints the page; the print stylesheet in globals.css hides the
// navigation and buttons, and the browser's "Save as PDF" makes the file.
export function Dashboard() {
  const { profile, ready } = useProfile();
  if (!ready) return <p>Loading your dashboard...</p>;
  // The route guard redirects (SPEC.md section 10).
  if (!profile) return null;
  return <DashboardView profile={profile} />;
}

function DashboardView({ profile }: { profile: Profile }) {
  const router = useRouter();
  const saved = useSavedContests();
  const contests = saved.ids.map(getContest).filter((c): c is Contest => c !== null);
  const { location } = profile;

  function redo() {
    clearDraft();
    router.push(WELCOME_ROUTE);
  }

  return (
    <div className="stack ballot dashboard">
      <h1>Your dashboard</h1>
      <ElectionBanner />
      <p>
        {location.county_name} County, congressional district {location.districts.congressional}.
      </p>
      <div className="row no-print">
        <button type="button" className="primary" disabled={contests.length === 0} onClick={() => window.print()}>
          Export PDF
        </button>
        <button type="button" onClick={redo}>
          Redo survey
        </button>
      </div>

      <section aria-labelledby="saved-heading">
        <h2 id="saved-heading">Saved ballot items</h2>
        {!saved.ready ? (
          <p>Loading your saved items...</p>
        ) : contests.length === 0 ? (
          <p>
            You have not saved any ballot items. <Link href={BALLOT_ROUTE}>Open your ballot</Link> and press Save on
            the items you want to keep here.
          </p>
        ) : (
          <>
            <p role="status">
              {contests.length} saved. <Link href={BALLOT_ROUTE} className="no-print">Change on your ballot</Link>
            </p>
            {groupContests(contests).map((group) => (
              <section key={group.id} aria-labelledby={`saved-${group.id}`}>
                <h3 id={`saved-${group.id}`}>{group.label}</h3>
                <ul className="ballot-list">
                  {group.contests.map((contest) => (
                    <SavedItem key={contest.id} contest={contest} />
                  ))}
                </ul>
              </section>
            ))}
          </>
        )}
      </section>

      <section className="card" aria-labelledby="alignment-heading">
        <h2 id="alignment-heading">Your alignment summary</h2>
        <SummaryPanel answers={profile.answers} topics={profile.topics} />
      </section>

      <CountyLink countyFips={location.county_fips} countyName={location.county_name} />
    </div>
  );
}

/** Official text in full, never clamped, so the printed page has all of it (section 5.1, rule 7). */
function SavedItem({ contest }: { contest: Contest }) {
  return (
    <li className="card saved-item">
      <h4>
        <Link href={`/ballot/${contest.id}`}>{contest.title}</Link>
      </h4>
      {contest.type === "candidate" ? (
        <ul className="candidates">
          {contest.candidates.map((candidate) => (
            <li key={candidate.id}>
              {candidate.running_mate ? `${candidate.name} and ${candidate.running_mate}` : candidate.name}
              {", "}
              {candidate.party}
            </li>
          ))}
        </ul>
      ) : (
        <>
          <p className="ballot-title">{contest.ballot_title}</p>
          {contest.ballot_title_table && <TitleTable table={contest.ballot_title_table} />}
        </>
      )}
    </li>
  );
}
