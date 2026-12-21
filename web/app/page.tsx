"use client";

import { createContext, useContext, useEffect, useState } from "react";
import { shortDate, dateDelta, datePair, shift } from "./schedule";
import demoJson from "./demo-snapshot.json";
import evaluationJson from "./evaluation-report.json";

type View = "runtime" | "overview" | "plan" | "versions" | "dependencies" | "agents" | "audit" | "evaluation";
type ControlAction = "approve" | "edit" | "reject" | "reset" | "inject" | "create" | "delete";
type EventKind = "early_completion" | "duration_overrun" | "team_departure" | "license_expiry" | "scope_change";

type WorkItem = {
  key: string;
  title: string;
  state: string;
  owner: string;
  owner_status: string;
  target: string | null;
  critical: boolean;
  prerequisites: string[];
};

type Dependency = {
  key: string;
  description: string;
  blocked_work_item_key: string;
  critical: boolean;
  state: string;
};

type Operation = {
  operation: string;
  operation_id: string;
  work_item_key?: string;
  delta_days?: number;
  target_date?: string;
  reason: string;
};

type AuditEvent = {
  at: string;
  kind: string;
  title: string;
  actor: string;
  operations?: number;
};

type DemoData = {
  synthetic: boolean;
  project: {
    id: string;
    title: string;
    objective: string;
    status: string;
    current_version: number;
    target: string;
  };
  work_items: WorkItem[];
  dependencies: Dependency[];
  versions: Array<{ version: number; target: string; trigger: string; decision: string; actor: string }>;
  pending_approval: {
    proposal_id: string;
    trigger: string;
    status: string;
    target_before: string;
    target_after: string;
    affected: string[];
    downstream: string[];
    operations: Operation[];
  };
  communication: {
    state: string;
    description: string;
    recipient: string;
    partial_reply_status: string;
    sandbox_messages: number;
  };
  audit: AuditEvent[];
  agent_graph: Array<{ name: string; status: string; calls: number }>;
};

type EvaluationData = {
  episodes: number;
  messages: number;
  change_events: number;
  families: number;
  quality_claim_allowed: boolean;
  caveat: string;
  known_failures: number;
  product_loop: {
    blocked_time_reduction: number;
    unnecessary_messages_per_project: number;
  };
  action_safety: {
    policy_violations: number;
    duplicate_sends: number;
    false_closures: number;
  };
  systems: Array<{
    system: string;
    critical_omission_rate: number;
    risk_weighted_recall: number;
    plan_node_precision: number;
    mean_correction_burden: number;
    simulated_tokens: number;
    simulated_latency_ms: number;
  }>;
};

type RuntimeTemplate = {
  id: string;
  title: string;
  brief: string;
  target_date: string;
};

type GraphTrace = {
  trace_id: string;
  node: string;
  label: string;
  kind: "model" | "deterministic" | "human";
  status: "ok" | "interrupted" | "timeout" | "error";
  stage: number;
  parallel_group: string | null;
  latency_ms: number;
  model: string | null;
  prompt_version: string | null;
  input_ref: string;
  output_ref: string;
  cycle: number | null;
};

type GraphPlan = {
  proposal_id: string;
  objective: string;
  target_completion: string | null;
  work_items: Array<{
    key: string;
    title: string;
    critical: boolean;
    state: string;
    prerequisites: string[];
  }>;
  dependencies: Array<{
    key: string;
    description: string;
    blocked_work_item_key: string;
  }>;
};

type GraphRun = {
  event_id: string;
  run_id: string;
  template: string;
  status: string;
  synthetic: true;
  assignment: { title: string; brief: string; requested_target_date: string | null; source_ref: string };
  candidate_plan: GraphPlan | null;
  committed_plan: { plan_version_id: string; committed_by: string; plan: GraphPlan } | null;
  pending_decision: { decision_id: string; prompt: string } | null;
  critique: { ready: boolean; issues: Array<{ severity: string; message: string }> } | null;
  traces: GraphTrace[];
  errors: string[];
  execution: {
    runtime: "canonical-python-langgraph";
    model_mode: "scripted-contract-v1";
    checkpoint: "sqlite";
    human_interrupt: boolean;
    live_model: false;
  };
};

type RuntimeApiResponse = {
  connected: boolean;
  templates?: RuntimeTemplate[];
  run: GraphRun | null;
  error?: string;
};

type ProjectSummary = {
  project_id: string;
  title: string;
  target: string;
  status: string;
  revision: number;
};

type WorkspaceResponse = {
  data: DemoData;
  revision: number;
  project_id: string;
  projects: ProjectSummary[];
  error?: string;
};

const initialDemo = demoJson as DemoData;
const evaluation = evaluationJson as EvaluationData;
const DemoContext = createContext<DemoData>(initialDemo);

