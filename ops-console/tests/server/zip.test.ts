import { describe, expect, it } from "vitest";
import { buildStoredZip, sha256Hex } from "../../src/server/zip";
import { resolveClientId } from "../../src/server/resubmit";

describe("zip store", () => {
  it("builds a readable store-method zip", async () => {
    const buf = buildStoredZip([
      { name: "CLT-1.json", data: Buffer.from('{"client_id":"CLT-1"}', "utf8") },
    ]);
    expect(buf.readUInt32LE(0)).toBe(0x04034b50);
    expect(sha256Hex(buf)).toHaveLength(64);
    // Central directory signature exists near the end.
    expect(buf.includes(Buffer.from([0x50, 0x4b, 0x01, 0x02]))).toBe(true);
  });
});

describe("resolveClientId", () => {
  it("prefers entry clientId", () => {
    expect(
      resolveClientId({ clientId: "CLT-9", fileName: "x.json", payload: '{"client_id":"no"}' }),
    ).toBe("CLT-9");
  });

  it("falls back to fileName then payload", () => {
    expect(resolveClientId({ clientId: null, fileName: "CLT-2.json", payload: null })).toBe(
      "CLT-2",
    );
    expect(
      resolveClientId({
        clientId: null,
        fileName: null,
        payload: '{"client_id":"CLT-3"}',
      }),
    ).toBe("CLT-3");
  });
});
