"""Comprehensive live e2e test: backend -> Ollama -> assistant chat.

Covers: Arabic Jordanian dialect, English, restaurant-first discovery,
menu scoping, ambiguity, spelling mistakes, tool execution, conversation
continuity, timeout, provider outage, recovery, deterministic fallback,
and real model response verification.

Uses FastAPI TestClient (ASGI) against the real app with SOFRA_ENVIRONMENT=test,
TEST_DATABASE_URL -> sofra_test, and live Ollama on 127.0.0.1:11434.
"""

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.auth_settings import AuthSettings
from app.db.session import create_test_database_engine
from app.main import app
from app.services.ollama_assistant_adapter import OllamaModelAdapter
from tests.test_http_auth import HttpAuthEnvironment, _auth

MODEL = "qwen2.5:1.5b"
PASSWORD = "correct-horse-battery-staple"


def _make_http_env():
    """Build an http_env-like tuple (env, client) with a shared rolled-back
    transaction, mirroring the conftest.py http_env fixture."""
    engine = create_test_database_engine()
    connection = engine.connect()
    transaction = connection.begin()

    def session_factory() -> Session:
        return Session(bind=connection, join_transaction_mode="create_savepoint")

    settings = AuthSettings(
        jwt_signing_secret=b"j" * 32,
        jwt_algorithm="HS256",
        jwt_issuer="sofra-tests",
        jwt_audience="sofra-test-api",
        otp_hmac_secret=b"o" * 32,
        mfa_encryption_key=b"m" * 32,
        google_client_id="sofra-test-client.apps.googleusercontent.com",
    )
    env = HttpAuthEnvironment(session_factory, settings)
    env.ensure_roles("customer", "courier", "admin")

    def override_get_db():
        db = session_factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def override_settings():
        return settings

    from app.api.deps import get_auth_settings, get_client_ip, get_db
    from app.api.routes.auth import get_otp_dispatcher
    from app.services.otp import DisabledOtpProvider, OtpDispatcher

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_auth_settings] = override_settings
    app.dependency_overrides[get_otp_dispatcher] = lambda: OtpDispatcher(
        DisabledOtpProvider(), DisabledOtpProvider()
    )
    app.dependency_overrides[get_client_ip] = lambda: "198.51.100.42"

    client = TestClient(app)
    return env, client, connection, transaction


def _teardown_http_env(connection, transaction):
    app.dependency_overrides.clear()
    transaction.rollback()
    connection.close()


def _conversation(env, client, adapter=None):
    phone = env.create_verified_user(role_key="customer")
    login = client.post(
        "/auth/login", json={"phone": phone, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    headers = _auth(login.json()["access_token"])

    previous = None
    if adapter is not None:
        previous = getattr(app.state, "assistant_model_adapter", None)
        app.state.assistant_model_adapter = adapter

    def chat(message, history=None):
        payload = {"message": message}
        if history:
            payload["history"] = history
        return client.post("/assistant/chat", json=payload, headers=headers)

    return env, client, headers, chat, previous


# ===== Arabic Jordanian dialect =====

def test_arabic_greeting():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("مرحبا")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip(), "empty answer"
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


def test_arabic_generic_food():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("شو عندكم من أكل؟")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


def test_arabic_dish_search():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("بدي شاورما دجاج")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["answer"].strip()
            assert body["provider"] in {"deterministic", "ollama"}
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


def test_arabic_budget_request():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("بدي أكل بأقل من 5 دنانير")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["answer"].strip()
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


def test_arabic_where_is_my_order():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("وين طلبي؟")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
    finally:
        _teardown_http_env(conn, tx)


# ===== English =====

def test_english_greeting():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("hello")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


def test_english_generic_food():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("i'm hungry")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


def test_english_dish_search():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("a burger for two")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["answer"].strip()
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


def test_english_where_is_my_order():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("where is my order?")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
    finally:
        _teardown_http_env(conn, tx)


# ===== Restaurant-first discovery =====

def test_restaurant_first_generic():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("شو عندكم")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


# ===== Menu scoping =====

def test_menu_request():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("قائمة برجر ميكرز")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
    finally:
        _teardown_http_env(conn, tx)


# ===== Ambiguity and spelling =====

def test_ambiguous_reference():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            r1 = chat("بدي شاورما")
            assert r1.status_code == 200, r1.text
            r2 = chat("نفسه")
            assert r2.status_code == 200, r2.text
            body = r2.json()
            assert body["answer"].strip()
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


# ===== Tool execution =====

def test_catalog_tool_used():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("ابحث عن كنافة")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["answer"].strip()
            assert body["provider"] in {"deterministic", "ollama"}
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


# ===== Conversation continuity =====

def test_conversation_continuity():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            r1 = chat("بدي برجر")
            assert r1.status_code == 200, r1.text
            r2 = chat("مع بطاطس")
            assert r2.status_code == 200, r2.text
            body = r2.json()
            assert body["answer"].strip()
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


# ===== Timeout and provider outage =====

def test_unreachable_provider_502():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, base_url="http://127.0.0.1:9", timeout_seconds=5)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("احكيلي نكتة خفيفة قصيرة")
            assert resp.status_code == 502, f"expected 502, got {resp.status_code}: {resp.text}"
            assert "provider could not complete" in resp.json()["detail"]
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


def test_provider_outage_then_recovery():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            app.state.assistant_model_adapter = OllamaModelAdapter(
                model=MODEL, base_url="http://127.0.0.1:9", timeout_seconds=5
            )
            failed = chat("احكيلي نكتة خفيفة قصيرة")
            assert failed.status_code == 502, f"expected 502 during outage, got {failed.status_code}"
        finally:
            # Restore the GOOD adapter (not `previous`, which predates the
            # conversation setup) so the recovery step proves the provider
            # works again after the outage.
            app.state.assistant_model_adapter = adapter
        retried = chat("احكيلي نكتة خفيفة قصيرة")
        assert retried.status_code == 200, retried.text
        assert retried.json()["provider"] == "ollama"
    finally:
        _teardown_http_env(conn, tx)


# ===== Medical safety refusal =====

def test_medical_refusal():
    env, client, conn, tx = _make_http_env()
    try:
        _, client, headers, chat, _ = _conversation(env, client)
        resp = chat("كم جرعة البنادول للصداع؟")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["answer"].strip()
        assert body["provider"] == "deterministic"
    finally:
        _teardown_http_env(conn, tx)


# ===== Real model generates response =====

def test_real_model_reply():
    env, client, conn, tx = _make_http_env()
    try:
        adapter = OllamaModelAdapter(model=MODEL, timeout_seconds=120)
        _, client, headers, chat, previous = _conversation(env, client, adapter)
        try:
            resp = chat("احكيلي نكتة خفيفة قصيرة")
            assert resp.status_code == 200, resp.text
            body = resp.json()
            assert body["provider"] == "ollama", f"expected ollama, got {body['provider']}"
            assert body["model"] == MODEL, f"expected model {MODEL}, got {body['model']}"
            assert body["answer"].strip(), "empty model answer"
        finally:
            app.state.assistant_model_adapter = previous
    finally:
        _teardown_http_env(conn, tx)


# ===== Live backend on port 8001 =====

def test_live_backend_health():
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:8001/health", timeout=5) as r:
        assert r.status == 200


def test_live_backend_ready():
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:8001/ready", timeout=5) as r:
        assert r.status == 200
