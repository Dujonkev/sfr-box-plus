"""Constantes de SFR Box Plus."""

from datetime import timedelta

DOMAIN = "sfr_box_plus"
MANUFACTURER = "SFR"

CONF_TOKEN = "token"
CONF_TRACK_NEW = "track_new_devices"
CONF_TRACKED = "tracked_devices"

DEFAULT_HOST = "192.168.1.1"
UPDATE_INTERVAL = timedelta(seconds=30)
# Temps laissé à l'utilisateur pour appuyer sur le bouton WPS.
BUTTON_TIMEOUT = 120
