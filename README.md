<p align="center"><img src="icon.png" alt="SFR Box Plus" width="128"></p>

<h1 align="center">📡 SFR Box Plus</h1>

<p align="center">
  <b>Ta box SFR dans Home Assistant, 100 % en local.</b><br>
  Appareils connectés, présence, coupures internet, température, Wi-Fi et redémarrage, appairage par simple appui sur le bouton WPS.
</p>

<p align="center">
  <a href="https://github.com/Dujonkev/sfr-box-plus/releases/latest"><img src="https://img.shields.io/github/v/release/Dujonkev/sfr-box-plus?label=version" alt="Dernière version"></a>
  <img src="https://img.shields.io/badge/Marketplace-ajout%20par%20lien-41BDF5.svg" alt="Marketplace : ajout par lien">
  <img src="https://img.shields.io/badge/Home%20Assistant-2025.2%2B-blue.svg" alt="Home Assistant 2025.2+">
  <a href="https://github.com/Dujonkev/sfr-box-plus/actions/workflows/validate.yaml"><img src="https://github.com/Dujonkev/sfr-box-plus/actions/workflows/validate.yaml/badge.svg" alt="Validation"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Dujonkev/sfr-box-plus" alt="Licence MIT"></a>
  <a href="https://forum.hacf.fr/t/86344"><img src="https://img.shields.io/badge/forum-HACF-18BCF2" alt="Sujet sur le forum HACF"></a>
  <a href="https://buymeacoffee.com/mrdjango"><img src="https://img.shields.io/badge/M'offrir%20un%20caf%C3%A9-FF813F?logo=buymeacoffee&logoColor=white" alt="M'offrir un café"></a>
</p>

Intégration **locale** et non officielle pour les box SFR (testée sur la **SFR Box 8**, modèle `BOX8F-UBE-r0`). Elle va plus loin que l'intégration SFR Box d'origine : **suivi de présence des appareils connectés**, compteurs par type de connexion, **historique des coupures** et **appairage par le bouton WPS**, sans mot de passe.