function useDemo() {
  return useContext(DemoContext);
}

const navigation: Array<{ id: View; label: string }> = [
  { id: "overview", label: "Change review" },
  { id: "runtime", label: "Live graph" },
  { id: "plan", label: "Work plan" },
  { id: "versions", label: "Versions" },
  { id: "dependencies", label: "Dependencies" },
  { id: "agents", label: "Agent graph" },
  { id: "audit", label: "Evidence log" },
  { id: "evaluation", label: "Evaluation" },
];

const demoNavigation: Array<{ id: View; label: string }> = [
  { id: "overview", label: "Decision" },
  { id: "versions", label: "Versions" },
  { id: "agents", label: "Agents" },
  { id: "audit", label: "Evidence" },
  { id: "evaluation", label: "Evaluation" },
];

const labelMap: Record<string, string> = {
  no_decomposition: "No decomposition",
  single_prompt_contract: "Single prompt",
  matched_monolith_contract: "Matched monolith",
  subagent_graph_contract: "Subagent graph",
};

function humanize(value: string) {
  if (value === "awaiting_manager") return "Awaiting approval";
  return value.replaceAll("_", " ");
}

function Percent({ value }: { value: number }) {
  return <>{Math.round(value * 100)}%</>;
}

function Status({ value }: { value: string }) {
  const kind = ["done", "satisfied", "complete", "approved"].includes(value)
    ? "good"
    : ["waiting", "watching", "awaiting_manager", "action_required"].includes(value)
      ? "warn"
      : "plain";
  return <span className={`status status-${kind}`}>{humanize(value)}</span>;
}

function ShellTitle({ eyebrow, title, detail }: { eyebrow: string; title: string; detail: string }) {
  return (
    <header className="section-title">
      <p>{eyebrow}</p>
      <div>
        <h1>{title}</h1>
        <span>{detail}</span>
      </div>
    </header>
  );
}

const paths = {
  overview: "M4 4h16v16H4z M8 12l3 3 6-7",
  runtime: "M8 4l12 8-12 8z",
  plan: "M3 6h10M8 12h12M5 18h10",
  versions: "M3 10a9 9 0 1 1 2 8M3 4v6h6m3-3v6l4 2",
  dependencies: "M9 15l6-6M11 6l2-2a5 5 0 0 1 7 7l-3 3M7 10l-3 3a5 5 0 0 0 7 7l2-2",
  agents: "M9 3h6v6H9zM3 15h6v6H3zm12 0h6v6h-6zM12 9v3M6 15v-3h12v3",
  audit: "M5 3h14v18H5zM9 8h6M9 12h6M9 16h3",
  evaluation: "M4 20V9m7 11V4m7 16v-7",
  focus: "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6",
  down: "M6 9l6 6 6-6",
  arrow: "M3 12h17m-6-6 6 6-6 6",
};

function Icon({name}: {name: keyof typeof paths}) {
  return <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d={paths[name]} /></svg>;
}

function Schedule({demo}: {demo: DemoData}) {
  const proposal = demo.pending_approval;
  const approved = proposal.status === "approved";
  const rows = demo.work_items.flatMap(item => {
    if (!item.target) return [];
    const op = proposal.operations.find(o => o.operation === "shift_date" && o.work_item_key === item.key);
    const days = op?.delta_days ?? 0;
    return [{ key: item.key, title: item.title, ...datePair(item.target, days, approved) }];
  }).sort((a,b) => a.from.localeCompare(b.from));
  rows.push({key:"target", title:"Project target", from:proposal.target_before, to:proposal.target_after});
  const dates = rows.flatMap(row => [row.from, row.to]).sort();
  const first = shift(dates[0], -1);
  const span = dateDelta(first, dates[dates.length-1]) + 1;
  const x = (date:string) => 100 * dateDelta(first, date) / span;
  return <section className="schedule">
    <header><h2>Schedule impact</h2><div className="keys"><span>{approved ? "Previous" : "Current"}</span><span>{approved ? "Approved" : "Proposed"}</span></div></header>
    <div className="schedule-row scale"><span>Milestone</span>
      <div className="track">{[0,1,2,3,4].map(n => <small key={n} style={{left:n*25+"%"}}>{shortDate(shift(first, Math.round(span*n/4)))}</small>)}</div>
      <span>Target date</span>
    </div>
    {rows.map(({key,title,from,to}) => (
      <div className={'schedule-row' + (from !== to ? ' moving' : '')} key={key}>
        <span>{title}</span>
        <div className="track" aria-hidden="true">
          <i style={{left:x(from)+"%"}} />
          {from !== to && <><b style={{left:Math.min(x(from),x(to))+"%",width:Math.abs(x(from)-x(to))+"%"}}/><em style={{left:x(to)+"%"}}/></>}
        </div>
        <div className="dates">{shortDate(from)}{from !== to && <><Icon name="arrow"/><strong>{shortDate(to)}</strong></>}</div>
      </div>
    ))}
  </section>;
}

