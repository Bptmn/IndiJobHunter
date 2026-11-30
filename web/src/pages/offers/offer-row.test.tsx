import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { Schemas } from "@/api/client";
import { TooltipProvider } from "@/components/ui/tooltip";
import { en as messages } from "@/i18n/en";
import { OfferRow } from "@/pages/offers/offer-row";

const offer: Schemas["InboxOffer"] = {
  offer_id: "offer-1",
  title: "AI engineer",
  score: 72,
  published_at: new Date().toISOString(),
  sources: ["codeur"],
  client: null,
  daily_rate_min: null,
  daily_rate_max: null,
  budget_min: null,
  budget_max: null,
  duration: null,
  remote_policy: "full_remote",
  tracking: "to_review",
  is_new: true,
  archived: false,
};

function renderRow(row: Schemas["InboxOffer"]) {
  render(
    <TooltipProvider>
      <OfferRow offer={row} selected={false} onSelect={() => {}} />
    </TooltipProvider>,
  );
}

describe("an offer in the list", () => {
  it("is marked new while it was found today and not opened", () => {
    renderRow(offer);
    expect(screen.getByRole("button", { name: new RegExp(`${messages.offers.newOffer} AI engineer`) })).toBeTruthy();
  });

  it("shows the duration in the offer's own words, not its bucket", () => {
    renderRow({ ...offer, duration: "1 to 3 months", mission_duration: "intermediate" });
    expect(screen.getByText("1 to 3 months")).toBeTruthy();
    expect(screen.queryByText(messages.offers.durations.intermediate)).toBeNull();
  });

  it("shows the bucket, in the interface's language, when the offer words no duration", () => {
    renderRow({ ...offer, duration: null, mission_duration: "long" });
    expect(screen.getByText(messages.offers.durations.long)).toBeTruthy();
  });

  it("shows its status in the archive, which holds every status, and only there", () => {
    renderRow({ ...offer, tracking: "interested", archived: true });
    expect(screen.getByText(messages.trackingStatus.interested)).toBeTruthy();
  });

  it("leaves its status to its tab when it is not archived", () => {
    renderRow({ ...offer, tracking: "interested" });
    expect(screen.queryByText(messages.trackingStatus.interested)).toBeNull();
  });

  it("carries no mark once opened", () => {
    renderRow({ ...offer, is_new: false });
    expect(screen.queryByText(messages.offers.newOffer)).toBeNull();
  });
});
