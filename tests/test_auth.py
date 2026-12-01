import time

import auth


DEVICE = {"id": "row-1", "device_id": "aa:bb:cc:dd:ee:ff"}


def test_token_round_trip():
    token = auth.issue_device_token(DEVICE)
    data = auth.verify_device_token(token, "AA:BB:CC:DD:EE:FF")
    assert data["d"] == "row-1"


def test_token_rejects_other_mac_and_tampering():
    token = auth.issue_device_token(DEVICE)
    assert auth.verify_device_token(token, "11:22:33:44:55:66") is None
    payload, sig = token.split(".")
    assert auth.verify_device_token(f"{payload}.{'0' * len(sig)}", None) is None


def test_token_expires(monkeypatch):
    token = auth.issue_device_token(DEVICE)
    monkeypatch.setattr(time, "time", lambda: 10 ** 12)
    assert auth.verify_device_token(token, None) is None
