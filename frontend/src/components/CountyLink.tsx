import { sampleBallotLink } from "@/lib/countyClerks";

// BALLOTVIEW_SPEC.md section 8.8.
export function CountyLink({ countyFips, countyName }: { countyFips: string; countyName: string }) {
  const { name, url } = sampleBallotLink(countyFips, countyName);
  return (
    <p>
      Local races and measures are not in this app. See{" "}
      <a href={url} target="_blank" rel="noreferrer">
        {name} County&apos;s sample ballot
      </a>
      .
    </p>
  );
}
