import { describe, expect, it } from "vitest";
import { km, label, money } from "../lib/format";

describe("format helpers", () => {
  it("formats PKR without floating point noise", () => {
    expect(money("230000.00")).toBe("PKR 230,000");
    expect(money(null)).toBe("—");
  });
  it("labels enum values for humans", () => {
    expect(label("AWAITING_ASSIGNMENT")).toBe("Awaiting assignment");
  });
  it("converts metres to km", () => {
    expect(km(1183456)).toBe("1,183 km");
  });
});
