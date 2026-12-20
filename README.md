# Homelab Updates (intégration Home Assistant)

Un seul endroit pour voir les mises à jour disponibles sur tout le homelab :

| Source | Ce qui est vérifié | Accès requis |
|---|---|---|
| **Proxmox VE** | paquets apt en attente sur chaque nœud (dont `pve-manager`) | jeton API |
| **Docker (Portainer)** | chaque conteneur : digest de l'image locale comparé au registre (Docker Hub, ghcr.io, lscr.io, quay.io…) | clé API Portainer |
| **Nextcloud** | version du serveur + applications à mettre à jour | compte admin + mot de passe d'application |
| **Linux (SSH)** | `apt list --upgradable` sur la VM (dont les mises à jour de sécurité, redémarrage requis) | utilisateur SSH (sans root) |
| **HAOS** | rien à configurer : Core, OS, Supervisor et add-ons ont déjà leurs entités `update.*`, que le dashboard affiche aussi | – |

Chaque élément devient une entité `update.*` : il apparaît dans **Paramètres → Mises à jour**, avec les notes de version (liste des paquets, digests…). Chaque source ajoute aussi un capteur « Mises à jour disponibles » (nombre en attente).
L'intégration **lit seulement** : elle n'installe rien.

## Installation

1. Copier `custom_components/homelab_updates` dans `/config/custom_components/` de HAOS (add-on *Samba* ou *Studio Code Server*), **ou** pousser ce dépôt sur GitHub et l'ajouter dans HACS → *Dépôts personnalisés* (type *Intégration*).
2. Redémarrer Home Assistant.
3. **Paramètres → Appareils et services → Ajouter une intégration → Homelab Updates**, puis choisir la source. Recommencer pour chaque source (Proxmox, Portainer, Nextcloud, VM Nextcloud en SSH…).
4. Intervalle de vérification réglable via **Configurer** (60 min par défaut).

## Récupérer les clés et jetons

### Proxmox : jeton API
Sur l'hôte Proxmox (shell) :
```bash
pveum user add homeassistant@pve
pveum role add HAUpdates -privs "Sys.Audit Sys.Modify"
pveum acl modify /nodes -user homeassistant@pve -role HAUpdates
pveum user token add homeassistant@pve updates --privsep 0
```
→ ID du jeton : `homeassistant@pve!updates`, secret : la valeur `value` affichée (une seule fois).
Proxmox exige `Sys.Modify` pour **lister** les mises à jour apt (`GET /nodes/{node}/apt/update`). Si vous ne donnez que `PVEAuditor`, l'entité indiquera « Permission insuffisante ».
La liste vient du cache apt, que Proxmox rafraîchit chaque jour (`pve-daily-update`).

### Portainer : clé API
Portainer → icône utilisateur → **My account → Access tokens → Add access token**. URL : `https://IP:9443` (laisser « Vérifier SSL » décoché pour un certificat auto-signé).
Tous les environnements Docker « up » sont analysés. Les images construites localement (sans digest de registre) sont ignorées. Les requêtes `HEAD` vers Docker Hub ne comptent pas dans la limite de téléchargements.

Pour vos conteneurs :
- `stalwartlabs/stalwart:v1`, `portainer/portainer-ce:latest`, `phpmyadmin:latest`, `mysql:9.7`, `cloudflare/cloudflared:latest`, `node:22-alpine` (prod-web) : vous serez prévenu dès qu'une nouvelle image est publiée **pour le même tag**. Un tag figé comme `mysql:9.7` ne vous proposera jamais la 9.8 : c'est voulu.

### Nextcloud : mot de passe d'application
Nextcloud (compte admin) → **Paramètres personnels → Sécurité → Créer un mot de passe d'application**. L'application **serverinfo** (« Monitoring ») doit être activée ; c'est le cas par défaut.

### VM Linux (Nextcloud) : SSH
Créer un utilisateur dédié sans droits root sur la VM, puis renseigner soit son mot de passe, soit une clé privée OpenSSH (le champ mot de passe sert alors de passphrase).
```bash
sudo adduser --disabled-password hass-check   # puis ajouter la clé publique dans ~hass-check/.ssh/authorized_keys
```
`apt list --upgradable` lit le cache apt : activez `unattended-upgrades` ou un `apt update` régulier (cron) sur la VM, sinon la liste ne se rafraîchit pas.
La clé de l'hôte SSH n'est pas vérifiée : à réserver au réseau local.

## Dashboard
Créé **automatiquement** : l'entrée **« Mises à jour »** apparaît dans la barre latérale (`/homelab-updates`).
Elle utilise la carte `custom:homelab-updates-card`, fournie et chargée par l'intégration (rien à installer dans HACS) :
- un bloc par **environnement Docker** (nom Portainer, machine, IP), par **nœud Proxmox**, par **VM Linux**, pour **Nextcloud** et pour **Home Assistant** (Core, OS, add-ons) ;
- pour chaque conteneur : image, IP, ports, et depuis quand la mise à jour est disponible (🟢 < 7 j, 🟠 < 30 j, 🔴 ≥ 30 j) ;
- clic sur une ligne → détails et notes de version ; « Tout afficher » montre aussi les éléments à jour ; « Vérifier » relance la vérification.

La carte peut aussi être ajoutée dans n'importe quel tableau de bord (`type: custom:homelab-updates-card`, option `show_all: true`). Exemple : `dashboard/mises-a-jour.yaml`.

## Notification (exemple d'automatisation)
```yaml
alias: Notifier nouvelles mises à jour
triggers:
  - trigger: state
    entity_id: update.prod_web   # ou n'importe quelle entité update.*
    to: "on"
actions:
  - action: persistent_notification.create
    data:
      title: Mise à jour disponible
      message: "{{ trigger.to_state.name }} : {{ trigger.to_state.attributes.latest_version }}"
```
