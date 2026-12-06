"""Config flow SFR Box Plus : adresse de la box puis appui sur le bouton WPS."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .api import SfrBoxClient, SfrBoxError
from .const import (
    BUTTON_TIMEOUT,
    CONF_TOKEN,
    CONF_TRACK_NEW,
    CONF_TRACKED,
    DEFAULT_HOST,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class SfrBoxPlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout d'une box SFR."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialise le flow."""
        self._host: str = DEFAULT_HOST
        self._title = "SFR Box"
        self._token: str | None = None
        self._pair_task: asyncio.Task[str] | None = None
        self._pair_error: str | None = None

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SfrBoxPlusOptionsFlow:
        """Options de l'intégration."""
        return SfrBoxPlusOptionsFlow()

    def _client(self) -> SfrBoxClient:
        return SfrBoxClient(async_get_clientsession(self.hass), self._host)

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Adresse de la box."""
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            try:
                system = await self._client().system_info()
            except SfrBoxError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Erreur inattendue en contactant la box SFR")
                errors["base"] = "unknown"
            else:
                mac = system.get("mac_addr", "").lower()
                if not mac:
                    errors["base"] = "not_sfr_box"
                else:
                    await self.async_set_unique_id(mac)
                    self._abort_if_unique_id_configured(updates={CONF_HOST: self._host})
                    if model := system.get("product_id"):
                        self._title = f"SFR Box ({model})"
                    return await self.async_step_pair_menu()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=self._host): str}
            ),
            errors=errors,
        )

    async def async_step_pair_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Appairer maintenant (fonctions avancées) ou plus tard."""
        return self.async_show_menu(step_id="pair_menu", menu_options=["pair", "skip"])

    async def _async_wait_button(self) -> str:
        client = self._client()
        token, methods = await client.request_token()
        if methods and "button" not in methods and methods != "all":
            raise SfrBoxError(f"Appairage par bouton non proposé ({methods})")
        return await client.wait_for_button(token, BUTTON_TIMEOUT)

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Attend l'appui sur le bouton WPS de la box."""
        if self._pair_task is None:
            self._pair_error = None
            self._pair_task = self.hass.async_create_task(self._async_wait_button())
        if not self._pair_task.done():
            return self.async_show_progress(
                step_id="pair",
                progress_action="wait_button",
                progress_task=self._pair_task,
                description_placeholders={"seconds": str(BUTTON_TIMEOUT)},
            )
        task, self._pair_task = self._pair_task, None
        try:
            self._token = task.result()
        except TimeoutError:
            self._pair_error = "timeout"
            return self.async_show_progress_done(next_step_id="pair_failed")
        except SfrBoxError:
            _LOGGER.debug("Appairage avec la box SFR impossible", exc_info=True)
            self._pair_error = "cannot_connect"
            return self.async_show_progress_done(next_step_id="pair_failed")
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_pair_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bouton non pressé à temps : réessayer ou continuer sans appairage."""
        options = ["pair"] if self.source == "reauth" else ["pair", "skip"]
        return self.async_show_menu(
            step_id="pair_failed",
            menu_options=options,
            description_placeholders={"reason": self._pair_error or "timeout"},
        )

    async def async_step_skip(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ajoute la box sans appairage (données publiques uniquement)."""
        self._token = None
        return await self.async_step_finish()

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Crée l'entrée, ou met à jour le jeton lors d'un réappairage."""
        if self.source == "reauth":
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(),
                data_updates={CONF_TOKEN: self._token},
            )
        return self.async_create_entry(
            title=self._title,
            data={CONF_HOST: self._host, CONF_TOKEN: self._token},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change l'adresse de la box (même box, MAC identique)."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            self._host = user_input[CONF_HOST].strip()
            try:
                system = await self._client().system_info()
            except SfrBoxError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Erreur inattendue en contactant la box SFR")
                errors["base"] = "unknown"
            else:
                mac = system.get("mac_addr", "").lower()
                if not mac:
                    errors["base"] = "not_sfr_box"
                else:
                    await self.async_set_unique_id(mac)
                    self._abort_if_unique_id_mismatch(reason="wrong_box")
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_HOST: self._host}
                    )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str}
            ),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Jeton expiré : on propose de réappuyer sur le bouton."""
        self._host = entry_data[CONF_HOST]
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirme avant de lancer l'attente du bouton."""
        if user_input is not None:
            return await self.async_step_pair()
        return self.async_show_form(step_id="reauth_confirm")


class SfrBoxPlusOptionsFlow(OptionsFlow):
    """Options : appareils à suivre."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choix des appareils suivis par la présence."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        options = dict(self.config_entry.options)
        current = [m.lower() for m in options.get(CONF_TRACKED, [])]
        hosts: dict[str, str] = {}
        coordinator = getattr(self.config_entry, "runtime_data", None)
        if coordinator is not None and coordinator.data is not None:
            for mac, host in sorted(
                coordinator.data.hosts.items(), key=lambda i: (i[1].name or "~", i[0])
            ):
                label = f"{host.name} ({mac.upper()})" if host.name else mac.upper()
                hosts[mac] = label
        for mac in current:
            hosts.setdefault(mac, mac.upper())
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Optional(CONF_TRACKED, default=current): SelectSelector(
                        SelectSelectorConfig(
                            options=[
                                SelectOptionDict(value=mac, label=label)
                                for mac, label in hosts.items()
                            ],
                            multiple=True,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(
                        CONF_TRACK_NEW, default=options.get(CONF_TRACK_NEW, False)
                    ): bool,
                }
            ),
        )
