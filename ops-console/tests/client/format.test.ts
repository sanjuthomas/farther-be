import { describe, expect, it } from "vitest";
import { formatAge, shortPath, toneForLag } from "../../src/client/format";

describe("formatAge", () => {
  it("handles null", () => {
    expect(formatAge(null)).toBe("—");
  });

  it("formats seconds minutes hours", () => {
    expect(formatAge(45)).toBe("45s");
    expect(formatAge(125)).toBe("2m 5s");
    expect(formatAge(3725)).toBe("1h 2m");
  });
});

describe("shortPath", () => {
  it("keeps the last two segments", () => {
    expect(shortPath("/farther-feed/landing/client-portfolio.zip")).toBe(
      "landing/client-portfolio.zip",
    );
  });
});

describe("toneForLag", () => {
  it("classifies lag bands", () => {
    expect(toneForLag(0)).toBe("ok");
    expect(toneForLag(10)).toBe("warn");
    expect(toneForLag(50)).toBe("bad");
  });
});
