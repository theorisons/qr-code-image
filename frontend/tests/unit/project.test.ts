import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { describe, it } from "node:test";

import { API_URL } from "../../lib/api.ts";

const { scripts, dependencies } = JSON.parse(
  readFileSync(new URL("../../package.json", import.meta.url), "utf8"),
) as { scripts: Record<string, string>; dependencies: Record<string, string> };

describe("project setup", () => {
  it("uses Next.js 16", () => {
    assert.match(dependencies.next, /^16\./);
  });

  for (const name of ["dev", "start"]) {
    it(`binds "${name}" to 127.0.0.1:3765`, () => {
      assert.match(scripts[name], / -H 127\.0\.0\.1 -p 3765$/);
    });
  }

  for (const name of ["dev", "build", "start"]) {
    it(`turns telemetry off for "${name}"`, () => {
      assert.match(scripts[name], /^NEXT_TELEMETRY_DISABLED=1 /);
    });
  }

  it("calls the local backend by default", () => {
    assert.equal(API_URL, "http://127.0.0.1:8765");
  });
});
