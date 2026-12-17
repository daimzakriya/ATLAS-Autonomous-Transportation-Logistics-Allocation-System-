import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { navFor } from "../layouts/AppShell";
import { Status } from "../components/ui";

const can = (perms: string[]) => (p: string) => perms.includes(p);

describe("role-aware navigation", () => {
  it("shows a dispatcher operations items but not finance or fleet management-only pages", () => {
    const items = navFor("CARRIER", can(["analytics:read", "tracking:read", "dispatch:read", "shipments:read", "incidents:read", "fleet:read"])).map((i) => i.label);
    expect(items).toContain("Control tower");
    expect(items).toContain("Dispatch");
    expect(items).not.toContain("Finance");
    expect(items).not.toContain("Customers");
  });
  it("gives shippers their own menu", () => {
    const items = navFor("SHIPPER", can(["shipments:create", "freight:publish", "billing:read"])).map((i) => i.label);
    expect(items).toEqual(["Dashboard", "Create shipment", "My shipments", "Quotations", "Invoices", "Disputes", "Settings"]);
  });
  it("shows nothing for unknown organisation types", () => {
    expect(navFor(undefined, () => true)).toEqual([]);
  });
});

describe("status badge", () => {
  it("renders a readable, colour-coded status", () => {
    render(<Status value="INCIDENT_REPORTED" />);
    const el = screen.getByText("Incident reported");
    expect(el.className).toContain("bg-red-50");
  });
});
