"""Test setup: run against the app/ package with safe placeholder settings.

Nothing here talks to Supabase, the language model or the speech services;
tests replace those calls with fakes.
"""
import os
import sys

APP_DIR = os.path.join(os.path.dirname(__file__), "..", "app")
sys.path.insert(0, os.path.abspath(APP_DIR))

os.environ.setdefault("SUPABASE_URL", "https://example.supabase.co")
os.environ.setdefault("SUPABASE_KEY", "test-key")
os.environ.setdefault("LLM_API_KEY", "test-key")
os.environ.setdefault("ADMIN_API_KEY", "test-admin-key")
os.environ.setdefault("DEVICE_TOKEN_SECRET", "test-device-secret")
os.environ.setdefault("TTS_PROVIDER", "edge")
for name in ("STORE_TRANSCRIPTS", "LLM_MODEL", "LLM_BASE_URL", "AZURE_SPEECH_KEY"):
    os.environ.pop(name, None)


class FakeQuery:
    """Records Supabase-style calls: table(...).insert(...).execute() etc."""

    def __init__(self, recorder, table, fail=False):
        self.recorder, self.table, self.fail = recorder, table, fail

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.recorder.append((self.table, method, args))
            return self
        return call

    def execute(self):
        if self.fail:
            raise RuntimeError("secret connection details")
        return type("Result", (), {"data": []})()


class FakeSupabase:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def table(self, name):
        return FakeQuery(self.calls, name, self.fail)
