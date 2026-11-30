"""End-to-end tests for BolKar FastAPI backend, SQLite ledger, and fallback parser."""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    db_file = tmp_path / "test_khata.db"
    monkeypatch.setattr(main, "DB_PATH", db_file)
    monkeypatch.setenv("GEMINI_API_KEY", "")
    main.init_db(force_reset=True)
    with TestClient(main.app) as test_client:
        yield test_client


def test_serves_frontend_and_health(client: TestClient) -> None:
    root_res = client.get("/")
    assert root_res.status_code == 200
    assert "BolKar" in root_res.text

    health_res = client.get("/api/health")
    assert health_res.status_code == 200
    data = health_res.json()
    assert data["status"] == "ok"
    assert data["gemini_configured"] is False


def test_initial_seeded_ledger(client: TestClient) -> None:
    res = client.get("/api/ledger")
    assert res.status_code == 200
    payload = res.json()
    names = {c["name"] for c in payload["customers"]}
    assert names == {"Ramesh Sharma", "Suresh Patel", "Lakshmi Devi", "Venkatesh Rao"}
    assert payload["summary"]["today_cash"] == 320.0
    assert payload["summary"]["today_upi"] == 450.0


def test_hinglish_add_credit_updates_ramesh(client: TestClient) -> None:
    res = client.post(
        "/api/parse-voice",
        json={"text": "Ramesh bhai ke khate mein 2 kilo chini aur 1 litre tel likh do, 240 rupaye"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["parser_source"] == "fallback"
    assert data["parsed"]["action"] == "ADD_CREDIT"
    assert data["parsed"]["customer_name"] == "Ramesh Sharma"
    assert data["parsed"]["amount"] == 240.0
    assert "Chini" in data["parsed"]["items"]
    assert data["customer"]["balance"] == 720.0


def test_cash_settlement_clears_suresh(client: TestClient) -> None:
    res = client.post(
        "/api/parse-voice",
        json={"text": "Received 500 cash from Suresh, clear his balance"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["parsed"]["action"] == "SETTLE_PAYMENT"
    assert data["parsed"]["payment_mode"] == "CASH"
    assert data["parsed"]["customer_name"] == "Suresh Patel"
    assert data["customer"]["balance"] == 0.0
    assert data["ledger"]["summary"]["today_cash"] == 820.0


def test_telugu_english_upi_settlement(client: TestClient) -> None:
    res = client.post(
        "/api/parse-voice",
        json={"text": "Venkatesh garu 300 PhonePe UPI chesaru, account lo update cheyi"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["parsed"]["action"] == "SETTLE_PAYMENT"
    assert data["parsed"]["payment_mode"] == "UPI"
    assert data["parsed"]["customer_name"] == "Venkatesh Rao"
    assert data["parsed"]["amount"] == 300.0
    assert data["customer"]["balance"] == 350.0
    assert data["ledger"]["summary"]["today_upi"] == 750.0


def test_check_balance_and_new_customer_and_reset(client: TestClient) -> None:
    chk = client.post(
        "/api/parse-voice",
        json={"text": "Lakshmi Devi ka balance kitna baki hai batao"},
    )
    assert chk.status_code == 200
    assert chk.json()["parsed"]["action"] == "CHECK_BALANCE"
    assert chk.json()["customer"]["balance"] == 315.0

    new_cust = client.post(
        "/api/parse-voice",
        json={"text": "Anita ji ke khate mein 5 kg atta aur 1 kg dal add karo 360 rs"},
    )
    assert new_cust.status_code == 200
    assert new_cust.json()["parsed"]["customer_name"] == "Anita"
    assert new_cust.json()["customer"]["balance"] == 360.0

    reset = client.post("/api/reset-demo")
    assert reset.status_code == 200
    assert len(reset.json()["ledger"]["customers"]) == 4


def test_invalid_gemini_key_gracefully_falls_back(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "invalid-key-should-fallback")
    res = client.post(
        "/api/parse-voice",
        json={"text": "Ramesh bhai ke khate mein 1 kg chini likh do 50 rupaye"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["parser_source"] == "fallback"
    assert data["customer"]["balance"] == 530.0
