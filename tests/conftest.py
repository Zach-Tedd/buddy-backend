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
    """Records Supabase-style calls: table(...).insert(...).execute() etc.
    Selects return the rows given for the table (filters are not applied, so
    tests give exactly the rows they need); inserts echo the row with an id."""

    def __init__(self, db, table):
        self.db, self.table = db, table
        self.op, self.payload = None, None

    def __getattr__(self, method):
        def call(*args, **kwargs):
            self.db.calls.append((self.table, method, args))
            if method in ("select", "insert", "update", "upsert", "delete"):
                self.op, self.payload = method, (args[0] if args else None)
            return self
        return call

    def execute(self):
        if self.db.fail:
            raise RuntimeError("secret connection details")
        if self.op == "select":
            rows = self.db.data.get(self.table, [])
        elif self.op == "insert" and isinstance(self.payload, dict):
            rows = [{"id": f"new-{self.table}", **self.payload}]
        else:
            rows = []
        return type("Result", (), {"data": rows})()


class FakeSupabase:
    def __init__(self, fail=False, data=None):
        self.calls = []
        self.fail = fail
        self.data = data or {}

    def table(self, name):
        return FakeQuery(self, name)

    def writes(self, table, method="insert"):
        return [args[0] for t, m, args in self.calls if t == table and m == method]
