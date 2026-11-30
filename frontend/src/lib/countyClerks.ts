import raw from "@/content/co-county-clerks.json";

// The county clerk table (BALLOTVIEW_SPEC.md sections 5.2 and 8.8). shared/contests/co-county-clerks.json
// is the source; scripts/sync-contests.mjs copies it into src/content/.
export const COUNTY_DIRECTORY_URL = "https://www.coloradosos.gov/pubs/elections/Resources/CountyElectionOffices.html";

export interface CountyClerk {
  name: string;
  clerk_url: string;
  sample_ballot_url: string | null;
}

const TABLE: Record<string, CountyClerk> = raw;

/**
 * The county's name for the link text and where the link goes: its sample ballot, else its clerk, else
 * (a county missing from the table) the SOS directory under the profile's county name.
 */
export function sampleBallotLink(countyFips: string, countyName: string): { name: string; url: string } {
  const county = Object.hasOwn(TABLE, countyFips) ? TABLE[countyFips] : null;
  if (!county) return { name: countyName, url: COUNTY_DIRECTORY_URL };
  return { name: county.name, url: county.sample_ballot_url ?? county.clerk_url };
}
