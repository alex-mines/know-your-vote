import type { ProfileStatus } from "./types";

export const BALLOT_ROUTE = "/ballot";
export const WELCOME_ROUTE = "/welcome";
export const PROFILE_ROUTE = "/profile";
export const DASHBOARD_ROUTE = "/dashboard";

export function resolveRoute(pathname: string, status: ProfileStatus): string | null {
  const complete = status === "complete";
  if (pathname === "/") return complete ? BALLOT_ROUTE : null;
  if (pathname === WELCOME_ROUTE) return null;
  return complete ? null : WELCOME_ROUTE;
}
