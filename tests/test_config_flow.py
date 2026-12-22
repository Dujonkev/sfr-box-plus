"""Tests du config flow (adresse + bouton WPS)."""

from __future__ import annotations

from unittest.mock import patch

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.sfr_box_plus.api import SfrBoxAuthError
from custom_components.sfr_box_plus.const import CONF_TOKEN, DOMAIN

from .conftest import BOX_MAC, HOST, TOKEN, URL, mock_box

WAIT = "custom_components.sfr_box_plus.config_flow.SfrBoxClient.wait_for_button"
SETUP = "custom_components.sfr_box_plus.async_setup_entry"


async def _start(hass: HomeAssistant) -> dict:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})


async def _pair(hass: HomeAssistant, flow_id: str) -> dict:
    result = await hass.config_entries.flow.async_configure(flow_id, {"next_step_id": "pair"})
    if result["type"] is FlowResultType.SHOW_PROGRESS:
        await hass.async_block_till_done()
        result = await hass.config_entries.flow.async_configure(flow_id)
    return result


async def test_pair_with_button(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Adresse, appui sur le bouton, création de l'entrée avec le jeton."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "pair_menu"
    with patch(WAIT, return_value=TOKEN), patch(SETUP, return_value=True):
        result = await _pair(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "SFR Box (BOX8F-UBE-r0)"
    assert result["data"] == {"host": HOST, CONF_TOKEN: TOKEN}
    assert result["result"].unique_id == BOX_MAC


async def test_skip_pairing(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Sans appairage : entrée créée sans jeton."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "skip"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] is None


async def test_button_timeout_then_retry(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Bouton non pressé : menu d'échec, puis nouvel essai réussi."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    with patch(WAIT, side_effect=TimeoutError):
        result = await _pair(hass, result["flow_id"])
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "pair_failed"
    with patch(WAIT, return_value=TOKEN), patch(SETUP, return_value=True):
        result = await _pair(hass, result["flow_id"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_TOKEN] == TOKEN


async def test_cannot_connect(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Box injoignable."""
    aioclient_mock.get(URL, exc=TimeoutError())
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Une même box ne peut être ajoutée qu'une fois."""
    config_entry.add_to_hass(hass)
    mock_box(aioclient_mock)
    result = await _start(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Réappairage : nouvel appui sur le bouton, jeton mis à jour."""
    config_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(config_entry, data={"host": HOST, CONF_TOKEN: None})
    mock_box(aioclient_mock)
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    with patch(WAIT, return_value="nouveau"), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            await hass.async_block_till_done()
            result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_TOKEN] == "nouveau"


async def test_options(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Options : choix des appareils suivis."""
    mock_box(aioclient_mock)
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    labels = result["data_schema"].schema["tracked_devices"].config["options"]
    assert {"value": "aa:bb:cc:00:00:04", "label": "Tablette (AA:BB:CC:00:00:04)"} in labels
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            "tracked_devices": ["aa:bb:cc:00:00:04"],
            "track_new_devices": False,
            "scan_interval": 60,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {
        "tracked_devices": ["aa:bb:cc:00:00:04"],
        "track_new_devices": False,
        "scan_interval": 60,
    }


async def test_reconfigure(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Changement d'adresse de la même box."""
    config_entry.add_to_hass(hass)
    mock_box(aioclient_mock)
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"


async def test_reconfigure_pair_wps(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Un utilisateur ayant ignoré WPS peut appairer la box plus tard via Reconfigurer."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id=BOX_MAC, data={"host": HOST, CONF_TOKEN: None})
    entry.add_to_hass(hass)
    mock_box(aioclient_mock)
    result = await entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    with patch(WAIT, return_value="later_token"), patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"host": HOST, "pair_wps": True}
        )
        assert result["type"] is FlowResultType.MENU
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"next_step_id": "pair"}
        )
        if result["type"] is FlowResultType.SHOW_PROGRESS:
            await hass.async_block_till_done()
            result = await hass.config_entries.flow.async_configure(result["flow_id"])
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_TOKEN] == "later_token"


async def test_pair_unexpected_error(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Une erreur inattendue durant l'attente WPS renvoie vers pair_failed."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    with patch(WAIT, side_effect=RuntimeError("boom")):
        result = await _pair(hass, result["flow_id"])
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "pair_failed"


async def test_reconfigure_wrong_box(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Une autre box à cette adresse : refus."""
    entry = MockConfigEntry(domain=DOMAIN, unique_id="00:11:22:33:44:55", data={"host": HOST})
    entry.add_to_hass(hass)
    mock_box(aioclient_mock)
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"host": HOST})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_box"


async def test_pair_with_password(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """Box sans bouton (NB6…) : appairage avec l'identifiant et le mot de passe."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pair_password"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "pair_password"
    with patch(SETUP, return_value=True):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "admin", "password": "secret"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {"host": HOST, CONF_TOKEN: TOKEN}
    check = [
        call
        for call in aioclient_mock.mock_calls
        if call[1].query.get("method") == "auth.checkToken"
    ]
    assert check and len(check[-1][1].query["hash"]) == 128
    assert "secret" not in str(result["data"])


async def test_pair_with_wrong_password(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Mot de passe refusé : le formulaire réapparaît avec une erreur."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "pair_password"}
    )
    with patch(
        "custom_components.sfr_box_plus.config_flow.SfrBoxClient.login",
        side_effect=SfrBoxAuthError("204"),
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"username": "admin", "password": "faux"}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_auth"}


async def test_button_not_allowed_offers_password(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Box qui refuse le bouton : l'échec propose le mot de passe."""
    mock_box(aioclient_mock)
    result = await _start(hass)
    with patch(
        "custom_components.sfr_box_plus.config_flow.SfrBoxClient.request_token",
        return_value=("tok", "passwd"),
    ):
        result = await _pair(hass, result["flow_id"])
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "pair_failed"
    assert "pair_password" in result["menu_options"]
    assert result["description_placeholders"]["reason"] == "button_not_allowed"
