"""services.ai_failover — one AI operation over designated endpoints.

Sticky failover: unreachable/timeout/model-missing move to the
next designated fallback; once one answers, later calls in the
same operation start there. Cancellation abandons the in-flight
attempt thread so callers stop now and write nothing partial.
"""
from __future__ import annotations

import threading

from ..ai import (OllamaCancelled, OllamaClient, OllamaError,
                  OllamaModelMissing, OllamaUnreachable)

__all__ = ["FailoverClient"]


class FailoverClient:
    """One AI operation over [primary, designated fallbacks].

    chat/chat_messages/list_models share sticky state and
    `events` (failovers, for the passive popup) + `used`.
    `cancelled` is a callable; cancellation abandons the
    in-flight attempt thread (daemon) so callers stop now
    and write nothing partial."""
    def __init__(self, candidates, *, cancelled=None,
                 on_event=None, client_factory=None):
        self.candidates = list(candidates)
        if not self.candidates:
            raise OllamaError("no AI endpoint is enabled")
        self.cancelled = cancelled
        self.on_event = on_event
        def _default_factory(e):
            kwargs = {}
            if e.get("tls_hostname"):
                kwargs["tls_hostname"] = e["tls_hostname"]
            return OllamaClient(
                endpoint=e.get("route_endpoint")
                or e["endpoint"], model=e["model"],
                timeout=e.get("timeout") or 120, **kwargs)
        self._factory = client_factory or _default_factory
        self._clients: dict[str, object] = {}
        self._sticky = 0
        self.events: list[dict] = []
        self.used: dict | None = None
        self._timeout_cap = None

    @property
    def timeout(self):
        return self._timeout_cap or \
            self.candidates[self._sticky].get("timeout") or 120

    @timeout.setter
    def timeout(self, value):
        self._timeout_cap = value

    @property
    def endpoint(self):
        return self.candidates[self._sticky]["endpoint"]

    @property
    def model(self):
        return self.candidates[self._sticky]["model"]

    def _client(self, entry):
        if entry["id"] not in self._clients:
            self._clients[entry["id"]] = self._factory(entry)
        client = self._clients[entry["id"]]
        if hasattr(client, "timeout"):
            cap = self._timeout_cap
            client.timeout = min(int(entry.get("timeout") or 120),
                                 int(cap)) if cap else \
                entry.get("timeout") or 120
        return client

    def _check_cancelled(self):
        if self.cancelled is not None and self.cancelled():
            raise OllamaCancelled("AI operation cancelled")

    def _call(self, entry, method, args, kwargs):
        self._check_cancelled()
        client = self._client(entry)
        fn = getattr(client, method)
        if self.cancelled is None:
            return fn(*args, **kwargs)
        box: dict = {}

        def run():
            try:
                box["value"] = fn(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001
                box["error"] = exc

        thread = threading.Thread(target=run, daemon=True,
                                  name="aledger-ai-call")
        thread.start()
        while thread.is_alive():
            thread.join(0.05)
            self._check_cancelled()
        if "error" in box:
            raise box["error"]
        return box.get("value")

    def _attempt(self, method, args=(), kwargs=None):
        kwargs = kwargs or {}
        order = list(range(self._sticky, len(self.candidates))) \
            + list(range(0, self._sticky))
        failures = []
        for pos, idx in enumerate(order):
            entry = self.candidates[idx]
            try:
                value = self._call(entry, method, args, kwargs)
            except (OllamaUnreachable,
                    OllamaModelMissing) as exc:
                code = ("ollama-model-missing"
                        if isinstance(exc, OllamaModelMissing)
                        else "ollama-unreachable")
                failures.append({"name": entry["name"],
                                 "endpoint": entry["endpoint"],
                                 "model": entry["model"],
                                 "code": code})
                nxt = (self.candidates[order[pos + 1]]
                       if pos + 1 < len(order) else None)
                if nxt is not None:
                    event = {
                        "type": "failover", "code": code,
                        "from": entry["name"],
                        "from_model": entry["model"],
                        "to": nxt["name"],
                        "to_model": nxt["model"],
                        "message": (
                            f"{entry['name']} "
                            f"({'model missing' if code.endswith('missing') else 'did not respond'}); "
                            f"trying {nxt['name']} "
                            f"({nxt['model']}) next")}
                    self.events.append(event)
                    if self.on_event:
                        self.on_event(event)
                continue
            self._sticky = idx
            self.used = {"id": entry["id"],
                         "name": entry["name"],
                         "endpoint": entry["endpoint"],
                         "via_bridge_proxy": bool(
                             entry.get("via_bridge_proxy")),
                         "model": entry["model"]}
            return value
        # All designated candidates failed: surface the
        # primary's failure kind with the full summary.
        summary = "; ".join(
            f"{f['name']} ({f['code']})" for f in failures)
        first = failures[0] if failures else {}
        exc_type = OllamaModelMissing \
            if first.get("code") == "ollama-model-missing" \
            else OllamaUnreachable
        raise exc_type(
            f"all designated AI endpoints failed: {summary}")

    def chat(self, prompt, model=None):
        return self._attempt("chat", (prompt,),
                             {"model": model} if model else {})

    def chat_messages(self, messages, model=None):
        return self._attempt(
            "chat_messages", (messages,),
            {"model": model} if model else {})

    def list_models(self):
        return self._attempt("list_models")


