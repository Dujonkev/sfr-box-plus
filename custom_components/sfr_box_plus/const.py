"""Constantes de SFR Box Plus."""

from __future__ import annotations

from datetime import timedelta

DOMAIN = "sfr_box_plus"
MANUFACTURER = "SFR"

CONF_TOKEN = "token"
CONF_TRACK_NEW = "track_new_devices"
CONF_TRACKED = "tracked_devices"
CONF_SCAN_INTERVAL = "scan_interval"

DEFAULT_HOST = "192.168.1.1"
DEFAULT_SCAN_INTERVAL = 30
MIN_SCAN_INTERVAL = 10
MAX_SCAN_INTERVAL = 300
UPDATE_INTERVAL = timedelta(seconds=DEFAULT_SCAN_INTERVAL)
# Temps laissé à l'utilisateur pour appuyer sur le bouton WPS.
BUTTON_TIMEOUT = 120

# Événement émis quand un appareil jamais vu se connecte à la box.
EVENT_NEW_DEVICE = f"{DOMAIN}_new_device"

# Services.
SERVICE_RESET_OUTAGES = "reset_outages"
SERVICE_FORGET_KNOWN_HOSTS = "forget_known_hosts"
SERVICE_WAKE_ON_LAN = "wake_on_lan"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_MAC = "mac"
ATTR_BROADCAST = "broadcast"