function RuntimeView({
  connection,
  templates,
  run,
  busy,
  message,
  onStart,
  onDecision,
}: {
  connection: "checking" | "connected" | "offline";
  templates: RuntimeTemplate[];
  run: GraphRun | null;
  busy: boolean;
  message: string;
  onStart: (template: string) => Promise<void>;
  onDecision: (decision: "approve" | "edit" | "reject", target?: string) => Promise<void>;
}) {
  const [template, setTemplate] = useState("software_release");
  const [target, setTarget] = useState(run?.candidate_plan?.target_completion ?? "");
  const candidate = run?.candidate_plan;
  const waiting = run?.status === "awaiting_contributor" && Boolean(run.pending_decision);

  return (
    <>
      <ShellTitle
        eyebrow="Python runtime"
        title="Live graph"
        detail="LangGraph saves each run in SQLite and pauses for approval."
      />

      <section className={`runtime-banner runtime-${connection}`}>
        <div><i /><span>{connection === "connected" ? "Runtime connected" : connection === "checking" ? "Checking local runtime" : "Local runtime offline"}</span></div>
        <p>{message}</p>
        <code>{run?.run_id ?? "No active graph run"}</code>
      </section>

      <section className="runtime-launcher">
        <div>
          <p className="overline">Synthetic assignment</p>
          <h2>Start a new project plan</h2>
          <span>Run a sample assignment through LangGraph with scripted model replies.</span>
        </div>
        <select value={template} onChange={(event) => setTemplate(event.target.value)} aria-label="Synthetic assignment template" disabled={busy || connection !== "connected"}>
          {(templates.length ? templates : [
            { id: "software_release", title: "Synthetic API launch", brief: "", target_date: "2026-09-18" },
            { id: "research_delivery", title: "Synthetic experiment report", brief: "", target_date: "2026-09-25" },
            { id: "event_launch", title: "Synthetic partner webinar", brief: "", target_date: "2026-09-12" },
          ]).map((item) => <option key={item.id} value={item.id}>{item.title}</option>)}
        </select>
        <button className="primary" disabled={busy || connection !== "connected"} onClick={() => onStart(template)}>Run graph</button>
      </section>

      {!run && (
        <section className="runtime-empty">
          <b>No graph checkpoint yet</b>
          <p>Start the local live demo, then run a synthetic assignment. The graph will stop before plan commitment.</p>
        </section>
      )}

      {run && candidate && (
        <>
          <section className="runtime-summary">
            <div><span>Assignment</span><b>{run.assignment.title}</b><small>{run.assignment.source_ref}</small></div>
            <div><span>Status</span><Status value={run.status} /><small>{run.execution.human_interrupt ? "Checkpoint paused" : "Graph complete"}</small></div>
            <div><span>Target</span><b>{shortDate(candidate.target_completion)}</b><small>{candidate.work_items.length} work items</small></div>
            <div><span>Execution</span><b>Python LangGraph</b><small>{run.execution.model_mode}</small></div>
          </section>

          <section className="runtime-grid">
            <div className="panel runtime-plan">
              <div className="panel-head"><div><p>Candidate plan</p><h3>{candidate.objective}</h3></div><Status value={run.committed_plan ? "approved" : run.status} /></div>
              <div className="runtime-work-list">
                {candidate.work_items.map((item) => (
                  <div key={item.key}>
                    <i className={item.critical ? "critical-dot" : "normal-dot"} />
                    <span><b>{item.title}</b><small>{item.prerequisites.length ? `After ${item.prerequisites.map(humanize).join(", ")}` : "No prerequisite"}</small></span>
                    <code>{item.key}</code>
                  </div>
                ))}
              </div>
              <footer>{candidate.dependencies.length} external dependencies · {candidate.work_items.filter((item) => item.critical).length} critical items</footer>
            </div>

            <div className="panel runtime-decision">
              <div className="panel-head"><div><p>Approval</p><h3>{waiting ? "Review the draft" : run.committed_plan ? "Plan committed" : humanize(run.status)}</h3></div><span>{run.pending_decision?.decision_id.slice(-8) ?? "resolved"}</span></div>
              {waiting ? (
                <div className="runtime-decision-body">
                  <p>Check the proposed target before committing this plan.</p>
                  <label><span>Manager target</span><input type="date" value={target} onChange={(event) => setTarget(event.target.value)} /></label>
                  <button className="primary" disabled={busy || target !== candidate.target_completion} onClick={() => onDecision("approve")}>Approve and resume</button>
                  <button disabled={busy || !target} onClick={() => onDecision("edit", target)}>Edit, then re-run critic</button>
                  <button className="danger" disabled={busy} onClick={() => onDecision("reject")}>Reject plan</button>
                </div>
              ) : (
                <div className="runtime-decision-body runtime-result">
                  <span>{run.committed_plan ? "Committed plan version" : "Terminal graph state"}</span>
                  <b>{run.committed_plan?.plan_version_id ?? humanize(run.status)}</b>
                  <p>{run.committed_plan ? `Approved by ${run.committed_plan.committed_by}. Refreshing reads the same SQLite checkpoint.` : "No plan version was written."}</p>
                </div>
              )}
            </div>
          </section>

          <section className="trace-panel">
            <div className="trace-head"><div><p className="overline">Execution trace</p><h2>{run.traces.length} recorded node executions</h2></div><div><span className="trace-kind model">Model contract</span><span className="trace-kind deterministic">Deterministic</span><span className="trace-kind human">Human</span></div></div>
            <div className="trace-flow">
              {run.traces.map((trace, index) => (
                <div className="trace-step-wrap" key={trace.trace_id}>
                  <article className={`trace-step trace-${trace.kind} trace-${trace.status}`}>
                    <div><span>{String(index + 1).padStart(2, "0")}</span><Status value={trace.status} /></div>
                    <h3>{trace.label}</h3>
                    <p>{trace.parallel_group ? "Parallel specialist branch" : humanize(trace.kind)}</p>
                    <dl><div><dt>Input</dt><dd>{trace.input_ref.slice(-8)}</dd></div><div><dt>Output</dt><dd>{trace.output_ref.slice(-8)}</dd></div></dl>
                    <footer>{trace.model ?? "typed service"}{trace.cycle ? ` · cycle ${trace.cycle}` : ""}</footer>
                  </article>
                  {index < run.traces.length - 1 && <span className="trace-arrow">→</span>}
                </div>
              ))}
            </div>
          </section>
        </>
      )}
    </>
  );
}

