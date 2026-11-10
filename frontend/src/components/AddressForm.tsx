"use client";

import { useState } from "react";
import { GEOCODE_MESSAGES, GeocodeError, geocode } from "@/lib/api";
import type { ProfileLocation } from "@/lib/types";

interface Props {
  onResolved: (location: ProfileLocation) => void;
  submitLabel?: string;
}

export function AddressForm({ onResolved, submitLabel = "Continue" }: Props) {
  const [address, setAddress] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<{ code: keyof typeof GEOCODE_MESSAGES } | null>(null);

  async function submit() {
    if (busy || address.trim().length < 3) return;
    setBusy(true);
    setError(null);
    try {
      const location = await geocode(address.trim());
      setAddress("");
      onResolved(location);
    } catch (caught) {
      setError({ code: caught instanceof GeocodeError ? caught.code : "SERVICE_ERROR" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <form
      className="stack"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <label htmlFor="address-input">Colorado street address, city and ZIP</label>
      <input
        id="address-input"
        name="address"
        autoComplete="street-address"
        placeholder="1437 Bannock St, Denver, CO 80202"
        value={address}
        maxLength={200}
        onChange={(event) => setAddress(event.target.value)}
      />
      <p className="hint">We use your address once to find your districts. We do not save it.</p>
      {error && (
        <p role="alert" className="error">
          {GEOCODE_MESSAGES[error.code]}
        </p>
      )}
      <div className="row">
        <button type="submit" className="primary" disabled={busy || address.trim().length < 3}>
          {busy ? "Looking up..." : submitLabel}
        </button>
        {error?.code === "SERVICE_ERROR" && (
          <button type="button" onClick={() => void submit()} disabled={busy}>
            Retry
          </button>
        )}
      </div>
    </form>
  );
}
