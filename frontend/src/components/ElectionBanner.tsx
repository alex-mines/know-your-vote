// BALLOTVIEW_SPEC.md section 8.9. The text is final; the list shows no results.
export const BANNER_TEXT =
  "This is the ballot for the November 3, 2026 general election. The election has already taken place.";

export function ElectionBanner() {
  return <p className="notice">{BANNER_TEXT}</p>;
}
