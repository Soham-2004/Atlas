export const runtime = "edge";

type RuntimeAction = {
  action?: "start" | "decision";
  template?: string;
  event_id?: string;
  decision?: "approve" | "edit" | "reject";
  target_completion?: string;
};

function runtimeBase() {
  const configured = process.env.APM_RUNTIME_URL?.trim();
  if (configured) return configured.replace(/\/$/, "");
  return process.env.NODE_ENV === "development" ? "http://127.0.0.1:8765" : null;
}

async function relay(path: string, init?: RequestInit) {
  const base = runtimeBase();
  if (!base) {
    return Response.json(
      {
        connected: false,
        run: null,
        templates: [],
        error: "The canonical Python runtime is available in the local live demo only.",
      },
      { status: 503 },
    );
  }
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8_000);
  try {
    const upstream = await fetch(`${base}${path}`, {
      ...init,
      headers: { "content-type": "application/json", ...(init?.headers ?? {}) },
      cache: "no-store",
      signal: controller.signal,
    });
    const body = await upstream.text();
    return new Response(body, {
      status: upstream.status,
      headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" },
    });
  } catch {
    return Response.json(
      {
        connected: false,
        run: null,
        templates: [],
        error: "Start the canonical Python runtime with make live-demo.",
      },
      { status: 503 },
    );
  } finally {
    clearTimeout(timeout);
  }
}

export async function GET() {
  return relay("/snapshot");
}

export async function POST(request: Request) {
  let payload: RuntimeAction;
  try {
    payload = (await request.json()) as RuntimeAction;
  } catch {
    return Response.json({ error: "Request body must be valid JSON." }, { status: 400 });
  }
  if (payload.action === "start") {
    if (!payload.template) return Response.json({ error: "template is required" }, { status: 400 });
    return relay("/runs", {
      method: "POST",
      body: JSON.stringify({ template: payload.template }),
    });
  }
  if (payload.action === "decision") {
    if (!payload.event_id || !payload.decision) {
      return Response.json({ error: "event_id and decision are required" }, { status: 400 });
    }
    return relay(`/runs/${encodeURIComponent(payload.event_id)}/decision`, {
      method: "POST",
      body: JSON.stringify({
        action: payload.decision,
        actor_id: "synthetic-manager",
        target_completion: payload.target_completion,
      }),
    });
  }
  return Response.json({ error: "Supported actions are start and decision." }, { status: 400 });
}
