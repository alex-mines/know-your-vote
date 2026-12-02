"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { storageAvailable, useProfile } from "@/lib/profileStore";
import { BALLOT_ROUTE, DASHBOARD_ROUTE, PROFILE_ROUTE, resolveRoute } from "@/lib/routing";
import { bindSavedToProfile } from "@/lib/savedStore";

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { status, ready } = useProfile();
  const [storageOk, setStorageOk] = useState<boolean | null>(null);

  useEffect(() => {
    setStorageOk(storageAvailable());
  }, []);

  // Bound here, not on the Ballot View page: "Clear all my data" runs on /profile, and the saved list must
  // be removed then too (BALLOTVIEW_SPEC.md section 8.4, step 4).
  useEffect(() => bindSavedToProfile(), []);

  const redirect = ready ? resolveRoute(pathname, status) : null;

  useEffect(() => {
    if (redirect) router.replace(redirect);
  }, [redirect, router]);

  if (storageOk === false) {
    return (
      <main className="page">
        <h1>Browser storage is required</h1>
        <p role="alert" className="error">
          Know Your Vote CO saves your answers in your browser. Storage is blocked or full. Allow site data or free some
          space, then reload this page.
        </p>
      </main>
    );
  }

  const blocked = !ready || storageOk === null || redirect !== null;

  return (
    <>
      <header className="nav">
        <strong>Know Your Vote CO</strong>
        {ready && status === "complete" && (
          <nav aria-label="Main">
            <Link href={BALLOT_ROUTE}>Ballot</Link>
            <Link href={DASHBOARD_ROUTE}>Dashboard</Link>
            <Link href={PROFILE_ROUTE}>Profile</Link>
          </nav>
        )}
      </header>
      <main className="page">{blocked ? <p>Loading...</p> : children}</main>
    </>
  );
}
