from __future__ import annotations

import argparse
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from pydantic import ValidationError

from .service import BridgeError, PlanningBridge


MAX_BODY_BYTES = 64 * 1024


def create_server(
    bridge: PlanningBridge,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        server_version = "APMGraphBridge/1.0"

        def _json(self, status: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=True, default=str).encode("utf-8")
            self.send_response(status)
            self.send_header("content-type", "application/json; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.send_header("cache-control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _body(self) -> dict[str, Any]:
            raw_length = self.headers.get("content-length", "0")
            try:
                length = int(raw_length)
            except ValueError as error:
                raise BridgeError("Invalid content length.") from error
            if length <= 0 or length > MAX_BODY_BYTES:
                raise BridgeError("Request body must contain at most 64 KiB of JSON.")
            try:
                value = json.loads(self.rfile.read(length))
            except json.JSONDecodeError as error:
                raise BridgeError("Request body must be valid JSON.") from error
            if not isinstance(value, dict):
                raise BridgeError("Request body must be a JSON object.")
            return value

        def do_GET(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path
                if path == "/health":
                    self._json(
                        HTTPStatus.OK,
                        {
                            "connected": True,
                            "runtime": "canonical-python-langgraph",
                            "model_mode": "scripted-contract-v1",
                            "checkpoint": "sqlite",
                        },
                    )
                    return
                if path == "/snapshot":
                    self._json(
                        HTTPStatus.OK,
                        {
                            "connected": True,
                            "templates": bridge.templates(),
                            "run": bridge.latest(),
                        },
                    )
                    return
                if path.startswith("/runs/"):
                    event_id = unquote(path.removeprefix("/runs/"))
                    self._json(HTTPStatus.OK, {"connected": True, "run": bridge.get(event_id)})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})
            except (BridgeError, ValidationError) as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except Exception:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Graph runtime failed."})

        def do_POST(self) -> None:  # noqa: N802
            try:
                path = urlparse(self.path).path
                payload = self._body()
                if path == "/runs":
                    template = payload.get("template")
                    if not isinstance(template, str):
                        raise BridgeError("template is required.")
                    self._json(HTTPStatus.CREATED, {"connected": True, "run": bridge.start(template)})
                    return
                if path.startswith("/runs/") and path.endswith("/decision"):
                    event_id = unquote(path.removeprefix("/runs/").removesuffix("/decision"))
                    self._json(HTTPStatus.OK, {"connected": True, "run": bridge.decide(event_id, payload)})
                    return
                self._json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})
            except (BridgeError, ValidationError) as error:
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(error)})
            except Exception:
                self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "Graph runtime failed."})

        def log_message(self, format: str, *args: Any) -> None:
            return

    return ThreadingHTTPServer((host, port), Handler)


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the canonical synthetic planning graph locally")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", default=8765, type=int)
    parser.add_argument("--db", default=".apm/web-planning.sqlite", type=Path)
    args = parser.parse_args()

    bridge = PlanningBridge(args.db)
    server = create_server(bridge, host=args.host, port=args.port)
    print(f"Canonical Python LangGraph bridge: http://{args.host}:{server.server_port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
