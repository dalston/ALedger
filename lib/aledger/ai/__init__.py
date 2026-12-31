"""ollama — Ollama client. Errors are distinct, never conflated.

Purpose: chat completions against a local Ollama server.
Errors (callers branch on type, not message text):
  - OllamaUnreachable: connection refused / timeout (server down).
  - OllamaModelMissing: HTTP 404 on the model (pull it, server is up).
  - OllamaError: other HTTP / protocol errors (status attached).
Inputs: endpoint (default http://127.0.0.1:11434), model, timeout.
Outputs: str completion.
Invariants:
  - No API key, no cloud. Local only by default (127.0.0.1, not localhost,
    so IPv6/IPv4 localhost ambiguity cannot misreport reachability).
  - AI is optional: callers must catch OllamaError and fall back to rules.
"""
from __future__ import annotations

import http.client
import json
import ssl
import urllib.error
import urllib.request
from urllib.parse import urlparse

__all__ = ["OllamaError", "OllamaUnreachable", "OllamaModelMissing",
           "OllamaCancelled", "OllamaClient", "DEFAULT_ENDPOINT", "DEFAULT_MODEL",
           "FALLBACK_MODEL"]

DEFAULT_ENDPOINT = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen4:latest"
FALLBACK_MODEL = "qwen2.5:3b"


class OllamaError(Exception):
    """Base. `status` is the HTTP status when known, else None."""
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class OllamaUnreachable(OllamaError):
    """Server not listening / connection failed. Start Ollama first."""


class OllamaCancelled(OllamaError):
    """The user cancelled the AI operation. Nothing partial
    may be written by callers."""


class OllamaModelMissing(OllamaError):
    """Server is up, model is not pulled. Run: ollama pull <model>."""


class _TLSConnection(http.client.HTTPSConnection):
    """HTTPS to a bridge-proxy address verifying/SNI-ing the
    original endpoint hostname (raw TCP proxy passthrough)."""
    tls_hostname = ""

    def connect(self):
        http.client.HTTPConnection.connect(self)
        context = self._context or ssl.create_default_context()
        self.sock = context.wrap_socket(
            self.sock, server_hostname=self.tls_hostname
            or self.host)


class _TLSHandler(urllib.request.HTTPSHandler):
    def __init__(self, tls_hostname):
        super().__init__()
        self._tls_hostname = tls_hostname

    def https_open(self, req):
        host = urlparse(req.full_url).hostname or ""
        if self._tls_hostname and self._tls_hostname != host:
            cls = type("Conn", (_TLSConnection,),
                       {"tls_hostname": self._tls_hostname})
            return self.do_open(cls, req)
        return super().https_open(req)


class OllamaClient:
    def __init__(self, endpoint: str = DEFAULT_ENDPOINT,
                 model: str = DEFAULT_MODEL, timeout: int = 120,
                 tls_hostname: str = ""):
        self.endpoint = endpoint.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.tls_hostname = tls_hostname

    def _open(self, req, timeout):
        # Never via proxy env: endpoints are direct/tailnet/
        # bridge addresses a proxy cannot route to.
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _TLSHandler(self.tls_hostname))
        return opener.open(req, timeout=timeout)

    def list_models(self) -> list[str]:
        """GET /api/tags. Raises OllamaUnreachable if server is down."""
        try:
            with self._open(f"{self.endpoint}/api/tags",
                            self.timeout) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            raise OllamaError(
                f"Ollama HTTP {exc.code}: {body}",
                status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError,
                ConnectionError) as exc:
            raise OllamaUnreachable(
                f"Ollama is not reachable at {self.endpoint}: {exc}") from exc
        except (ValueError, UnicodeDecodeError) as exc:
            raise OllamaError(
                "Ollama returned a malformed response "
                "(not JSON)") from exc
        if not isinstance(data, dict):
            raise OllamaError(
                "Ollama returned a malformed response")
        return [m.get("name", "") for m in data.get("models", [])
                if isinstance(m, dict)]

    def chat(self, prompt: str, model: str | None = None) -> str:
        """POST /api/chat (non-streaming). Distinct errors, see module doc."""
        return self.chat_messages(
            [{"role": "user", "content": prompt}], model=model)

    def chat_messages(self, messages, model: str | None = None) -> str:
        """POST /api/chat with a role/content message list.

        Roles must be system/user/assistant with string content;
        anything else is OllamaError (never sent). A malformed
        response body (bad JSON, no message.content string) is
        OllamaError too — distinct from unreachable/model-missing.
        """
        clean = []
        for msg in messages or []:
            if not isinstance(msg, dict) \
                    or msg.get("role") not in ("system", "user",
                                               "assistant") \
                    or not isinstance(msg.get("content"), str):
                raise OllamaError("invalid chat message (role/content)")
            clean.append({"role": msg["role"],
                          "content": msg["content"]})
        if not clean:
            raise OllamaError("no chat messages to send")
        payload = json.dumps({
            "model": model or self.model,
            "messages": clean,
            "stream": False,
        }).encode("utf-8")
        req = urllib.request.Request(
            f"{self.endpoint}/api/chat", data=payload,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with self._open(req, self.timeout) as resp:
                try:
                    data = json.loads(resp.read())
                except (ValueError, UnicodeDecodeError) as exc:
                    raise OllamaError(
                        "Ollama returned a malformed response "
                        "(not JSON)") from exc
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:500]
            if exc.code == 404:
                raise OllamaModelMissing(
                    f"model {model or self.model!r} not found on "
                    f"{self.endpoint} (server IS up). "
                    f"Run: ollama pull {model or self.model}. "
                    f"Detail: {body}", status=404) from exc
            raise OllamaError(
                f"Ollama HTTP {exc.code}: {body}", status=exc.code) from exc
        except (urllib.error.URLError, TimeoutError,
                ConnectionError) as exc:
            raise OllamaUnreachable(
                f"Ollama is not reachable at {self.endpoint}: {exc}. "
                f"Start it: ollama serve (or systemctl --user start ollama).",
                ) from exc
        content = (data.get("message") or {}).get("content") \
            if isinstance(data, dict) else None
        if not isinstance(content, str):
            raise OllamaError(
                "Ollama returned a malformed response "
                "(no message.content)")
        return content
