// The AllSides attribution, copied from backend/data/source_lean.json because Next.js does not resolve files
// outside frontend/. leanAttribution.test.ts keeps the two equal.
export const ALLSIDES_ATTRIBUTION =
  "AllSides Media Bias Ratings by AllSides.com are licensed under a Creative Commons Attribution-NonCommercial 4.0 International License (https://creativecommons.org/licenses/by-nc/4.0/). These ratings may be used for research or noncommercial purposes with attribution.";
export const ALLSIDES_RATINGS_URL = "https://www.allsides.com/media-bias/media-bias-ratings";
export const ALLSIDES_LICENSE_URL = "https://creativecommons.org/licenses/by-nc/4.0/";

export const LEAN_LABELS: Record<string, string> = {
  left: "Left",
  lean_left: "Lean left",
  center: "Center",
  lean_right: "Lean right",
  right: "Right",
  unrated: "Not rated",
};