*English summary at the [end of this page](#-english).*

<p align="center"><img src="docs/apercu.png" alt="Aperçu" width="900"></p>

## Sommaire

- [Démarrage rapide](#-démarrage-rapide)
- [Fonctionnalités](#-fonctionnalités)
- [Configuration](#️-configuration)
- [Carte prête à l'emploi](#-carte-prête-à-lemploi)
- [Blueprints](#-blueprints)
- [Bon à savoir et dépannage](#-bon-à-savoir-et-dépannage)
- [Développement](#-développement)
- [Avertissement et licence](#-avertissement-et-licence)

## 🚀 Démarrage rapide

1. **Installer** depuis le Marketplace : **Paramètres → Marketplace → Ajouter grâce à un lien** → colle `https://github.com/Dujonkev/sfr-box-plus` → **Ajouter**, installe **SFR Box Plus**, puis redémarre Home Assistant.
2. **Ajouter l'intégration**, indiquer l'adresse de la box (en général `192.168.1.1`) puis maintenir le **bouton WPS** de la box 2 à 3 secondes :

   [![Ajouter l'intégration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=sfr_box_plus)

3. Choisir les **appareils à suivre** dans **⚙️ Configurer**, puis coller la [carte prête à l'emploi](#-carte-prête-à-lemploi).

Prérequis : Home Assistant **2025.2 ou ultérieur**. Installation manuelle possible : copier `custom_components/sfr_box_plus` dans `/config/custom_components/` puis redémarrer.

## ✨ Fonctionnalités

| | Sans appairage | Appairée (bouton WPS) |
|---|:---:|:---:|
| Connexion internet, IPv6, fibre (capteurs binaires) | ✅ | ✅ |
| Adresse IP WAN, préfixe IPv6, « connectée depuis » | ✅ | ✅ |
| Appareils connectés : total, Wi-Fi 2,4 GHz, Wi-Fi 5 GHz, Ethernet | ✅ | ✅ |
| Suivi de présence (`device_tracker`) de chaque appareil | ✅ | ✅ |
| Température, tension d'alimentation, version du firmware, dernier démarrage | ✅ | ✅ |
| Événement **Nouvel appareil** (équipement jamais vu sur le réseau) | ✅ | ✅ |
| **Historique des coupures** internet : nombre aujourd'hui / au total, dernière coupure, dernière durée et durée en cours | ✅ | ✅ |
| **Disponibilité internet** sur 7 jours (%), dernières coupures en attribut | ✅ | ✅ |
| **Débit internet utilisé** (réception et envoi) et **données échangées** en Go, si l'UPnP est actif sur la box | ✅ | ✅ |
| Diagnostics optionnels : SSID/canal Wi-Fi, statut ligne VoIP et statistiques xDSL (selon la box) | ✅ | ✅ |
| Bouton **Redémarrer la box** | — | ✅ |
| Interrupteur **Wi-Fi** (activer / couper, avec SSID et canal) — si la box le permet | — | ✅ |

Tout passe par le réseau local (`local_polling`, toutes les 30 secondes par défaut, configurable de 10 à 300 s) : aucune
donnée ne sort de chez vous.

## ⚙️ Configuration

**Paramètres → Appareils et services → Ajouter une intégration → SFR Box Plus** (ou le bouton du [démarrage rapide](#-démarrage-rapide)) :

1. Indiquez l'adresse de la box (en général `192.168.1.1`).
2. Choisissez **Appairer avec le bouton WPS**, puis **maintenez le bouton WPS de la box
   enfoncé 2 à 3 secondes** : Home Assistant attend l'appui pendant 2 minutes. Un appui
   trop bref n'est pas toujours détecté : recommencez si besoin.
   Vous pouvez aussi choisir **Continuer sans appairage** (tout sauf le redémarrage).

Si l'appairage expire (par exemple après un redémarrage de la box), les capteurs
continuent de fonctionner et Home Assistant vous propose de **réappairer** : il
suffit de maintenir à nouveau le bouton WPS 2 à 3 secondes.

> [!NOTE]
> Appuyer sur le bouton WPS ouvre aussi l'appairage Wi-Fi WPS de la box pendant
> deux minutes, comme d'habitude : c'est sans conséquence.

### Suivi des appareils

Pour ne pas créer des dizaines d'appareils, aucun traceur n'est créé d'office :
cochez les appareils à suivre dans **⚙️ Configurer → Appareils à suivre** (liste des
appareils vus par la box, avec leur nom et leur adresse MAC). Les décocher supprime
leur traceur.

L'option **Suivre tous les appareils** crée un traceur pour chaque équipement du
réseau ; elle est déconseillée sur un grand réseau.

### Changer l'adresse de la box ou appairer plus tard

Si la box change d'adresse IP — ou si vous aviez choisi « Continuer sans appairage » et souhaitez maintenant appairer avec le bouton WPS : **⋮ → Reconfigurer** sur l'intégration. Home Assistant vérifie qu'il s'agit bien de la même box (adresse MAC) avant d'enregistrer.

### Actions (services)

Deux actions sont disponibles dans **Outils de développement → Actions** (et dans vos automatisations / cartes) :

- `sfr_box_plus.reset_outages` : remet à zéro l'historique des coupures internet (compteurs et dernière coupure).
- `sfr_box_plus.forget_known_hosts` : oublie les anciens appareils mémorisés et repart de la liste des appareils actuellement vus par la box.

Chaque action accepte un champ optionnel `config_entry_id` pour cibler une box précise.

### Alerte « nouvel appareil »

L'entité `event.sfr_box_nouvel_appareil` se déclenche quand un équipement **jamais
vu auparavant** se connecte à la box (la liste des appareils connus est conservée
entre les redémarrages ; au premier démarrage, tout ce qui est déjà connecté est
considéré comme connu). Les attributs donnent `mac`, `name`, `ip` et `connection`.
Exemple d'automatisation :

```yaml
triggers:
  - trigger: state
    entity_id: event.sfr_box_nouvel_appareil
actions:
  - action: notify.mobile_app_mon_telephone
    data:
      title: Nouvel appareil sur le Wi-Fi
      message: >-
        {{ trigger.to_state.attributes.name or 'Appareil inconnu' }}
        ({{ trigger.to_state.attributes.mac }})
```

Le même événement est aussi émis sur le bus sous le nom `sfr_box_plus_new_device`.

## 🃏 Carte dédiée (`custom:sfr-box-plus-card`)

<p align="center"><img src="docs/carte.png" alt="Carte SFR Box Plus, thèmes clair et sombre" width="720"></p>

État d'internet, **disponibilité sur 7 jours**, appareils par réseau, dernières coupures et bouton Wi-Fi (avec confirmation). L'adresse IP reste masquée ; ajoute `show_ip: true` pour l'afficher.

La carte est fournie et chargée automatiquement par l'intégration. Tableau de bord → **Modifier** → **+ Ajouter une carte** → cherche « SFR Box Plus », ou en YAML :

```yaml
type: custom:sfr-box-plus-card
```

Elle retrouve les entités toute seule. Avec plusieurs appareils, choisis le bon dans l'éditeur de la carte.

## 🎨 Carte prête à l'emploi

Uniquement des cartes natives de Home Assistant : rien à installer. Tableau de bord →
✏️ **Modifier** → **+ Ajouter une carte** → **Manuel**, puis colle le YAML ci-dessous
(aussi dans [`examples/carte-dashboard.yaml`](examples/carte-dashboard.yaml)).

<details>
<summary>Afficher le YAML de la carte</summary>

```yaml
# Carte « SFR Box » prête à l'emploi (cartes natives de Home Assistant uniquement).
# Tableau de bord → ✏️ Modifier → + Ajouter une carte → Manuel, puis colle ce YAML.
# Les entités ci-dessous portent les noms par défaut (appareil « SFR Box ») :
# adapte-les si tu as renommé l'appareil (ou si Home Assistant est en anglais : wi_fi_2_4_ghz…).
type: vertical-stack
cards:
  - type: heading
    heading: Box SFR
    icon: mdi:router-network
    badges:
      - type: entity
        entity: binary_sensor.sfr_box_internet
        show_state: true
        color: green
      - type: entity
        entity: binary_sensor.sfr_box_fibre
        show_state: true
        color: green
  - type: glance
    show_name: true
    show_state: true
    entities:
      - entity: sensor.sfr_box_appareils_connectes
        name: Connectés
      - entity: sensor.sfr_box_appareils_wi_fi_24_ghz
        name: 2,4 GHz
      - entity: sensor.sfr_box_appareils_wi_fi_5_ghz
        name: 5 GHz
      - entity: sensor.sfr_box_appareils_ethernet
        name: Ethernet
  - type: grid
    columns: 2
    square: false
    cards:
      - type: tile
        entity: sensor.sfr_box_coupures_internet_aujourd_hui
        name: Coupures aujourd'hui
        color: red
        vertical: true
      - type: tile
        entity: sensor.sfr_box_derniere_coupure_internet
        name: Dernière coupure
        color: orange
        vertical: true
        state_content:
          - state
      - type: tile
        entity: sensor.sfr_box_duree_de_la_derniere_coupure
        name: Durée
        color: amber
        vertical: true
      - type: tile
        entity: switch.sfr_box_wi_fi
        name: Wi-Fi
        color: blue
        vertical: true
        features_position: bottom
        features:
          - type: toggle
  - type: history-graph
    title: Appareils connectés (24 h)
    hours_to_show: 24
    entities:
      - entity: sensor.sfr_box_appareils_connectes
        name: Total
      - entity: sensor.sfr_box_appareils_wi_fi_24_ghz
        name: 2,4 GHz
      - entity: sensor.sfr_box_appareils_wi_fi_5_ghz
        name: 5 GHz
  - type: entities
    entities:
      - entity: sensor.sfr_box_adresse_ip_wan
        name: IP publique
      - entity: sensor.sfr_box_connectee_a_internet_depuis
        name: Connectée depuis
        format: relative
      - entity: event.sfr_box_nouvel_appareil
        name: Dernier nouvel appareil
      - entity: sensor.sfr_box_temperature
        name: Température
      - type: button
        name: Redémarrer la box
        icon: mdi:restart
        action_name: REDÉMARRER
        tap_action:
          action: perform-action
          perform_action: button.press
          target:
            entity_id: button.sfr_box_redemarrer
          confirmation:
            text: Redémarrer la box SFR ? Internet sera coupé pendant 2 à 3 minutes.
```

</details>

**Autres cartes :**
- **Coupures internet** : état de la connexion, coupures du jour, dernière coupure et sa durée, coupures par jour sur 30 jours et historique de la semaine. YAML : [`examples/carte-coupures.yaml`](examples/carte-coupures.yaml).
- **Appareils connectés & coupures** : répartition Wi-Fi 2,4 GHz / 5 GHz / Ethernet, dernier nouvel appareil, graphique 24 h, durée de la coupure en cours et bouton de réinitialisation. YAML : [`examples/carte-appareils-connectes.yaml`](examples/carte-appareils-connectes.yaml).

## 🤖 Blueprints

| Blueprint | Rôle | Importer |
|---|---|---|
| 🆕 **Alerte nouvel appareil** | Notification quand un appareil jamais vu se connecte (nom, MAC, IP, Wi-Fi 2,4/5 GHz ou Ethernet) | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fnouvel_appareil.yaml) |
| 🚨 **Alertes box** | Notification quand internet est coupé, quand il revient (avec la durée) et quand la box chauffe trop | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Falerte_box.yaml) |
| 📶 **Appareil parti / revenu** | Notification quand un appareil suivi quitte le réseau ou y revient (PC éteint, imprimante hors ligne, proche qui arrive) | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fpresence_appareil.yaml) |
| 🔄 **Redémarrage auto si internet est coupé** | Redémarre la box après X minutes de coupure, au plus une fois par période choisie, et prévient au retour d'internet (box appairée) | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fredemarrage_auto.yaml) |
| 💡 **Alerte lumineuse quand internet est coupé** | Les lumières clignotent à la coupure et au retour d'internet, utile quand le téléphone n'a plus de réseau (nécessite [Light Sync Plus](https://github.com/Dujonkev/light-sync-plus)) | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fcoupure_alerte_lumineuse.yaml) |
| 🌐 **Changement d'adresse IP WAN** | Notification avec l'ancienne et la nouvelle adresse IP publique quand la box change d'IP | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fchangement_ip_wan.yaml) |
| 🩺 **Alerte santé réseau ou CGNAT** | Notification si le score de santé réseau descend sous un seuil ou si une adresse IPv4 en CGNAT est détectée | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Falerte_sante_cgnat.yaml) |
| 🌙 **Mode nuit des voyants LED** | Éteint automatiquement les voyants LED de la box le soir et les rallume le matin (box appairée) | [![Importer](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FDujonkev%2Fsfr-box-plus%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fsfr_box_plus%2Fmode_nuit_leds.yaml) |

Après l'import : **Paramètres → Automatisations et scènes → Blueprints**, puis crée l'automatisation. Fichiers : [`blueprints/automation/sfr_box_plus/`](blueprints/automation/sfr_box_plus/).

## 🩺 Bon à savoir et dépannage

- La box expose l'API REST historique des box SFR (`/api/1.0/`). Sur la Box 8,
  certaines de ses méthodes renvoient des **valeurs factices** (liste Wi-Fi, canal,
  téléphonie « adsl »…) : l'intégration ne les utilise pas et s'en tient aux données
  vérifiées.
- Seule la méthode d'authentification **par bouton** est acceptée par la Box 8 : la
  connexion par mot de passe de l'API historique est refusée par la box.

- Le **débit utilisé** est lu dans les compteurs UPnP de la box, pas dans l'API SFR. Les capteurs manquent ? Vérifie que l'UPnP est activé dans l'interface de la box. Ils mesurent tout le trafic internet de la maison, pas celui d'un appareil, et ce n'est pas un test de débit.

**Signaler un problème** : **Paramètres → Appareils et services → SFR Box Plus → ⋮ → Télécharger les diagnostics** :
le jeton, les adresses MAC et IP et le numéro de série sont masqués. Joins ce fichier à une [issue](https://github.com/Dujonkev/sfr-box-plus/issues).

## 🧪 Développement

```bash
pip install -r requirements_test.txt
pytest          # tests
ruff check .    # linter, aussi lancé par la CI
```

Pour publier une version : mettre à jour `version` dans `manifest.json`, puis
pousser un tag `vX.Y.Z` ; la release GitHub est créée automatiquement.

## 📄 Avertissement et licence

Nouveautés de chaque version : [CHANGELOG.md](CHANGELOG.md).

Projet personnel, non affilié à SFR ni à Altice. « SFR » est une marque de son propriétaire; l'icône de ce dépôt est un dessin original. Distribué sous licence [MIT](LICENSE).

## 🇬🇧 English

**SFR Box Plus** is an unofficial, fully local Home Assistant integration for SFR
(France) internet boxes, tested on the SFR Box 8. Compared to the core SFR Box
integration it adds **presence tracking for the connected devices you choose**, device counts
per connection type (Wi-Fi 2.4 GHz / 5 GHz / Ethernet), WAN/IPv6/fiber status,
temperature and uptime sensors, **internet traffic** (current speed and data used, read over UPnP), a **new device** event (fires when a never-seen
device joins the network) and a **reboot button**. The box address can be changed
later with *Reconfigure*.

Setup needs no password: enter the box address, then **hold the WPS button on the
box for 2–3 seconds** to pair (or skip pairing and get everything except reboot). If pairing expires,
Home Assistant asks you to press the button again; sensors keep working meanwhile.

Install it from the Home Assistant Marketplace (**Settings → Marketplace**, add the GitHub link `https://github.com/Dujonkev/sfr-box-plus`). Requires Home Assistant 2025.2 or newer.
