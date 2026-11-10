import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { GeocodeError, geocode } from "@/lib/api";
import { LOCATION } from "@/lib/__tests__/helpers";
import { AddressForm } from "../AddressForm";

vi.mock("@/lib/api", async (original) => ({ ...(await original<typeof import("@/lib/api")>()), geocode: vi.fn() }));
const geocodeMock = vi.mocked(geocode);

beforeEach(() => {
  geocodeMock.mockReset();
});

async function submit(text = "123 Main St, Denver, CO") {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText(/street address/i), text);
  await user.click(screen.getByRole("button", { name: "Continue" }));
  return user;
}

describe("AddressForm", () => {
  it("disables Continue until an address is typed", () => {
    render(<AddressForm onResolved={() => {}} />);
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled();
  });

  it("resolves, passes only the location up, and clears the typed address", async () => {
    geocodeMock.mockResolvedValue(LOCATION);
    const onResolved = vi.fn();
    render(<AddressForm onResolved={onResolved} />);
    await submit();
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith(LOCATION));
    expect(screen.getByLabelText(/street address/i)).toHaveValue("");
  });

  it("shows the not-in-Colorado message and stays on the form for editing", async () => {
    geocodeMock.mockRejectedValue(new GeocodeError("NOT_IN_CO"));
    const onResolved = vi.fn();
    render(<AddressForm onResolved={onResolved} />);
    await submit("1 Main St, Austin, TX");
    expect(await screen.findByRole("alert")).toHaveTextContent("This address is not in Colorado.");
    expect(onResolved).not.toHaveBeenCalled();
    expect(screen.getByLabelText(/street address/i)).toHaveValue("1 Main St, Austin, TX");
    expect(screen.queryByRole("button", { name: "Retry" })).not.toBeInTheDocument();
  });

  it("shows the no-match message", async () => {
    geocodeMock.mockRejectedValue(new GeocodeError("NO_MATCH"));
    render(<AddressForm onResolved={() => {}} />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not find that address. Check the spelling and try again.");
  });

  it("shows a Retry button on service errors and retries the same address", async () => {
    geocodeMock.mockRejectedValueOnce(new GeocodeError("SERVICE_ERROR")).mockResolvedValueOnce(LOCATION);
    const onResolved = vi.fn();
    render(<AddressForm onResolved={onResolved} />);
    const user = await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("The address service is not available. Try again.");
    await user.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(onResolved).toHaveBeenCalledWith(LOCATION));
    expect(geocodeMock).toHaveBeenCalledTimes(2);
    expect(geocodeMock).toHaveBeenLastCalledWith("123 Main St, Denver, CO");
  });

  it("treats unexpected errors as service errors", async () => {
    geocodeMock.mockRejectedValue(new Error("boom"));
    render(<AddressForm onResolved={() => {}} />);
    await submit();
    expect(await screen.findByRole("alert")).toHaveTextContent("The address service is not available");
  });
});