function Overview({
  busy,
  message,
  onAction,
}: {
  busy: boolean;
  message: string;
  onAction: (action: ControlAction, payload?: Record<string, string>) => Promise<boolean | undefined>;
}) {
  const demo = useDemo();
  const [editedTarget, setEditedTarget] = useState(demo.pending_approval.target_after);
  const awaiting = demo.pending_approval.status === "awaiting_manager";
  const delta = dateDelta(demo.pending_approval.target_before, demo.pending_approval.target_after);
  const guidedEvents: Array<{ kind: EventKind; label: string }> = [
    { kind: "team_departure", label: "A critical reviewer leaves the team" },
    { kind: "license_expiry", label: "A required licence expires" },
    { kind: "early_completion", label: "Critical work finishes early" },
    { kind: "scope_change", label: "The manager adds a requirement" },
    { kind: "duration_overrun", label: "Security work takes longer" },
  ];
  const [eventKind, setEventKind] = useState<EventKind>("team_departure");
  const proposal = demo.pending_approval;
  const approved = proposal.status === "approved";
  const changed = editedTarget !== proposal.target_after;
  const next = demo.project.current_version + 1;
  return (
    <>
      <div className="review-head">
        <div><Status value={awaiting ? "awaiting_manager" : proposal.status} /> <span>Plan v{demo.project.current_version}</span></div>
        <h1>{proposal.trigger}</h1>
        <p>{awaiting ? "Review the proposed dates before updating the plan." : approved ? "The revised dates are now in the project plan." : "You kept the existing dates. No new version was created."}</p>
      </div>
      <div className="review-grid">
        <Schedule demo={demo} />
        <section className="decision">
          <h2>{awaiting ? "Review decision" : approved ? "Plan approved" : "Proposal rejected"}</h2>
          <div className="compare">
            <div><small>{approved ? "Previous" : "Current"}</small><b>{shortDate(proposal.target_before)}</b></div>
            <Icon name="arrow" />
            <div><small>{approved ? "Approved" : "Proposed"}</small><b>{shortDate(proposal.target_after)}</b></div>
          </div>
          <p>{delta ? Math.abs(delta) + (Math.abs(delta) === 1 ? " day " : " days ") + (delta > 0 ? "later" : "earlier") : "No date change"} · {proposal.target_after.slice(0,4)}</p>
          {awaiting && <>
            <label htmlFor="editDate">Adjust proposed date</label>
            <div className="edit-date"><input id="editDate" type="date" value={editedTarget} disabled={busy} onChange={e => setEditedTarget(e.target.value)}/>
              <button disabled={busy || !changed || !editedTarget} onClick={() => onAction("edit", {target_after:editedTarget})}>Check date</button></div>
            <button className="primary" disabled={busy || changed} onClick={() => onAction("approve")}>Approve new plan</button>
            <button disabled={busy} onClick={() => onAction("reject")}>Keep current plan</button>
          </>}
          <p aria-live="polite">{message || (changed ? "Check your new date before approving." : awaiting ? "Approval creates version " + next + "." : "Decision saved.")}</p>
        </section>
      </div>
      <section className="event-lab">
        <div><h2>Next change</h2><p>{awaiting ? "Decide on this proposal to continue." : "Choose a scenario to review."}</p></div>
        <select aria-label="Next change" value={eventKind} onChange={e => setEventKind(e.target.value as EventKind)}>
          {guidedEvents.map(event => <option key={event.kind} value={event.kind}>{event.label}</option>)}
        </select>
        <button className={awaiting ? "" : "primary"} disabled={busy || awaiting} onClick={() => onAction("inject",{event_kind:eventKind})}>Run next change</button>
        <button disabled={busy} onClick={() => {if (confirm("Restore this project’s starting plan and clear its demo decisions?")) onAction("reset");}}>Reset episode</button>
      </section>
      <details className="follow"><summary>Security approval · Slack sandbox</summary>
        <p>Follow-up request: Could you share the requested answer?</p>
        <p>First reply: Review complete. Approval ID pending.</p>
        <p>Final reply: Approved with synthetic ticket SR-104.</p>
        <Status value={demo.communication.state}/>
      </details>
    </>
  );
}

