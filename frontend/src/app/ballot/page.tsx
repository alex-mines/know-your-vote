"use client";

import Link from "next/link";
import { useProfile } from "@/lib/profileStore";

export default function Ballot() {
  const { profile } = useProfile();
  return (
    <div className="stack">
      <h1>Your ballot</h1>
      <p>This page is a placeholder. The Ballot View module reads the saved profile location to build your ballot.</p>
      {profile && (
        <p>
          Location: {profile.location.county_name} County, congressional district {profile.location.districts.congressional}.
        </p>
      )}
      <Link href="/profile">Open your profile</Link>
    </div>
  );
}
