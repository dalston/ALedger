"""Ollama error distinction — uses only stdlib http.server, no Ollama needed."""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from aledger.ai import (OllamaClient, OllamaModelMissing,
                        OllamaUnreachable)


def _server(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


def test_unreachable_is_not_missing_model():
    client = OllamaClient("http://127.0.0.1:1", timeout=2)
    with pytest.raises(OllamaUnreachable):
        client.list_models()


class _404Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(
            {"error": "model 'qwen3:8b' not found"}).encode())


def test_404_is_missing_model_not_unreachable():
    srv, url = _server(_404Handler)
    try:
        client = OllamaClient(url, model="qwen3:8b", timeout=5)
        with pytest.raises(OllamaModelMissing) as exc:
            client.chat("hello")
        assert exc.value.status == 404
        assert "ollama pull qwen3:8b" in str(exc.value)
    finally:
        srv.shutdown()


class _OkHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(
            {"models": [{"name": "qwen3:8b"}]}).encode())

    def do_POST(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(
            {"message": {"content": "hello back"}}).encode())


def test_chat_ok_and_list_models():
    srv, url = _server(_OkHandler)
    try:
        client = OllamaClient(url, timeout=5)
        assert client.list_models() == ["qwen3:8b"]
        assert client.chat("hi") == "hello back"
    finally:
        srv.shutdown()