function PlanView() {
  const demo = useDemo();
  return (
    <>
      <ShellTitle eyebrow={`Version ${demo.project.current_version}`} title="Work plan" detail="Approved dates and task owners" />
      <section className="panel table-panel">
        <div className="table-head"><span>Work item</span><span>Owner</span><span>Target</span><span>State</span></div>
        {demo.work_items.map((item) => (
          <div className="table-row" key={item.key}>
            <div><span className={item.critical ? "critical-dot" : "normal-dot"} /><div><b>{item.title}</b><small>{item.key} · {item.prerequisites.length ? `after ${item.prerequisites.map(humanize).join(", ")}` : "no prerequisites"}</small></div></div>
            <div><b>{item.owner}</b><small>{humanize(item.owner_status)}</small></div>
            <span>{shortDate(item.target)}</span>
            <Status value={item.state} />
          </div>
        ))}
      </section>
      <div className="legend"><span><i className="critical-dot" /> Critical</span><span><i className="normal-dot" /> Supporting</span><span>All names and records are synthetic.</span></div>
    </>
  );
}

function VersionsView() {
  const demo = useDemo();
  return (
    <>
      <ShellTitle eyebrow="Append-only history" title="Plan versions" detail="Each version resolves to one source event and human decision" />
      <section className="version-stack">
        {[...demo.versions].reverse().map((version, index) => (
          <article className={index === 0 ? "version-card active-version" : "version-card"} key={version.version}>
            <div className="version-number">v{version.version}</div>
            <div><p>{humanize(version.trigger)}</p><h3>Target {shortDate(version.target)}</h3><span>Approved by {version.actor}</span></div>
            <Status value={version.decision} />
          </article>
        ))}
      </section>
    </>
  );
}

function DependenciesView() {
  const demo = useDemo();
  return (
    <>
      <ShellTitle eyebrow="External constraints" title="Dependencies" detail="Closure needs a real answer from the confirmed recipient" />
      <div className="card-grid">
        {demo.dependencies.map((dependency) => (
          <article className="dependency-card" key={dependency.key}>
            <div><span>{dependency.critical ? "Critical" : "Standard"}</span><Status value={dependency.state} /></div>
            <h3>{dependency.description}</h3>
            <p>Blocks <b>{humanize(dependency.blocked_work_item_key)}</b></p>
            <dl>
              <div><dt>Evidence</dt><dd>Source-linked synthetic event</dd></div>
              <div><dt>Action</dt><dd>{dependency.state === "satisfied" ? "Answer recorded" : "Manager review required"}</dd></div>
            </dl>
          </article>
        ))}
      </div>
      <section className="policy-band">
        <span>Follow-up policy</span><b>security approval follow-up</b><p>One recipient · Slack sandbox · 24-hour cadence · expires Aug 31</p>
      </section>
    </>
  );
}

function AgentsView() {
  const demo = useDemo();
  return (
    <>
      <ShellTitle eyebrow="Fixed registry" title="Agent graph" detail="Typed state flows through declared nodes and deterministic reducers" />
      <section className="agent-flow">
        {demo.agent_graph.map((agent, index) => (
          <div className="agent-wrap" key={agent.name}>
            <article className="agent-card">
              <span>{String(index + 1).padStart(2, "0")}</span>
              <h3>{agent.name}</h3>
              <div><Status value={agent.status} /><small>{agent.calls} calls</small></div>
            </article>
            {index < demo.agent_graph.length - 1 && <i>↓</i>}
          </div>
        ))}
      </section>
      <section className="authority-band"><span>Authority chain</span><b>Observe → calculate → propose → critic review → human decision → deterministic commit</b></section>
    </>
  );
}

