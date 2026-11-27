"""Contract tests for the OpenCode HTTP adapter."""

import json

import httpx
import pytest

from adapters.base import (
    AuthenticationError,
    BackendType,
    SessionConfig,
)
from adapters.opencode_adapter import OpenCodeAdapter


def make_adapter(handler):
    return OpenCodeAdapter(
        base_url="http://runtime.test",
        password="secret",
        version="2.0.32",
        transport=httpx.MockTransport(handler),
    )


@pytest.mark.asyncio
async def test_validate_auth_calls_info():
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization", "")
        return httpx.Response(200, json={"version": "2.0.32", "pid": 1})

    adapter = make_adapter(handler)
    assert await adapter.validate_auth(BackendType.API) is True
    assert seen["path"] == "/api/info"
    assert seen["auth"].startswith("Basic ")
    await adapter.close()


@pytest.mark.asyncio
async def test_validate_auth_missing_credentials():
    adapter = OpenCodeAdapter()
    with pytest.raises(AuthenticationError):
        await adapter.validate_auth(BackendType.API)
    await adapter.close()


@pytest.mark.asyncio
async def test_invalid_credentials_map_to_auth_error():
    def handler(request):
        return httpx.Response(401, json={"_tag": "UnauthorizedError"})

    adapter = make_adapter(handler)
    with pytest.raises(AuthenticationError):
        await adapter.validate_auth(BackendType.API)
    await adapter.close()


@pytest.mark.asyncio
async def test_start_session_sends_location_and_model():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {"id": "ses_new"}})

    adapter = make_adapter(handler)
    session_id = await adapter.start_session(
        SessionConfig(
            project_dir="/tmp/project",
            backend_type=BackendType.API,
            provider="prov",
            model="model-1",
        )
    )
    assert session_id == "ses_new"
    assert captured["body"]["location"] == {"directory": "/tmp/project"}
    assert captured["body"]["model"] == {"id": "model-1", "providerID": "prov"}
    await adapter.close()


@pytest.mark.asyncio
async def test_send_message_returns_runtime_id():
    def handler(request):
        assert request.url.path == "/api/session/ses_1/prompt"
        assert json.loads(request.content) == {"text": "hello"}
        return httpx.Response(200, json={"data": {"id": "msg_1"}})

    adapter = make_adapter(handler)
    assert await adapter.send_message("ses_1", "hello") == "msg_1"
    await adapter.close()


@pytest.mark.asyncio
async def test_permission_decision_mapping():
    capture = {}

    def handler(request):
        capture["decision"] = json.loads(request.content)["decision"]
        return httpx.Response(204)

    adapter = make_adapter(handler)
    await adapter.request_permission_decision("ses_1", "per_1", approved=True)
    assert capture["decision"] == "once"
    await adapter.request_permission_decision("ses_1", "per_2", approved=True, always=True)
    assert capture["decision"] == "always"
    await adapter.request_permission_decision("ses_1", "per_3", approved=False)
    assert capture["decision"] == "reject"
    await adapter.close()


@pytest.mark.asyncio
async def test_import_remaps_session_and_message_ids():
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        return httpx.Response(200, json={"data": {"id": captured["body"]["info"]["id"]}})

    adapter = make_adapter(handler)
    new_id = await adapter.import_session(
        {
            "info": {"id": "ses_original", "title": "T", "outcome": "failed"},
            "messages": [
                {"id": "msg_original", "type": "user", "text": "hi"},
            ],
        },
        "/tmp/project",
    )

    assert new_id != "ses_original"
    assert captured["body"]["info"]["id"] == new_id
    assert "outcome" not in captured["body"]["info"]
    assert captured["body"]["messages"][0]["id"] != "msg_original"
    assert captured["body"]["location"] == {"directory": "/tmp/project"}
    await adapter.close()


@pytest.mark.asyncio
async def test_capabilities_are_honest():
    adapter = OpenCodeAdapter()
    caps = await adapter.capabilities()
    assert caps.supports_permissions is True
    assert caps.supports_questions is True
    assert caps.supports_export is True
    assert caps.supports_import is True
    assert caps.supports_streaming is False
    assert caps.auth_type == "basic"
    await adapter.close()


@pytest.mark.asyncio
async def test_provider_and_credential_methods_strip_secrets():
    def handler(request):
        if request.url.path == "/api/provider":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "opencode-go",
                            "name": "OpenCode Go",
                            "integrationID": "opencode",
                            "settings": {"apiKey": "secret-key"},
                            "headers": {"x-secret": "value"},
                        }
                    ]
                },
            )
        if request.url.path == "/api/credential":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": "cred_1",
                            "integrationID": "opencode",
                            "label": "Personal",
                            "active": True,
                            "value": {
                                "type": "oauth",
                                "methodID": "device",
                                "refresh": "refresh-secret",
                                "access": "access-secret",
                                "expires": 1795548676035,
                                "metadata": {
                                    "orgName": "Personal",
                                    "email": "user@example.com",
                                    "accountID": "acc_1",
                                },
                            },
                        }
                    ]
                },
            )
        if request.url.path == "/api/credential/cred_1/activate":
            return httpx.Response(200, json={"data": {"active": True}})
        return httpx.Response(404)

    adapter = make_adapter(handler)
    providers = await adapter.list_providers()
    credentials = await adapter.list_credentials()
    await adapter.activate_credential("cred_1")

    assert providers[0]["id"] == "opencode-go"
    assert "settings" not in providers[0]
    assert "headers" not in providers[0]
    assert credentials[0]["label"] == "Personal"
    assert "value" not in credentials[0]
    assert "refresh-secret" not in str(credentials)
    assert "access-secret" not in str(credentials)
    await adapter.close()
