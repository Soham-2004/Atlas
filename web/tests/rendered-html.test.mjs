import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";
import test from "node:test";

test("keeps the workspace controls and API boundaries", async () => {
  const page = await readFile(new URL("../app/page.tsx", import.meta.url), "utf8");
  const layout = await readFile(new URL("../app/layout.tsx", import.meta.url), "utf8");
  const route = await readFile(new URL("../app/api/control-room/route.ts", import.meta.url), "utf8");
  const graphRoute = await readFile(new URL("../app/api/graph-runtime/route.ts", import.meta.url), "utf8");
  const schema = await readFile(new URL("../db/schema.ts", import.meta.url), "utf8");
  assert.match(page, /\/api\/control-room/);
  assert.match(page, /<b>Atlas<\/b>/);
  assert.match(layout, /Atlas · Agentic Project Manager/);
  assert.match(page, /Run next change/);
  assert.match(page, /Create synthetic project/);
  assert.match(page, /Delete project/);
  assert.match(page, /Approve new plan/);
  assert.match(page, /Run graph/);
  assert.match(page, /Execution trace/);
  assert.match(page, /Approve and resume/);
  assert.match(page, /Demo focus/);
  assert.match(page, /Three-minute demo/);
  assert.match(page, /Press Esc to exit/);
  assert.match(route, /cloudflare-d1/);
  assert.match(route, /No proposal is awaiting manager approval/);
  assert.match(route, /Resolve the current proposal before injecting another event/);
  assert.match(route, /demo-project-atlas/);
  assert.match(route, /Nova Launch is the protected demo project/);
  assert.match(schema, /control_room_states/);
  assert.match(schema, /idx_control_room_actions_action_id/);
  assert.match(graphRoute, /APM_RUNTIME_URL/);
  assert.match(graphRoute, /\/runs\/\$\{encodeURIComponent\(payload.event_id\)\}\/decision/);
  assert.doesNotMatch(page, /Browser simulation|executable graph remains unchanged|codex-preview/);
});

test("ships evaluation artifacts and removes starter assets", async () => {
  const packageJson = await readFile(new URL("../package.json", import.meta.url), "utf8");
  const report = JSON.parse(
    await readFile(new URL("../public/evaluation-report.json", import.meta.url), "utf8"),
  );
  const demo = JSON.parse(
    await readFile(new URL("../public/demo-snapshot.json", import.meta.url), "utf8"),
  );
  assert.doesNotMatch(packageJson, /react-loading-skeleton/);
  assert.equal(report.episodes, 30);
  assert.equal(report.quality_claim_allowed, false);
  assert.equal(demo.synthetic, true);
  assert.equal(demo.project.title, "Nova Launch");
  await access(new URL("../public/og.png", import.meta.url));
  await access(new URL("../public/synthetic-event-pack.json", import.meta.url));
  await access(new URL("../drizzle/0000_woozy_firebrand.sql", import.meta.url));
  await assert.rejects(access(new URL("../app/_sites-preview", import.meta.url)));
});

test("the downloadable starting plan matches the project shown on screen", async () => {
  const snapshot = async (file) => JSON.parse(
    await readFile(new URL(`../${file}.json`, import.meta.url), "utf8"),
  );
  assert.deepEqual(await snapshot("app/demo-snapshot"), await snapshot("public/starting-plan"));
});