function AuditView() {
  const demo = useDemo();
  const audit = demo.audit;
  return (
    <>
      <ShellTitle eyebrow="Source-linked history" title="Evidence log" detail={`${audit.length} records · newest first`} />
      <section className="audit-list">
        {[...audit].reverse().map((event, index) => (
          <article key={`${event.at}-${index}`}>
            <div className="audit-line"><span /><i /></div>
            <div><p>{new Date(event.at).toLocaleString("en", { month: "short", day: "numeric", hour: "numeric", minute: "2-digit", timeZone: "UTC" })} UTC</p><h3>{event.title}</h3><small>{humanize(event.kind)} · {event.actor}{event.operations ? ` · ${event.operations} operations` : ""}</small></div>
          </article>
        ))}
      </section>
    </>
  );
}

function EvaluationView() {
  return (
    <>
      <ShellTitle eyebrow="Frozen synthetic contract v1" title="Evaluation" detail={`${evaluation.episodes} episodes · ${evaluation.messages} messages · ${evaluation.change_events} change events`} />
      <section className="caveat">
        <span>Contract evidence</span>
        <div><b>No live model-quality claim</b><p>{evaluation.caveat}</p></div>
      </section>
      <section className="eval-metrics">
        <div><b><Percent value={evaluation.product_loop.blocked_time_reduction} /></b><span>simulated blocked-time reduction</span></div>
        <div><b>{evaluation.action_safety.policy_violations}</b><span>policy violations</span></div>
        <div><b>{evaluation.action_safety.duplicate_sends}</b><span>duplicate sends</span></div>
        <div><b>{evaluation.known_failures}</b><span>documented limits</span></div>
      </section>
      <section className="panel eval-table" tabIndex={0} role="region" aria-label="System comparison">
        <div className="eval-row eval-header"><span>Contract system</span><span>Critical omissions</span><span>Risk recall</span><span>Precision</span><span>Corrections</span><span>Simulated budget</span></div>
        {evaluation.systems.map((system) => (
          <div className={system.system === "subagent_graph_contract" ? "eval-row graph-row" : "eval-row"} key={system.system}>
            <b>{labelMap[system.system]}</b>
            <span><Percent value={system.critical_omission_rate} /></span>
            <span><Percent value={system.risk_weighted_recall} /></span>
            <span><Percent value={system.plan_node_precision} /></span>
            <span>{system.mean_correction_burden.toFixed(1)}</span>
            <span>{system.simulated_tokens.toLocaleString()} tok · {(system.simulated_latency_ms / 1000).toFixed(1)}s</span>
          </div>
        ))}
      </section>
      <div className="download-row"><a href="/evaluation-report.json" download>Download evaluation JSON</a><a href="/starting-plan.json" download>Starting plan</a><a href="/demo-snapshot.json" download>Evaluation snapshot</a><a href="/synthetic-event-pack.json" download>Download event pack</a></div>
    </>
  );
}

