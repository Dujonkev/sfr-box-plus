"""Tests unitaires autonomes du client API SFR (sans dépendance Home Assistant)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from yarl import URL

try:
    from custom_components.sfr_box_plus import api as sfr_api
except ImportError:  # Exécution locale hors environnement Home Assistant.
    _API_PATH = (
        Path(__file__).resolve().parents[1] / "custom_components" / "sfr_box_plus" / "api.py"
    )
    _SPEC = importlib.util.spec_from_file_location("sfr_box_plus_api_standalone", _API_PATH)
    assert _SPEC is not None and _SPEC.loader is not None
    sfr_api = importlib.util.module_from_spec(_SPEC)
    sys.modules[_SPEC.name] = sfr_api
    _SPEC.loader.exec_module(sfr_api)


XML = '<?xml version="1.0" ?>\n<rsp stat="ok" version="1.0">\n{}\n</rsp>'
SECRET_TOKEN = "secret_wps_token_0123456789abcdef"


class _FakeResponse:
    def __init__(
        self,
        text: str = "",
        status: int = 200,
        reason: str = "OK",
        url: str = "http://192.168.1.1/api/1.0/",
    ) -> None:
        self._text = text
        self.status = status
        self.reason = reason
        self._url = URL(url)

    async def __aenter__(self) -> _FakeResponse:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    def raise_for_status(self) -> None:
        if self.status >= 400:
            req_info = aiohttp.RequestInfo(
                url=self._url,
                method="POST",
                headers={},
                real_url=self._url,
            )
            raise aiohttp.ClientResponseError(
                request_info=req_info,
                history=(),
                status=self.status,
                message=self.reason,
            )

    async def text(self) -> str:
        return self._text


class _FakeSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[tuple[str, dict[str, str], aiohttp.ClientTimeout]] = []

    def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, str],
        timeout: aiohttp.ClientTimeout,
    ) -> _FakeResponse:
        self.calls.append((method, dict(params), timeout))
        return self._handler(method, url, params, timeout)


async def test_client_response_error_never_leaks_wps_token() -> None:
    """ClientResponseError avec ?token=... ne divulgue jamais le jeton."""

    def _handler(
        method: str, url: str, params: dict[str, str], timeout: aiohttp.ClientTimeout
    ) -> _FakeResponse:
        full_url = f"{url}?method={params['method']}&token={params.get('token', '')}"
        return _FakeResponse(status=500, reason="Internal Server Error", url=full_url)

    client = sfr_api.SfrBoxClient(_FakeSession(_handler), "192.168.1.1", SECRET_TOKEN)  # type: ignore[arg-type]
    with pytest.raises(sfr_api.SfrBoxError) as exc_info:
        await client.reboot()

    message = str(exc_info.value)
    assert SECRET_TOKEN not in message
    assert "token=" not in message
    assert "HTTP 500" in message
    assert exc_info.value.__cause__ is None


async def test_generic_client_error_scrubs_token() -> None:
    """Même une aiohttp.ClientError contenant le jeton est assainie."""

    def _handler(
        method: str, url: str, params: dict[str, str], timeout: aiohttp.ClientTimeout
    ) -> _FakeResponse:
        raise aiohttp.ClientError(
            f"failed http://192.168.1.1/api/1.0/?method=system.reboot&token={SECRET_TOKEN}"
        )

    client = sfr_api.SfrBoxClient(_FakeSession(_handler), "192.168.1.1", SECRET_TOKEN)  # type: ignore[arg-type]
    with pytest.raises(sfr_api.SfrBoxError) as exc_info:
        await client.reboot()

    assert SECRET_TOKEN not in str(exc_info.value)
    assert "***" in str(exc_info.value)
    assert exc_info.value.__cause__ is None


async def test_keepalive_handles_method_not_found_and_stores_voip() -> None:
    """keepalive() tolère 112 Method not found et propage 115 AuthError."""
    responses = iter(
        [
            '<?xml version="1.0" ?><rsp stat="fail"><err code="112" msg="Method not found" /></rsp>',
            XML.format('<voip status="up" infra="ftth" hook_status="onhook" />'),
            '<?xml version="1.0" ?><rsp stat="fail"><err code="115" msg="Authentication needed" /></rsp>',
        ]
    )

    def _handler(
        method: str, url: str, params: dict[str, str], timeout: aiohttp.ClientTimeout
    ) -> _FakeResponse:
        return _FakeResponse(text=next(responses))

    client = sfr_api.SfrBoxClient(_FakeSession(_handler), "192.168.1.1", SECRET_TOKEN)  # type: ignore[arg-type]
    assert await client.keepalive() == {}
    assert await client.keepalive() == {"status": "up", "infra": "ftth", "hook_status": "onhook"}
    with pytest.raises(sfr_api.SfrBoxAuthError):
        await client.keepalive()


async def test_wait_for_button_backoff_and_clamped_timeout() -> None:
    """wait_for_button() fait une pause sur erreur 203 et borne le timeout au délai restant."""
    responses = iter(
        [
            '<?xml version="1.0" ?><rsp stat="fail"><err code="203" msg="Push button not pushed" /></rsp>',
            XML.format(f'<auth token="{SECRET_TOKEN}" />'),
        ]
    )
    session = _FakeSession(lambda m, u, p, t: _FakeResponse(text=next(responses)))
    client = sfr_api.SfrBoxClient(session, "192.168.1.1")  # type: ignore[arg-type]

    with (
        patch.object(sfr_api.time, "monotonic", side_effect=[100.0, 100.0, 100.0, 108.0]),
        patch.object(sfr_api.asyncio, "sleep", new_callable=AsyncMock) as mock_sleep,
    ):
        token = await client.wait_for_button(SECRET_TOKEN, max_wait=10.0)

    assert token == SECRET_TOKEN
    mock_sleep.assert_awaited_once_with(1.0)
    assert session.calls[0][2].total == pytest.approx(10.0)
    assert session.calls[1][2].total == pytest.approx(2.0)


async def test_fetch_parallel_and_dsl_only_when_non_ftth() -> None:
    """fetch() lance les appels publics et n'interroge dsl.getInfo que hors FTTH."""
    dsl_xml = XML.format(
        '<dsl status="up" rate_down="25000" rate_up="4000" noise_down="6.2" attenuation_down="12.8" />'
    )

    def _make_handler(infra: str):
        def _handler(
            method: str, url: str, params: dict[str, str], timeout: aiohttp.ClientTimeout
        ) -> _FakeResponse:
            m = params["method"]
            body = {
                "system.getInfo": XML.format(
                    f'<system product_id="NB6" net_infra="{infra}" version_mainfirmware="R4.0" />'
                ),
                "wan.getInfo": XML.format('<wan status="up" ip_addr="203.0.113.1" />'),
                "ftth.getInfo": XML.format('<ftth status="up" />')
                if infra == "ftth"
                else '<rsp stat="fail"><err code="112" msg="Method not found" /></rsp>',
                "dsl.getInfo": dsl_xml,
                "lan.getHostsList": XML.format(
                    '<host name="PC" ip="192.168.1.2" mac="AA:BB:CC:DD:EE:FF" iface="lan1" status="online" />'
                ),
                "wlan.getInfo": XML.format(
                    '<wlan active="on" channel="11"><wl0 ssid="SFR_TEST" /></wlan>'
                ),
            }[m]
            return _FakeResponse(text=body)

        return _handler

    # FTTH : pas d'appel dsl.getInfo.
    ftth_session = _FakeSession(_make_handler("ftth"))
    ftth_data = await sfr_api.SfrBoxClient(ftth_session, "192.168.1.1").fetch()  # type: ignore[arg-type]
    assert ftth_data.dsl == {}
    assert "dsl.getInfo" not in [p["method"] for _, p, _ in ftth_session.calls]

    # VDSL : dsl.getInfo appelé et parsé.
    vdsl_session = _FakeSession(_make_handler("vdsl"))
    vdsl_data = await sfr_api.SfrBoxClient(vdsl_session, "192.168.1.1").fetch()  # type: ignore[arg-type]
    assert vdsl_data.dsl["rate_down"] == "25000"
    assert sfr_api.as_float(vdsl_data.dsl["noise_down"]) == 6.2
    assert sfr_api.as_float("invalid") is None


