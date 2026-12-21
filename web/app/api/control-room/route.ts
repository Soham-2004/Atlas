import { initialTarget } from "../../schedule";
import { desc, eq, like } from "drizzle-orm";
import demoJson from "../../demo-snapshot.json";
import { getChatGPTUser } from "../../chatgpt-auth";
import { ensureControlRoomSchema, getDb } from "../../../db";
import { controlRoomActions, controlRoomStates } from "../../../db/schema";

export const runtime = "edge";

const DEFAULT_PROJECT_ID = "demo-project-atlas";
const DEFAULT_PROJECT_TITLE = "Nova Launch";

type DemoState = typeof demoJson & {
  pending_approval: typeof demoJson.pending_approval & { status: string };
};

type ActionPayload = {
  action?: "approve" | "edit" | "reject" | "reset" | "inject" | "create" | "delete";
  action_id?: string;
  expected_revision?: number;
  project_id?: string;
  title?: string;
  objective?: string;
  target?: string;
  target_after?: string;
  event_kind?: "early_completion" | "duration_overrun" | "team_departure" | "license_expiry" | "scope_change";
};

const eventConfig = {
  early_completion: { delta: -2, label: "Critical implementation finished two days early" },
  duration_overrun: { delta: 2, label: "Security validation needs two extra days" },
  team_departure: { delta: 3, label: "Assigned reviewer became unavailable" },
  license_expiry: { delta: 2, label: "Required test licence expires before deployment" },
  scope_change: { delta: 4, label: "Manager added an audit export requirement" },
} as const;