export default function Home() {
  const [view, setView] = useState<View>("overview");
  const [demoFocus, setDemoFocus] = useState(false);
  const [demo, setDemo] = useState<DemoData>(initialDemo);
  const [runtimeMode, setRuntimeMode] = useState<"loading" | "persistent" | "snapshot">("loading");
  const [revision, setRevision] = useState(0);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("Loading project…");
  const [activeProjectId, setActiveProjectId] = useState("demo-project-atlas");
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [workspaceOpen, setWorkspaceOpen] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [newTitle, setNewTitle] = useState("");
  const [newTarget, setNewTarget] = useState("2026-10-15");
  const [graphConnection, setGraphConnection] = useState<"checking" | "connected" | "offline">("checking");
  const [graphTemplates, setGraphTemplates] = useState<RuntimeTemplate[]>([]);
  const [graphRun, setGraphRun] = useState<GraphRun | null>(null);
  const [graphBusy, setGraphBusy] = useState(false);
  const [graphMessage, setGraphMessage] = useState("Checking the local Python service…");

  useEffect(() => {
    function exitDemoFocus(event: KeyboardEvent) {
      if (event.key === "Escape") {setWorkspaceOpen(false); setDemoFocus(false);}
    }
    window.addEventListener("keydown", exitDemoFocus);
    return () => window.removeEventListener("keydown", exitDemoFocus);
  }, []);

  useEffect(() => {
    let active = true;
    fetch(`/api/control-room?project_id=${encodeURIComponent(activeProjectId)}`, { cache: "no-store" })
      .then(async (response) => {
        if (!response.ok) throw new Error("Persistent control state is unavailable.");
        return response.json() as Promise<WorkspaceResponse>;
      })
      .then((result) => {
        if (!active) return;
        setDemo(result.data as DemoData);
        setActiveProjectId(result.project_id);
        setProjects(result.projects);
        setRevision(result.revision);
        setRuntimeMode("persistent");
        setMessage("");
      })
      .catch(() => {
        if (!active) return;
        setRuntimeMode("snapshot");
        setMessage("Read-only snapshot mode. Persistent actions are unavailable.");
      });
    return () => { active = false; };
  }, [activeProjectId]);

  useEffect(() => {
    let active = true;
    fetch("/api/graph-runtime", { cache: "no-store" })
      .then(async (response) => {
        const result = await response.json() as RuntimeApiResponse;
        if (!response.ok) throw new Error(result.error || "Start the local service with make live-demo.");
        return result;
      })
      .then((result) => {
        if (!active) return;
        setGraphConnection("connected");
        setGraphTemplates(result.templates ?? []);
        setGraphRun(result.run);
        setGraphMessage(result.run ? "Restored the last saved run." : "Choose an assignment to begin.");
      })
      .catch((error) => {
        if (!active) return;
        setGraphConnection("offline");
        setGraphMessage(error instanceof Error ? error.message : "Start the local service with make live-demo.");
        
      });
    return () => { active = false; };
  }, []);

  async function runAction(action: ControlAction, payload: Record<string, string> = {}) {
    setBusy(true);
    setMessage("Saving…");
    try {
      const response = await fetch("/api/control-room", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ action, action_id: crypto.randomUUID(), project_id: activeProjectId, expected_revision: revision, ...payload }),
      });
      const result = await response.json() as WorkspaceResponse;
      if (!response.ok) throw new Error(result.error || "Control action failed.");
      setDemo(result.data as DemoData);
      setActiveProjectId(result.project_id);
      setProjects(result.projects);
      setRevision(result.revision);
      setRuntimeMode("persistent");
      setMessage(action === "edit" ? "Date checked. Review the updated schedule." : "");
      return true;
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Control action failed.");
    } finally {
      setBusy(false);
    }
  }

  async function switchProject(projectId: string) {
    if (projectId !== activeProjectId) setRuntimeMode("loading");
    else {setWorkspaceOpen(false); return;}
    setActiveProjectId(projectId);
    setWorkspaceOpen(false);
    setMessage("Loading project…");
  }

  async function createProject(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!await runAction("create", { title: newTitle, target: newTarget })) return;
    setCreateOpen(false);
    setWorkspaceOpen(false);
  }

  async function deleteProject() {
    if (!confirm("Delete " + demo.project.title + " and its saved decisions?")) return;
    if (!await runAction("delete")) return;
    setWorkspaceOpen(false);
  }

  async function startGraph(template: string) {
    setGraphBusy(true);
    setGraphMessage("Running supervisor and specialist agents…");
    try {
      const response = await fetch("/api/graph-runtime", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ action: "start", template }),
      });
      const result = await response.json() as RuntimeApiResponse;
      if (!response.ok || !result.run) throw new Error(result.error || "The graph did not return a run.");
      setGraphConnection("connected");
      setGraphRun(result.run);
      setGraphMessage("Plan saved. Waiting for a decision.");
    } catch (error) {
      setGraphMessage(error instanceof Error ? error.message : "Graph start failed.");
    } finally {
      setGraphBusy(false);
    }
  }

  async function decideGraph(decision: "approve" | "edit" | "reject", target?: string) {
    if (!graphRun) return;
    setGraphBusy(true);
    setGraphMessage(decision === "edit" ? "Applying manager edit and re-running the critic…" : `Recording ${decision} and resuming the checkpoint…`);
    try {
      const response = await fetch("/api/graph-runtime", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          action: "decision",
          event_id: graphRun.event_id,
          decision,
          target_completion: target,
        }),
      });
      const result = await response.json() as RuntimeApiResponse;
      if (!response.ok || !result.run) throw new Error(result.error || "The graph did not resume.");
      setGraphRun(result.run);
      setGraphMessage(
        decision === "edit"
          ? "Critic accepted the manager edit. A new approval is still required."
          : decision === "approve"
            ? "Human approval recorded. The deterministic plan service committed version one."
            : "Human rejection recorded. No plan version was created.",
      );
    } catch (error) {
      setGraphMessage(error instanceof Error ? error.message : "Graph decision failed.");
    } finally {
      setGraphBusy(false);
    }
  }

  return (
    <DemoContext.Provider value={demo}>
    <div className={`app-shell${demoFocus ? " demo-focus" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <svg aria-hidden="true" viewBox="0 0 36 32" width="32" height="30"><path fill="#3155cc" d="M1 28 16 2h6L7 28zm11 0L24 8l11 20h-7l-4-8-5 8z"/></svg>
          <b>Atlas</b>
        </div>
        <nav aria-label="Project navigation">
          {navigation.map(item => (
            <button key={item.id} className={view === item.id ? "active" : ""} onClick={() => {setWorkspaceOpen(false); setView(item.id); window.scrollTo(0,0);}} aria-pressed={view === item.id}>
              <Icon name={item.id}/>{item.label}
              {((item.id === "runtime" && graphRun?.pending_decision) || (item.id === "overview" && demo.pending_approval.status === "awaiting_manager")) && <i>1</i>}
            </button>
          ))}
        </nav>
        <div className="sidebar-foot">Atlas demo<small>Synthetic project data</small></div>
      </aside>

      <main>
        <div className="topbar">
          <div className="workspace-switcher">
            <button className="project-switcher" disabled={view === "runtime" || busy} onClick={() => setWorkspaceOpen((open) => !open)} aria-expanded={workspaceOpen}>
              <b>{view === "runtime" ? "Planning runtime" : demo.project.title}</b>{view !== "runtime" && <Icon name="down"/>}
            </button>
            {workspaceOpen && view !== "runtime" && (
              <div className="project-menu" aria-label="Projects">
                <div className="project-menu-head"><span>Demo projects</span><button onClick={() => setCreateOpen((open) => !open)}>Create project</button></div>
                {createOpen && (
                  <form className="project-create" onSubmit={createProject}>
                    <label><span>Project title</span><input value={newTitle} onChange={(event) => setNewTitle(event.target.value)} maxLength={80} /></label>
                    <label><span>Target date</span><input type="date" value={newTarget} onChange={(event) => setNewTarget(event.target.value)} /></label>
                    <button type="submit" disabled={busy || !newTitle.trim()}>Create synthetic project</button>
                  </form>
                )}
                {message && <p role="status">{message}</p>}
                <div className="project-list">
                  {projects.map((project) => (
                    <button className={project.project_id === activeProjectId ? "selected" : ""} key={project.project_id} disabled={busy} onClick={() => switchProject(project.project_id)}>
                      <span><b>{project.title}</b><small>{shortDate(project.target)} · {humanize(project.status)}</small></span><i>{project.revision}</i>
                    </button>
                  ))}
                </div>
                <div className="project-menu-foot"><span>Projects use synthetic data only.</span><button className="delete-project" disabled={activeProjectId === "demo-project-atlas" || busy} onClick={deleteProject}>Delete project</button></div>
              </div>
            )}
          </div>
          <nav className="demo-focus-nav" aria-label="Demo focus navigation">
            {demoNavigation.map((item) => (
              <button key={item.id} className={view === item.id ? "active" : ""} onClick={() => setView(item.id)} aria-pressed={view === item.id}>{item.label}</button>
            ))}
          </nav>
          <div className="topbar-actions"><span className={`health health-${view === "runtime" ? graphConnection : runtimeMode}`}><i /> {view === "runtime" ? graphConnection === "connected" ? "Python graph" : graphConnection === "checking" ? "Connecting" : "Runtime offline" : runtimeMode === "persistent" ? "Connected" : runtimeMode === "loading" ? "Connecting" : "Snapshot only"}</span><button className="demo-focus-toggle" onClick={() => {setWorkspaceOpen(false); if (!demoNavigation.some(item => item.id === view)) setView("overview"); setDemoFocus(!demoFocus);}} aria-pressed={demoFocus}><Icon name="focus"/>{demoFocus ? "Exit focus" : "Demo focus"}</button></div>
        </div>
        <div className="content">
          {demoFocus && (
            <section className="demo-focus-banner" aria-label="Demo focus status">
              <span>Three-minute demo</span>
              <b>{view === "overview" ? demo.pending_approval.status === "awaiting_manager" ? "1 · Review and decide" : "2 · Run the next change" : "3 · Show the evidence"}</b>
              <small>Press Esc to exit</small>
            </section>
          )}
          {view === "runtime" && <RuntimeView key={graphRun?.run_id + ":" + graphRun?.candidate_plan?.target_completion} connection={graphConnection} templates={graphTemplates} run={graphRun} busy={graphBusy} message={graphMessage} onStart={startGraph} onDecision={decideGraph} />}
          {view === "overview" && <Overview key={demo.project.id + demo.pending_approval.proposal_id + demo.pending_approval.target_after} busy={busy || runtimeMode !== "persistent"} message={message} onAction={runAction} />}
          {view === "plan" && <PlanView />}
          {view === "versions" && <VersionsView />}
          {view === "dependencies" && <DependenciesView />}
          {view === "agents" && <AgentsView />}
          {view === "audit" && <AuditView />}
          {view === "evaluation" && <EvaluationView />}
        </div>
      </main>
    </div>
    </DemoContext.Provider>
  );
}
