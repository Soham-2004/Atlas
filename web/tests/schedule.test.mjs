import test from "node:test";
import assert from "node:assert/strict";
import { shortDate, initialTarget, datePair, dateDelta } from "../app/schedule.ts";

test("calendar dates remain the same west of UTC", () => {
  process.env.TZ = "America/Edmonton";
  assert.equal(shortDate("2026-09-19"), "Sep 19");
  assert.equal(shortDate(null), "Unscheduled");
});

test("the same delay is shown before and after the manager commits", () => {
  const before = datePair("2026-09-19", 2, false);
  assert.deepEqual(before, { from: "2026-09-19", to: "2026-09-21" });
  assert.deepEqual(datePair("2026-09-21", 2, true), before);
});

test("an earlier date can cross a year boundary", () => {
  assert.equal(datePair("2027-01-01", -2, false).to, "2026-12-30");
  assert.equal(dateDelta("2027-01-01", "2026-12-30"), -2);
});

test("reset recovers the original deadline for a copied project", () => {
  assert.equal(initialTarget("2026-10-14", "2026-09-18", "2026-09-19"), "2026-10-15");
});
