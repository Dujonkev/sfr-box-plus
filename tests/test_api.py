"""Tests du client de l'API SFR."""

from __future__ import annotations

from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.sfr_box_plus.api import (
    SfrBoxApiError,
    SfrBoxAuthError,
    SfrBoxClient,
    SfrBoxError,
    _parse,
)

from .conftest import (
    BUTTON_NOT_PUSHED,
    CHECK_TOKEN_OK,
    DSL,
    HOST,
    METHOD_NOT_FOUND,
    SYSTEM,
    TOKEN,
    URL,
    mock_box,
)


def _client(hass: HomeAssistant, token: str | None = None) -> SfrBoxClient:
    return SfrBoxClient(async_get_clientsession(hass), HOST, token)


async def test_public_data(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Infos box, WAN, fibre et appareils sans authentification."""
    mock_box(aioclient_mock)
    data = await _client(hass).fetch()
    assert data.system["product_id"] == "BOX8F-UBE-r0"
    assert data.wan["status"] == "up"
    assert data.ftth["status"] == "up"
    assert not data.authenticated
    hosts = data.hosts
    assert set(hosts) == {f"aa:bb:cc:00:00:0{i}" for i in range(1, 5)}
    assert hosts["aa:bb:cc:00:00:01"].connection == "wifi_5"
    assert hosts["aa:bb:cc:00:00:02"].connection == "wifi_2_4"
    assert hosts["aa:bb:cc:00:00:03"].connection == "ethernet"
    assert not hosts["aa:bb:cc:00:00:04"].online


async def test_token_keepalive(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Un jeton valide marque les données comme authentifiées."""
    mock_box(aioclient_mock)
    client = _client(hass, TOKEN)
    assert (await client.fetch()).authenticated
    assert client.token == TOKEN


async def test_token_expired(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Un jeton refusé est oublié, les données publiques restent disponibles."""
    mock_box(aioclient_mock, token_valid=False)
    client = _client(hass, TOKEN)
    data = await client.fetch()
    assert not data.authenticated
    assert client.token is None
    assert data.hosts


async def test_reboot_requires_token(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Sans jeton, le redémarrage est refusé sans appel réseau."""
    mock_box(aioclient_mock)
    with pytest.raises(SfrBoxAuthError):
        await _client(hass).reboot()
    await _client(hass, TOKEN).reboot()
    assert aioclient_mock.mock_calls[-1][0] == "POST"


async def test_wait_for_button(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """checkToken répond « bouton non pressé » puis OK avec pause entre essais."""
    answers = iter([BUTTON_NOT_PUSHED, BUTTON_NOT_PUSHED, CHECK_TOKEN_OK])

    async def _route(method, url, data):
        return AiohttpClientMockResponse(method, url, text=next(answers))

    aioclient_mock.get(URL, side_effect=_route)
    client = _client(hass)
    with patch("custom_components.sfr_box_plus.api.asyncio.sleep") as mock_sleep:
        assert await client.wait_for_button(TOKEN, max_wait=60) == TOKEN
    assert mock_sleep.call_count == 2
    assert client.token == TOKEN


async def test_wait_for_button_timeout(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Personne n'appuie : TimeoutError après le délai."""
    aioclient_mock.get(URL, text=BUTTON_NOT_PUSHED)
    with (
        patch("custom_components.sfr_box_plus.api.time.monotonic", side_effect=[0, 50, 130]),
        pytest.raises(TimeoutError),
    ):
        await _client(hass).wait_for_button(TOKEN, max_wait=120)


async def test_token_never_leaks_in_http_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Une erreur HTTP 500 sur un appel authentifié ne divulgue jamais le jeton."""
    secret = "super_secret_wps_token_987654321"
    aioclient_mock.post(URL, status=500, text="Internal Server Error")
    with pytest.raises(SfrBoxError) as err:
        await _client(hass, secret).reboot()
    assert secret not in str(err.value)
    assert "500" in str(err.value)
    assert err.value.__cause__ is None


async def test_keepalive_tolerates_missing_voip(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Une box sans VoIP (erreur 112) garde l'authentification active."""
    mock_box(aioclient_mock, voip=METHOD_NOT_FOUND)
    client = _client(hass, TOKEN)
    data = await client.fetch()
    assert data.authenticated
    assert data.voip == {}
    assert client.token == TOKEN


async def test_fetch_dsl_on_non_ftth_box(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Une box xDSL récupère les statistiques dsl.getInfo."""
    mock_box(
        aioclient_mock,
        system=SYSTEM.replace('net_infra="ftth"', 'net_infra="vdsl"'),
        ftth=METHOD_NOT_FOUND,
        dsl=DSL,
    )
    data = await _client(hass).fetch()
    assert data.ftth == {}
    assert data.dsl["rate_down"] == "42000"
    assert data.dsl["noise_down"] == "6.4"


async def test_unreachable(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Box injoignable -> SfrBoxError."""
    aioclient_mock.get(URL, exc=TimeoutError())
    with pytest.raises(SfrBoxError):
        await _client(hass).system_info()


def test_parse_errors() -> None:
    """Réponses invalides ou en erreur."""
    with pytest.raises(SfrBoxError):
        _parse("x", "<html>pas du xml")
    with pytest.raises(SfrBoxError):
        _parse("x", "<html/>")
    with pytest.raises(SfrBoxApiError) as err:
        _parse("x", '<rsp stat="fail"><err code="112" msg="Method not found"/></rsp>')
    assert err.value.code == "112"


def test_host_normalisation() -> None:
    """L'adresse accepte http:// et la barre finale."""
    assert SfrBoxClient(None, "http://192.168.1.1/").base_url == "http://192.168.1.1"  # type: ignore[arg-type]
    assert SfrBoxClient(None, " box.local ").base_url == "http://box.local"  # type: ignore[arg-type]
