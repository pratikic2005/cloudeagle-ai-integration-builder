"""The Vercel entry point must accept the platform's own host name, whatever HOST the platform sets."""
from __future__ import annotations

import importlib.util
import json
import os
import threading
import unittest
import urllib.error
import urllib.request
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from app import server
from app.config import Settings

ENTRY = Path(__file__).resolve().parent.parent / "api" / "index.py"


class VercelEntryPoint(unittest.TestCase):
    def load(self, **env):
        self.addCleanup(server.configure, Settings())
        with mock.patch.dict(os.environ, env):
            spec = importlib.util.spec_from_file_location("vercel_index_test", ENTRY)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        return module

    def get(self, handler, path, host):
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        req = urllib.request.Request(f"http://127.0.0.1:{httpd.server_port}{path}", headers={"Host": host})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status
        except urllib.error.HTTPError as exc:
            exc.close()
            return exc.code

    def test_vercel_host_is_accepted_even_if_the_platform_sets_a_loopback_host(self):
        for platform_host in ("127.0.0.1", "localhost", "0.0.0.0", None):
            with self.subTest(platform_host=platform_host):
                env = {"HOST": platform_host} if platform_host else {}
                module = self.load(**env)
                self.assertTrue(issubclass(module.handler, BaseHTTPRequestHandler))
                self.assertIs(module.handler.settings, server.Handler.settings)
                self.assertFalse(server.Handler.settings.local_only)
                self.assertEqual(self.get(module.handler, "/healthz", "my-app.vercel.app"), 200)

    def test_function_is_declared_the_way_vercel_detects_it(self):
        """Vercel's build scans api/index.py for a literal class; `handler = Handler` made it report no function."""
        self.assertRegex(ENTRY.read_text(encoding="utf-8"), re.compile(r"^class handler\(BaseHTTPRequestHandler\):", re.M))

    def test_the_declared_class_serves_the_whole_app(self):
        module = self.load()
        for name in ("do_GET", "do_POST", "_enter", "_send", "_api_get", "_view", "log_message"):
            self.assertIs(getattr(module.handler, name), getattr(server.Handler, name), name)

    def test_project_uses_file_based_functions_not_a_framework_preset(self):
        """With the Python framework preset Vercel ignores api/index.py and auto-detects another entry file (app/server.py),
        which has default local-only settings and answers every request with 403. `framework: null` forces file-based mode."""
        config = json.loads((ENTRY.parent.parent / "vercel.json").read_text(encoding="utf-8"))
        self.assertIn("framework", config)
        self.assertIsNone(config["framework"])
        self.assertEqual(config["rewrites"], [{"source": "/(.*)", "destination": "/api/index"}])
        self.assertIn("api/index.py", config["functions"])

    def test_writable_folders_are_redirected_to_tmp(self):
        self.addCleanup(server.configure, Settings())
        with mock.patch.dict(os.environ, clear=False):
            for name in ("RUNS_DIR", "GENERATIONS_DIR"):
                os.environ.pop(name, None)
            spec = importlib.util.spec_from_file_location("vercel_index_test2", ENTRY)
            spec.loader.exec_module(importlib.util.module_from_spec(spec))
            self.assertEqual(os.environ["RUNS_DIR"], "/tmp/integration-builder/runs")
            self.assertEqual(os.environ["GENERATIONS_DIR"], "/tmp/integration-builder/generations")


if __name__ == "__main__":
    unittest.main()
