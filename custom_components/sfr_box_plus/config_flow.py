"""Config flow SFR Box Plus : adresse de la box puis appui sur le bouton WPS."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import SfrBoxAuthError, SfrBoxButtonNotAllowed, SfrBoxClient, SfrBoxError
from .const import (
    BUTTON_TIMEOUT,
    CONF_SCAN_INTERVAL,
    CONF_TOKEN,
    CONF_TRACK_NEW,
    CONF_TRACKED,
    DEFAULT_HOST,
    DEFAULT_SCAN_INTERVAL,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)
CONF_PAIR_WPS = "pair_wps"


class SfrBoxPlusConfigFlow(ConfigFlow, domain=DOMAIN):
    """Ajout d'une box SFR."""

    VERSION = 1

    @callback
    def _async_save_and_abort(
        self,
        entry: ConfigEntry,
        reason: str = "reconfigure_successful",
        *,
        data_updates: Mapping[str, Any] | None = None,
        **changes: Any,
    ) -> ConfigFlowResult:
        """Enregistre les réglages, recharge et termine.

        L'écouteur de mise à jour ne recharge pas dans ce cas : on le fait ici.
        """
        if data_updates is not None:
            changes["data"] = {**entry.data, **data_updates}
        self.hass.config_entries.async_update_entry(entry, **changes)
        self.hass.config_entries.async_schedule_reload(entry.entry_id)
        return self.async_abort(reason=reason)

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

    def _cancel_pair_task(self) -> None:
        """Annule proprement une éventuelle tâche d'attente WPS en cours."""
        if self._pair_task is not None:
            if not self._pair_task.done():
                self._pair_task.cancel()
            self._pair_task = None

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
            data_schema=vol.Schema({vol.Required(CONF_HOST, default=self._host): str}),
            errors=errors,
        )

    async def async_step_pair_menu(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Appairer maintenant (fonctions avancées) ou plus tard."""
        return self.async_show_menu(
            step_id="pair_menu", menu_options=["pair", "pair_password", "skip"]
        )

    async def _async_wait_button(self) -> str:
        client = self._client()
        token, methods = await client.request_token()
        if methods and "button" not in methods and methods != "all":
            raise SfrBoxButtonNotAllowed(methods)
        return await client.wait_for_button(token, BUTTON_TIMEOUT)

    async def async_step_pair(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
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
        except asyncio.CancelledError:
            self._pair_error = "cancelled"
            return self.async_show_progress_done(next_step_id="pair_failed")
        except SfrBoxButtonNotAllowed:
            self._pair_error = "button_not_allowed"
            return self.async_show_progress_done(next_step_id="pair_failed")
        except SfrBoxError:
            _LOGGER.debug("Appairage avec la box SFR impossible", exc_info=True)
            self._pair_error = "cannot_connect"
            return self.async_show_progress_done(next_step_id="pair_failed")
        except Exception:
            _LOGGER.exception("Erreur inattendue lors de l'appairage avec la box SFR")
            self._pair_error = "unknown"
            return self.async_show_progress_done(next_step_id="pair_failed")
        return self.async_show_progress_done(next_step_id="finish")

    async def async_step_pair_failed(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Bouton non pressé à temps : réessayer ou continuer sans appairage."""
        self._cancel_pair_task()
        options = ["pair", "pair_password"]
        if self.source != SOURCE_REAUTH:
            options.append("skip")
        return self.async_show_menu(
            step_id="pair_failed",
            menu_options=options,
            description_placeholders={"reason": self._pair_error or "timeout"},
        )

    async def async_step_pair_password(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Appairage avec l'identifiant et le mot de passe de l'interface de la box."""
        self._cancel_pair_task()
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                self._token = await self._client().login(
                    user_input[CONF_USERNAME].strip(), user_input[CONF_PASSWORD]
                )
            except SfrBoxAuthError:
                errors["base"] = "invalid_auth"
            except SfrBoxError:
                _LOGGER.debug("Appairage par mot de passe impossible", exc_info=True)
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Erreur inattendue lors de l'appairage par mot de passe")
                errors["base"] = "unknown"
            else:
                return await self.async_step_finish()
        return self.async_show_form(
            step_id="pair_password",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_USERNAME, default="admin"): str,
                    vol.Required(CONF_PASSWORD): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.PASSWORD)
                    ),
                }
            ),
            errors=errors,
        )

    async def async_step_skip(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ajoute ou met à jour la box sans nouvel appairage."""
        self._cancel_pair_task()
        self._token = None
        return await self.async_step_finish()

    async def async_step_finish(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Crée l'entrée, ou met à jour le jeton / l'adresse."""
        self._cancel_pair_task()
        if self.source == SOURCE_REAUTH:
            return self._async_save_and_abort(
                self._get_reauth_entry(),
                "reauth_successful",
                data_updates={CONF_TOKEN: self._token},
            )
        if self.source == SOURCE_RECONFIGURE:
            updates: dict[str, Any] = {CONF_HOST: self._host}
            if self._token is not None:
                updates[CONF_TOKEN] = self._token
            return self._async_save_and_abort(
                self._get_reconfigure_entry(),
                data_updates=updates,
            )
        return self.async_create_entry(
            title=self._title,
            data={CONF_HOST: self._host, CONF_TOKEN: self._token},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change l'adresse de la box et/ou lance l'appairage par bouton WPS."""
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
                    if user_input.get(CONF_PAIR_WPS):
                        return self.async_show_menu(
                            step_id="pair_menu",
                            menu_options=["pair", "pair_password", "skip"],
                        )
                    return self._async_save_and_abort(entry, data_updates={CONF_HOST: self._host})
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_HOST, default=entry.data[CONF_HOST]): str,
                    vol.Optional(CONF_PAIR_WPS, default=False): bool,
                }
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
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
    """Options : appareils à suivre et intervalle de rafraîchissement."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choix des appareils suivis par la présence et de l'intervalle."""
        if user_input is not None:
            data = dict(user_input)
            if CONF_SCAN_INTERVAL in data:
                data[CONF_SCAN_INTERVAL] = int(data[CONF_SCAN_INTERVAL])
            return self.async_create_entry(data=data)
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
                    vol.Required(CONF_TRACK_NEW, default=options.get(CONF_TRACK_NEW, False)): bool,
                    vol.Optional(
                        CONF_SCAN_INTERVAL,
                        default=int(options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)),
                    ): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_SCAN_INTERVAL,
                            max=MAX_SCAN_INTERVAL,
                            step=1,
                            mode=NumberSelectorMode.BOX,
                            unit_of_measurement="s",
                        )
                    ),
                }
            ),
        )