def test_auth_hash_matches_sfr_algorithm() -> None:
    """Empreinte HMAC-SHA256(jeton, SHA256(valeur)) de l'identifiant puis du mot de passe."""
    import hashlib
    import hmac

    from custom_components.sfr_box_plus.api import auth_hash

    token = "43f6168e635b9a90774cc4d3212d5703c11c9302"
    expected = "".join(
        hmac.new(
            token.encode(), hashlib.sha256(v.encode()).hexdigest().encode(), hashlib.sha256
        ).hexdigest()
        for v in ("admin", "password")
    )
    assert auth_hash(token, "admin", "password") == expected
    assert len(expected) == 128


@pytest.mark.parametrize(
    ("iface", "expected"),
    [
        ("wlan0", "wifi_2_4"),
        ("wlan0.1", "wifi_2_4"),
        ("wl0", "wifi_2_4"),
        ("wl0.2", "wifi_2_4"),
        ("WL0.2", "wifi_2_4"),
        ("wlan1", "wifi_5"),
        ("wl1", "wifi_5"),
        ("wl1.1", "wifi_5"),
        ("lan1", "ethernet"),
        ("eth0", "ethernet"),
        ("", "unknown"),
        ("usb0", "unknown"),
    ],
)
def test_host_connection_types(iface: str, expected: str) -> None:
    """Reconnaît les interfaces Wi-Fi (wlan* et wl* NB6VAC) et Ethernet."""
    host = sfr_api.Host(
        mac="aa:bb:cc:dd:ee:ff",
        name="Test",
        ip="192.168.1.10",
        iface=iface,
        online=True,
    )
    assert host.connection == expected