function addDays(value: string, delta: number) {
  const date = new Date(`${value}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + delta);
  return date.toISOString().slice(0, 10);
}

function cloneInitial(projectId = DEFAULT_PROJECT_ID, title?: string, objective?: string, target?: string): DemoState {
  const state = structuredClone(demoJson) as DemoState;
  const nextTarget = target ?? state.project.target;
  const delta = dayDelta(state.project.target, nextTarget);
  state.project = {
    ...state.project,
    id: projectId,
    title: title?.trim() || state.project.title,
    objective: objective?.trim() || state.project.objective,
    target: nextTarget,
  };
  state.work_items = state.work_items.map((item) => ({
    ...item,
    target: item.target ? addDays(item.target, delta) : null,
  }));
  state.versions = state.versions.map((version) => ({ ...version, target: addDays(version.target, delta) }));
  state.pending_approval.target_before = nextTarget;
  state.pending_approval.target_after = addDays(nextTarget, 2);
  state.pending_approval.operations = state.pending_approval.operations.map((operation) => {
    if (operation.operation === "set_project_target" || operation.operation === "update_target") return {
      operation: operation.operation,
      operation_id: operation.operation_id,
      reason: operation.reason,
      target_date: state.pending_approval.target_after,
    };
    return operation;
  });
  return state;
}

function dayDelta(before: string, after: string) {
  const start = Date.parse(`${before}T00:00:00Z`);
  const end = Date.parse(`${after}T00:00:00Z`);
  return Math.round((end - start) / 86_400_000);
}

function isIsoDate(value: string | undefined): value is string {
  return Boolean(value && /^\d{4}-\d{2}-\d{2}$/.test(value) && !Number.isNaN(Date.parse(`${value}T00:00:00Z`)));
}

function validProjectId(value: string | undefined | null) {
  return value?.startsWith("demo-") ? value : DEFAULT_PROJECT_ID;
}

async function readState(projectId = DEFAULT_PROJECT_ID) {
  await ensureControlRoomSchema();
  const db = getDb();
  let [row] = await db.select().from(controlRoomStates).where(eq(controlRoomStates.projectId, projectId)).limit(1);
  if (!row) {
    const fallbackId = projectId === DEFAULT_PROJECT_ID ? DEFAULT_PROJECT_ID : projectId;
    await db.insert(controlRoomStates).values({ projectId: fallbackId, stateJson: JSON.stringify(cloneInitial(fallbackId)) }).onConflictDoNothing();
    [row] = await db.select().from(controlRoomStates).where(eq(controlRoomStates.projectId, fallbackId)).limit(1);
  }
  if (!row) throw new Error("Control-room state could not be initialized.");
  const state = JSON.parse(row.stateJson) as DemoState;
  if (projectId === DEFAULT_PROJECT_ID && state.project.title !== DEFAULT_PROJECT_TITLE) {
    state.project.title = DEFAULT_PROJECT_TITLE;
    const revision = row.revision + 1;
    const updatedAt = new Date().toISOString();
    const stateJson = JSON.stringify(state);
    await db.update(controlRoomStates).set({ stateJson, revision, updatedAt }).where(eq(controlRoomStates.projectId, projectId));
    return { db, row: { ...row, stateJson, revision, updatedAt }, state };
  }
  return { db, row, state };
}

async function listProjects(db: ReturnType<typeof getDb>) {
  const rows = await db.select().from(controlRoomStates).where(like(controlRoomStates.projectId, "demo-%"));
  return rows.filter((row) => row.projectId !== "demo-reporting-api").map((row) => {
    const state = JSON.parse(row.stateJson) as DemoState;
    return {
      project_id: row.projectId,
      title: state.project.title,
      target: state.project.target,
      status: state.pending_approval.status === "awaiting_manager" ? "decision_required" : state.project.status,
      revision: row.revision,
    };
  }).sort((left, right) => left.project_id === DEFAULT_PROJECT_ID ? -1 : right.project_id === DEFAULT_PROJECT_ID ? 1 : left.title.localeCompare(right.title));
}

function response(state: DemoState, revision: number, extra: Record<string, unknown> = {}) {
  return Response.json({
    data: state,
    revision,
    persistence: "cloudflare-d1",
    execution_boundary: "The web control API mirrors deterministic approval contracts. The Python LangGraph runtime remains canonical and runs offline.",
    ...extra,
  });
}

export async function GET(request: Request) {
  try {
    const projectId = validProjectId(new URL(request.url).searchParams.get("project_id"));
    const { db, row, state } = await readState(projectId);
    const actions = await db.select().from(controlRoomActions).where(eq(controlRoomActions.projectId, projectId)).orderBy(desc(controlRoomActions.id)).limit(20);
    return response(state, row.revision, { actions, project_id: projectId, projects: await listProjects(db) });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Control-room state is unavailable.";
    return Response.json({ error: message }, { status: 500 });
  }
}

export async function POST(request: Request) {
  try {
    const payload = (await request.json()) as ActionPayload;
    const actionId = payload.action_id?.trim() || crypto.randomUUID();
    if (!payload.action) return Response.json({ error: "action is required" }, { status: 400 });

    const user = await getChatGPTUser();
    const actor = user?.userId ?? "local-synthetic-manager";
    const projectId = validProjectId(payload.project_id);
    const { db, row, state } = await readState(projectId);
    const [seen] = await db.select().from(controlRoomActions).where(eq(controlRoomActions.actionId, actionId)).limit(1);
    if (seen) return response(state, row.revision, { duplicate: true, project_id: projectId, projects: await listProjects(db) });

    if (payload.expected_revision !== undefined && payload.expected_revision !== row.revision) {
      return Response.json({ error: "This plan changed in another tab. Refresh before deciding." }, { status: 409 });
    }
    if (payload.action === "create") {
      if (!payload.title?.trim()) return Response.json({ error: "A project title is required." }, { status: 400 });
      if (!isIsoDate(payload.target)) return Response.json({ error: "A valid target date is required." }, { status: 400 });
      const createdProjectId = `demo-${actionId.replaceAll("-", "").slice(0, 16)}`;
      const created = cloneInitial(
        createdProjectId,
        payload.title,
        payload.objective || `Deliver ${payload.title.trim()} through supervised project changes.`,
        payload.target,
      );
      await db.batch([
        db.insert(controlRoomStates).values({ projectId: createdProjectId, stateJson: JSON.stringify(created) }),
        db.insert(controlRoomActions).values({ actionId, projectId: createdProjectId, actorId: actor, action: payload.action, payloadJson: JSON.stringify(payload) }),
      ]);
      return response(created, 0, { project_id: createdProjectId, projects: await listProjects(db) });
    }

    if (payload.action === "delete") {
      if (projectId === DEFAULT_PROJECT_ID) return Response.json({ error: "Nova Launch is the protected demo project." }, { status: 409 });
      await db.batch([
        db.delete(controlRoomActions).where(eq(controlRoomActions.projectId, projectId)),
        db.delete(controlRoomStates).where(eq(controlRoomStates.projectId, projectId)),
      ]);
      const fallback = await readState(DEFAULT_PROJECT_ID);
      return response(fallback.state, fallback.row.revision, { project_id: DEFAULT_PROJECT_ID, projects: await listProjects(fallback.db) });
    }

    const next = payload.action === "reset"
      ? cloneInitial(projectId, state.project.title, state.project.objective, initialTarget(state.versions[0].target, demoJson.versions[0].target, demoJson.project.target))
      : structuredClone(state);
    const now = new Date().toISOString();

    if (payload.action === "approve") {
      if (next.pending_approval.status !== "awaiting_manager") return Response.json({ error: "No proposal is awaiting manager approval." }, { status: 409 });
      const newVersion = next.project.current_version + 1;
      const target = next.pending_approval.target_after;
      for (const operation of next.pending_approval.operations) {
        if (operation.operation !== "shift_date" || !operation.work_item_key || typeof operation.delta_days !== "number") continue;
        next.work_items = next.work_items.map((item) => item.key === operation.work_item_key && item.target
          ? { ...item, target: addDays(item.target, operation.delta_days) }
          : item);
      }
      next.pending_approval.status = "approved";
      next.project.current_version = newVersion;
      next.project.target = target;
      next.versions.push({ version: newVersion, target, trigger: next.pending_approval.trigger, decision: "approved", actor: "synthetic-manager" });
      next.audit.push({ at: now, kind: "manager_approval", title: `Manager approved plan version ${newVersion}`, actor });
    }

    if (payload.action === "reject") {
      if (next.pending_approval.status !== "awaiting_manager") return Response.json({ error: "No proposal is awaiting manager approval." }, { status: 409 });
      next.pending_approval.status = "rejected";
      next.audit.push({ at: now, kind: "manager_rejection", title: "Manager rejected the proposed revision; committed plan unchanged", actor });
    }

    if (payload.action === "edit") {
      if (next.pending_approval.status !== "awaiting_manager") return Response.json({ error: "No proposal is awaiting manager review." }, { status: 409 });
      if (!isIsoDate(payload.target_after)) return Response.json({ error: "target_after must be an ISO date" }, { status: 400 });
      const editedTarget = payload.target_after;
      const delta = dayDelta(next.pending_approval.target_before, editedTarget);
      if (delta < -7 || delta > 30) return Response.json({ error: "Edited target must stay within the critic's 7-day early and 30-day late review window." }, { status: 400 });
      next.pending_approval.target_after = editedTarget;
      next.pending_approval.operations = next.pending_approval.operations.map((operation) => {
        if (operation.operation === "set_project_target" || operation.operation === "update_target") return {
          operation: operation.operation,
          operation_id: operation.operation_id,
          reason: operation.reason,
          target_date: editedTarget,
        };
        if (operation.operation === "shift_date") return {
          operation: operation.operation,
          operation_id: operation.operation_id,
          reason: operation.reason,
          work_item_key: operation.work_item_key!,
          delta_days: delta,
        };
        return operation;
      });
      next.audit.push({ at: now, kind: "manager_edit", title: `Manager edited the proposed target to ${editedTarget}; critic contract passed`, actor });
    }

    if (payload.action === "inject") {
      if (!payload.event_kind || !eventConfig[payload.event_kind]) return Response.json({ error: "A supported synthetic event_kind is required." }, { status: 400 });
      if (next.pending_approval.status === "awaiting_manager") return Response.json({ error: "Resolve the current proposal before injecting another event." }, { status: 409 });
      const config = eventConfig[payload.event_kind];
      const before = next.project.target;
      const after = addDays(before, config.delta);
      next.pending_approval = {
        proposal_id: `proposal_web_${actionId.replaceAll("-", "").slice(0, 12)}`,
        trigger: config.label,
        status: "awaiting_manager",
        target_before: before,
        target_after: after,
        affected: ["security_review"],
        downstream: ["deploy_api"],
        operations: [
          { operation: "shift_date", operation_id: `${actionId}:shift`, work_item_key: "security_review", delta_days: config.delta, reason: config.label },
          { operation: "set_project_target", operation_id: `${actionId}:target`, target_date: after, reason: "Critical-path impact" },
        ],
      };
      next.audit.push({ at: now, kind: "synthetic_event", title: config.label, actor: "synthetic-event-injector" });
      next.agent_graph = next.agent_graph.map((agent) => ({ ...agent, calls: agent.calls + 1 }));
    }

    const revision = row.revision + 1;
    await db.batch([
      db.update(controlRoomStates).set({ stateJson: JSON.stringify(next), revision, updatedAt: now }).where(eq(controlRoomStates.projectId, projectId)),
      db.insert(controlRoomActions).values({ actionId, projectId, actorId: actor, action: payload.action, payloadJson: JSON.stringify(payload), createdAt: now }),
    ]);
    return response(next, revision, { project_id: projectId, projects: await listProjects(db) });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Control-room action failed.";
    return Response.json({ error: message }, { status: 500 });
  }
}
