# Journal des versions

## 0.8.2

- **Blueprint « Mode nuit des voyants LED »** ([#16](https://github.com/Dujonkev/sfr-box-plus/issues/16)) : correction des identifiants de déclencheur `"off"` / `"on"` qui empêchaient le chargement de l'automatisation.
- **Blueprint « Alerte santé réseau ou CGNAT »** ([#17](https://github.com/Dujonkev/sfr-box-plus/issues/17)) : l'automatisation se charge désormais normalement lorsque le capteur CGNAT facultatif est laissé vide.
- **Blueprint « Changement d'adresse IP WAN »** ([#18](https://github.com/Dujonkev/sfr-box-plus/issues/18)) : la notification est bien envoyée même lorsque l'adresse IP passe par « inconnu » pendant une coupure, sans fausse alerte au démarrage ni si la même IP revient.
- **Blueprint « Redémarrage auto si internet est coupé »** ([#19](https://github.com/Dujonkev/sfr-box-plus/issues/19)) : n'annonce plus un redémarrage qui n'a pas eu lieu quand la box n'est plus appairée, et prévient que la box doit être réappairée.
- Merci à `@chpego` pour ses rapports détaillés et ses tests automatisés !

## 0.8.1

- **Wi-Fi sur NB6VAC** : les interfaces `wl0`, `wl0.*` (Wi-Fi 2,4 GHz / invité) et `wl1` / `wl1.*` (Wi-Fi 5 GHz) sont désormais reconnues dans les compteurs d'appareils Wi-Fi et les traceurs (merci à SoG sur le forum HACF pour son diagnostic !).

## 0.8.0

- **Détection CGNAT** : nouveau capteur binaire `cgnat` qui signale si l'IPv4 WAN est derrière un CGNAT (`100.64.0.0/10`) ou une IP privée.
- **Score de santé réseau** : capteur `network_health` (0–100 %) calculé à partir de l'état WAN, du lien FTTH/DSL, de la température, des coupures du jour, du CGNAT et d'IPv6.
- **Voyants LED de la box (mode nuit / éco)** : interrupteur `leds` pour allumer ou éteindre les LEDs de la box (quand exposées par le modèle).
- **Bouton d'appairage WPS** : bouton `wps` pour lancer une session d'appairage client WPS sur le Wi-Fi.
- **Appel VoIP en cours** : capteur binaire `voip_in_call` (détection `offhook` quand la box l'expose).
- **Action Wake-on-LAN (`sfr_box_plus.wake_on_lan`)** : réveille un appareil du réseau par son adresse MAC ou par son nom connu par la box.
- Merci à SocrateMobile sur le forum HACF pour ses suggestions !

## 0.7.3

- **Carte** : l'unité « Mbit/s » et le « % » de disponibilité ne sont plus coupés, et le titre « Internet fonctionne » s'affiche en entier sur une carte étroite.

## 0.7.2

- **Home Assistant 2027** : les appareils suivis sont décrits par leur adresse MAC, comme Home Assistant l'exigera en 2027.11, et les appareils décochés sont retirés avec la nouvelle méthode (l'ancienne disparaît en 2027.8).
- Un appareil suivi hors ligne au démarrage garde son nom.
- **Reconfigurer** : l'intégration se recharge avec la méthode demandée par les versions récentes de Home Assistant (plus d'avertissement dans les journaux).

## 0.7.1

- **Correction** : le débit et les données échangées ne deviennent plus « indisponibles » à la première lecture ratée, par exemple quand Home Assistant vient de démarrer.
- La dernière adresse UPnP de la box est gardée si elle disparaît des annonces du réseau.

## 0.7.0

- **Débit internet utilisé** : deux capteurs, en réception et en envoi, relevés toutes les 15 secondes. Une idée de SoG, sur le forum HACF.
- **Données reçues et envoyées** : cumul en Go, gardé après un redémarrage et utilisable dans les statistiques de Home Assistant.
- **Carte** : le débit s'affiche à côté des coupures et de la température.
- Ces chiffres viennent des compteurs **UPnP** de la box. Si elle ne répond pas en UPnP, les capteurs ne sont pas créés et le reste marche comme avant.

## 0.6.0

- **Carte Lovelace dédiée `custom:sfr-box-plus-card`**, chargée automatiquement : état d'internet, disponibilité, appareils par réseau, dernières coupures et Wi-Fi.
- **Nouveau capteur « Disponibilité internet »** : pourcentage de temps en ligne sur 7 jours, avec la liste des dernières coupures en attribut.
- Le bouton Wi-Fi de la carte demande une confirmation avant de couper.

## 0.5.1

- **Appairage par identifiant et mot de passe** de l'interface web de la box, pour les box qui ne proposent pas le bouton WPS (NB6, NB6V, NB6VAC « box Red »…). Disponible à l'ajout, dans « Reconfigurer » et quand l'appairage par bouton échoue. Le mot de passe sert seulement à obtenir le jeton : il n'est pas enregistré.
- Message clair quand la box refuse l'appairage par bouton, au lieu de « impossible de joindre la box ».
- Diagnostics : nombre d'appareils en ligne par interface brute de la box (`wlan0`, `wlan1`, `lan1`…), pour corriger la répartition Wi-Fi 2,4 / 5 GHz sur les modèles qui nomment leurs interfaces autrement.

## 0.5.0

- **Nouveaux capteurs** : version du firmware, durée de la coupure en cours, SSID et canal Wi-Fi, et capteurs de diagnostic VoIP et xDSL (désactivés par défaut).
- **Intervalle d'actualisation réglable** dans les options (de 10 à 300 secondes).
- **Appairage WPS possible plus tard** depuis « Reconfigurer », sans supprimer l'intégration.
- **Nouvelles actions** : `sfr_box_plus.reset_outages` (remet à zéro l'historique des coupures) et `sfr_box_plus.forget_known_hosts` (oublie les appareils déjà vus).
- **Suppression des appareils obsolètes** depuis la page de l'appareil ; la box active reste protégée.
- Plus d'événement « nouvel appareil » fantôme après une actualisation en échec, et tous les nouveaux appareils sont signalés quand plusieurs arrivent en même temps.
- Le jeton WPS n'apparaît plus dans les messages d'erreur ; les diagnostics masquent aussi les appareils suivis, le SSID et les clés Wi-Fi.
- Nouveau blueprint **« Changement d'IP WAN »** et carte d'exemple « appareils connectés » ; correction des blueprints « Nouvel appareil » et « Alertes box ».
- Documentation : installation via le **Marketplace** de Home Assistant, image d'aperçu et vignette de partage.

## 0.4.0

- **Historique des coupures internet** : nombre de coupures aujourd'hui et au total,
  dernière coupure et sa durée.
- Blueprint **« Alertes box »** : internet coupé, internet revenu (avec la durée),
  box qui chauffe trop.
- Carte de tableau de bord prête à l'emploi mise à jour.

## 0.3.1

- L'interrupteur Wi-Fi s'appelle bien « Wi-Fi ».

## 0.3.0

- **Interrupteur Wi-Fi** (activer / couper, avec SSID et canal) quand la box est appairée.
- Carte de tableau de bord prête à l'emploi et blueprint d'automatisation.
- Carte : identifiant correct du capteur Wi-Fi 2,4 GHz (Home Assistant en français).

## 0.2.0

- Événement **« Nouvel appareil »** : un équipement jamais vu se connecte à la box.
- **Reconfigurer** : changer l'adresse de la box sans réinstaller l'intégration.
- Correction : un jeton expiré ne recharge plus toute l'intégration.
- Icônes et logo de l'intégration.

## 0.1.0

- Première version : appairage par simple appui sur le **bouton WPS**, suivi de présence
  des appareils choisis, capteurs de connexion, de fibre et d'appareils connectés.
