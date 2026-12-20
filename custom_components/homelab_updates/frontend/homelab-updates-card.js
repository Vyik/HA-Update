/* Homelab Updates — carte Lovelace « custom:homelab-updates-card » */

const KINDS = {
  docker: { icon: "mdi:docker", label: "Docker" },
  proxmox: { icon: "mdi:server", label: "Proxmox" },
  nextcloud: { icon: "mdi:cloud-outline", label: "Nextcloud" },
  apt: { icon: "mdi:linux", label: "Linux" },
  ha: { icon: "mdi:home-assistant", label: "Home Assistant" },
};

const STORAGE_KEY = "homelab_updates_hidden";

// Logo « général » utilisé quand l'entité n'a pas d'image propre (ex. HA Core, OS, Supervisor).
// Docker et Linux n'ont pas de logo officiel : on garde leur icône.
const BRANDS = { ha: "homeassistant", proxmox: "proxmoxve", nextcloud: "nextcloud" };
const brandUrl = (domain) => `https://brands.home-assistant.io/${domain}/icon.png`;
const brandLogo = (kind) => (BRANDS[kind] ? brandUrl(BRANDS[kind]) : null);

// Logos d'applications auto-hébergées (https://github.com/homarr-labs/dashboard-icons)
const appLogo = (name) => `https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/png/${name}.png`;
const APP_ALIASES = {
  node: "nodejs",
  postgres: "postgresql",
  mongo: "mongodb",
  httpd: "apache",
  debian: "debian-linux",
  ubuntu: "ubuntu-linux",
};

/** Logos candidats pour une image Docker : « stalwartlabs/stalwart:v1 » → stalwart, stalwartlabs. */
function dockerLogos(image) {
  const path = String(image || "").split("@")[0].replace(/:[^/]*$/, "").split("/");
  const name = path[path.length - 1] || "";
  const ns = path.length > 1 ? path[path.length - 2] : "";
  const base = name.replace(/-(ce|ee|server|oss|community)$/, "");
  return [APP_ALIASES[name], name, APP_ALIASES[base], base, ns.includes(".") || ns === "library" ? "" : ns]
    .filter(Boolean)
    .map(appLogo); // sinon : icône baleine Docker (bleue, lisible en thème sombre)
}

/** Logo de l'OS d'une VM Linux, d'après son nom (« Système (Debian GNU/Linux 13) »). */
function osLogos(text) {
  const t = String(text || "").toLowerCase();
  const os = ["debian", "ubuntu", "fedora", "alpine", "rocky", "almalinux", "arch"].find((o) => t.includes(o));
  return [os && appLogo(APP_ALIASES[os] || os), appLogo("linux")].filter(Boolean);
}

/** Logos du titre d'un groupe. */
function groupLogos(kind, sample) {
  if (kind === "docker") return [];
  if (kind === "apt") return osLogos(sample);
  return [brandLogo(kind), appLogo({ proxmox: "proxmox", nextcloud: "nextcloud", ha: "home-assistant" }[kind])]
    .filter(Boolean);
}

const esc = (v) =>
  String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;
const watched = (n) => `${n} élément${n > 1 ? "s" : ""} surveillé${n > 1 ? "s" : ""}`;

function age(iso) {
  const ms = Date.now() - Date.parse(iso);
  if (!Number.isFinite(ms)) return { text: "", level: "new", days: 0 };
  const days = Math.floor(ms / 86400000);
  const hours = Math.floor(ms / 3600000);
  let text;
  if (days >= 1) text = `depuis ${days} j`;
  else if (hours >= 1) text = `depuis ${hours} h`;
  else text = "à l'instant";
  return { text, level: days >= 30 ? "old" : days >= 7 ? "mid" : "new", days };
}

function frDate(iso) {
  const d = new Date(iso);
  return Number.isNaN(d.getTime())
    ? ""
    : d.toLocaleDateString("fr-FR", { day: "2-digit", month: "short", year: "numeric" });
}

class HomelabUpdatesCard extends HTMLElement {
  setConfig(config) {
    this._config = { title: "Mises à jour", show_all: false, ...config };
    this._showAll = !!this._config.show_all;
    this._sig = null;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
  }

  static getStubConfig() {
    return {};
  }

  getCardSize() {
    return 8;
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._hidden) {
      this._hidden = new Set();
      this._loadHidden();
    }
    const ents = Object.values(hass.states).filter((s) => s.entity_id.startsWith("update."));
    const sig =
      ents.map((s) => s.entity_id + s.state + s.last_updated).join("|") +
      `|${this._showAll}|${this._edit}|${[...this._hidden].join(",")}`;
    if (sig === this._sig) return;
    this._sig = sig;
    this._render(ents);
  }

  _rerender() {
    this._sig = null;
    this.hass = this._hass;
  }

  async _loadHidden() {
    try {
      const res = await this._hass.callWS({ type: "frontend/get_user_data", key: STORAGE_KEY });
      if (Array.isArray(res?.value)) {
        this._hidden = new Set(res.value);
        this._rerender();
      }
    } catch (err) {
      console.warn("homelab-updates-card: lecture des éléments masqués impossible", err);
    }
  }

  async _toggleHidden(key) {
    this._hidden.has(key) ? this._hidden.delete(key) : this._hidden.add(key);
    this._rerender();
    try {
      await this._hass.callWS({
        type: "frontend/set_user_data",
        key: STORAGE_KEY,
        value: [...this._hidden],
      });
    } catch (err) {
      console.warn("homelab-updates-card: enregistrement impossible", err);
    }
  }

  _isHidden(it) {
    return this._hidden.has(it.entityId) || this._hidden.has(`group:${it.groupKey}`);
  }

  _item(s) {
    const a = s.attributes;
    // Intégration d'origine (ex. esphome, hacs, hassio), comme dans Paramètres → Mises à jour
    const platform = this._hass.entities?.[s.entity_id]?.platform;
    const kind = KINDS[a.kind] ? a.kind : "ha";
    let groupKey, groupName, groupSub;
    if (kind === "docker") {
      const env = a.environment || a.node || "Docker";
      groupKey = `docker:${env}`;
      groupName = env;
      groupSub = [a.node && a.node !== env ? a.node : null, a.node_ip].filter(Boolean).join(" · ");
    } else if (kind === "ha") {
      groupKey = "ha";
      groupName = "Home Assistant";
      groupSub = "";
    } else {
      groupKey = `${kind}:${a.node}`;
      groupName = a.node || KINDS[kind].label;
      groupSub = a.node_ip || "";
    }

    const details = [];
    if (kind === "docker") {
      if (a.image) details.push(`<code>${esc(a.image)}</code>`);
      if (a.ip) details.push(`IP ${esc(a.ip)}`);
      if (a.ports) details.push(`ports ${esc(a.ports)}`);
    } else if (kind === "proxmox" || kind === "apt") {
      const n = a.pending_packages || 0;
      details.push(n ? plural(n, "paquet") : "à jour");
      if (a.security_updates) details.push(`<b class="warn">${plural(a.security_updates, "correctif")} de sécurité</b>`);
      if (a.reboot_required) details.push(`<b class="warn">redémarrage requis</b>`);
      if (a.error === "permission") details.push(`<b class="warn">permission insuffisante</b>`);
    } else if (kind === "nextcloud" && a.pending_apps !== undefined) {
      details.push(a.pending_apps ? plural(a.pending_apps, "application") : "toutes à jour");
    } else if (a.installed_version) {
      details.push(
        s.state === "on"
          ? `${esc(a.installed_version)} → <b>${esc(a.latest_version)}</b>`
          : esc(a.installed_version)
      );
    }

    return {
      entityId: s.entity_id,
      state: s.state,
      kind,
      name: a.title || a.friendly_name || s.entity_id,
      // Nos propres entités : logo de l'application ; les autres : image de l'entité,
      // puis logo de son intégration, puis logo Home Assistant.
      pictures: (kind === "docker"
        ? dockerLogos(a.image)
        : kind === "apt"
        ? osLogos(a.title)
        : kind !== "ha"
        ? groupLogos(kind)
        : [a.entity_picture, platform ? brandUrl(platform) : null, brandLogo("ha")]
      ).filter((u, i, arr) => u && arr.indexOf(u) === i),
      since: a.update_since || s.last_changed,
      details,
      groupKey,
      groupName,
      groupSub,
    };
  }

  _render(ents) {
    const all = ents.map((s) => this._item(s));
    const items = all.filter((i) => !this._isHidden(i));
    const hiddenCount = all.length - items.length;
    const pending = items.filter((i) => i.state === "on");
    const visible = this._edit ? all : this._showAll ? items : pending;

    const groups = new Map();
    for (const it of visible) {
      if (!groups.has(it.groupKey))
        groups.set(it.groupKey, { key: it.groupKey, name: it.groupName, sub: it.groupSub, kind: it.kind, sample: it.name, items: [] });
      groups.get(it.groupKey).items.push(it);
    }
    const sorted = [...groups.values()]
      .map((g) => ({ ...g, pending: g.items.filter((i) => i.state === "on" && !this._isHidden(i)).length }))
      .sort((a, b) => (b.pending > 0) - (a.pending > 0) || a.name.localeCompare(b.name));
    for (const g of sorted) {
      g.items.sort(
        (a, b) =>
          (b.state === "on") - (a.state === "on") ||
          Date.parse(a.since) - Date.parse(b.since) ||
          a.name.localeCompare(b.name)
      );
    }

    const eye = (key, hidden, disabled = false) =>
      `<button class="eye ${hidden ? "off" : ""}" data-hide="${esc(key)}" ${disabled ? "disabled" : ""}
         title="${hidden ? "Afficher" : "Masquer"}"><ha-icon icon="${hidden ? "mdi:eye-off-outline" : "mdi:eye-outline"}"></ha-icon></button>`;

    const row = (it) => {
      const on = it.state === "on";
      const groupHidden = this._hidden.has(`group:${it.groupKey}`);
      const hidden = this._isHidden(it);
      const bad = it.state !== "on" && it.state !== "off";
      const ag = age(it.since);
      const pill = on
        ? `<span class="pill ${ag.level}" title="Disponible depuis le ${esc(frDate(it.since))}">${esc(ag.text)}</span>`
        : bad
        ? `<span class="pill err">indisponible</span>`
        : `<span class="pill ok"><ha-icon icon="mdi:check"></ha-icon>à jour</span>`;
      const icon = it.pictures.length
        ? `<img src="${esc(it.pictures[0])}" alt="" data-icon="${KINDS[it.kind].icon}" data-next="${esc(it.pictures.slice(1).join(" "))}">`
        : `<ha-icon icon="${KINDS[it.kind].icon}"></ha-icon>`;
      return `
        <div class="row ${on ? "" : "dim"} ${this._edit && hidden ? "masked" : ""}" data-entity="${esc(it.entityId)}" tabindex="0">
          <div class="ico ${it.kind}">${icon}</div>
          <div class="txt">
            <div class="name">${esc(it.name)}</div>
            ${it.details.length ? `<div class="sub">${it.details.join('<span class="sep">·</span>')}</div>` : ""}
          </div>
          ${this._edit ? eye(it.entityId, hidden, groupHidden) : pill}
        </div>`;
    };

    const group = (g) => `
      <section class="${this._edit && this._hidden.has(`group:${g.key}`) ? "masked" : ""}">
        <header>
          ${(() => {
            const logos = groupLogos(g.kind, g.sample);
            return logos.length
              ? `<img class="gico" src="${esc(logos[0])}" alt="" data-icon="${KINDS[g.kind].icon}" data-next="${esc(logos.slice(1).join(" "))}">`
              : `<ha-icon class="gico ${g.kind}" icon="${KINDS[g.kind].icon}"></ha-icon>`;
          })()}
          <div class="gtxt">
            <div class="gname">${esc(g.name)}</div>
            <div class="gsub">${g.kind === "ha" ? "Core, OS, add-ons et intégrations" : esc(KINDS[g.kind].label) + (g.sub ? " · " + esc(g.sub) : "")}</div>
          </div>
          ${this._edit
            ? eye(`group:${g.key}`, this._hidden.has(`group:${g.key}`))
            : g.pending ? `<span class="count">${g.pending}</span>` : ""}
        </header>
        ${g.items.map(row).join("")}
      </section>`;

    const n = pending.length;
    const hint = watched(items.length) + (hiddenCount ? ` · ${hiddenCount} masqué${hiddenCount > 1 ? "s" : ""}` : "");
    const hero = n
      ? `<div class="big">${n}</div><div><div class="title">${n > 1 ? "mises à jour disponibles" : "mise à jour disponible"}</div><div class="hint">${hint}</div></div>`
      : `<ha-icon class="okbig" icon="mdi:check-circle"></ha-icon><div><div class="title">Tout est à jour</div><div class="hint">${hint}</div></div>`;

    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <ha-card>
        <div class="top">
          <div class="hero">${hero}</div>
          <div class="actions">
            ${this._edit ? "" : `<button class="ghost" id="toggle">${this._showAll ? "Seulement les MAJ" : "Tout afficher"}</button>`}
            <button class="ghost ${this._edit ? "active" : ""}" id="edit" title="Choisir ce qui est affiché">
              <ha-icon icon="${this._edit ? "mdi:check" : "mdi:eye-settings-outline"}"></ha-icon><span>${this._edit ? "Terminé" : "Masquer"}</span></button>
            ${this._edit ? "" : `<button id="refresh" title="Vérifier maintenant"><ha-icon icon="mdi:refresh"></ha-icon><span>Vérifier</span></button>`}
          </div>
        </div>
        ${this._edit ? `<div class="editbar"><ha-icon icon="mdi:information-outline"></ha-icon>Cliquez sur l'œil pour masquer un élément, ou un groupe entier. Le choix est enregistré dans votre profil.</div>` : ""}
        ${sorted.length ? sorted.map(group).join("") : `<div class="empty">Rien à mettre à jour 🎉</div>`}
      </ha-card>`;

    this.shadowRoot.querySelectorAll("img[data-icon]").forEach((img) => {
      img.onerror = () => {
        const next = (img.dataset.next || "").split(" ").filter(Boolean);
        if (next.length) {
          img.dataset.next = next.slice(1).join(" ");
          img.setAttribute("src", next[0]); // essai suivant
          return;
        }
        const ic = document.createElement("ha-icon");
        ic.setAttribute("icon", img.dataset.icon);
        if (img.classList.contains("gico")) ic.className = "gico";
        img.replaceWith(ic);
      };
    });
    const $ = (id) => this.shadowRoot.getElementById(id);
    if ($("toggle")) $("toggle").onclick = () => {
      this._showAll = !this._showAll;
      this._rerender();
    };
    $("edit").onclick = () => {
      this._edit = !this._edit;
      this._rerender();
    };
    this.shadowRoot.querySelectorAll("button.eye").forEach((b) => {
      b.onclick = (e) => {
        e.stopPropagation();
        this._toggleHidden(b.dataset.hide);
      };
    });
    const btn = $("refresh");
    if (btn) btn.onclick = async () => {
      btn.classList.add("spin");
      try {
        await this._hass.callService("homelab_updates", "refresh", {});
      } finally {
        setTimeout(() => btn.classList.remove("spin"), 800);
      }
    };
    this.shadowRoot.querySelectorAll(".row").forEach((el) => {
      const open = () =>
        this.dispatchEvent(
          new CustomEvent("hass-more-info", {
            detail: { entityId: el.dataset.entity },
            bubbles: true,
            composed: true,
          })
        );
      el.onclick = () => {
        if (!this._edit) return open();
        const b = el.querySelector("button.eye");
        if (b && !b.disabled) b.click();
      };
      el.onkeydown = (e) => (e.key === "Enter" || e.key === " ") && open();
    });
  }
}

const STYLE = `
  :host { display: block; }
  ha-card { padding: 20px; max-width: 980px; margin: 0 auto; }
  .top { display: flex; align-items: center; justify-content: space-between; gap: 16px; flex-wrap: wrap; margin-bottom: 8px; }
  .hero { display: flex; align-items: center; gap: 14px; }
  .big { font-size: 42px; font-weight: 700; line-height: 1; color: var(--warning-color, #f4a100); }
  .okbig { --mdc-icon-size: 42px; color: var(--success-color, #43a047); }
  .title { font-size: 18px; font-weight: 600; color: var(--primary-text-color); }
  .hint { font-size: 13px; color: var(--secondary-text-color); }
  .actions { display: flex; gap: 8px; }
  button { display: inline-flex; align-items: center; gap: 6px; border: none; cursor: pointer; font: inherit; font-size: 14px;
           padding: 8px 14px; border-radius: 18px; background: var(--primary-color); color: var(--text-primary-color, #fff); }
  button.ghost { background: transparent; color: var(--primary-color); border: 1px solid var(--divider-color); }
  button ha-icon { --mdc-icon-size: 18px; }
  button.spin ha-icon { animation: spin 0.8s linear infinite; }
  @keyframes spin { to { transform: rotate(360deg); } }
  section { margin-top: 16px; border: 1px solid var(--divider-color); border-radius: 12px; overflow: hidden; }
  header { display: flex; align-items: center; gap: 12px; padding: 12px 16px;
           background: var(--secondary-background-color, rgba(127,127,127,.06)); }
  .gico { --mdc-icon-size: 24px; }
  img.gico { width: 26px; height: 26px; object-fit: contain; }
  .gtxt { flex: 1; min-width: 0; }
  .gname { font-weight: 600; font-size: 15px; color: var(--primary-text-color); }
  .gsub { font-size: 12px; color: var(--secondary-text-color); }
  .count { min-width: 24px; height: 24px; padding: 0 8px; box-sizing: border-box; border-radius: 12px; display: grid; place-items: center;
           background: var(--warning-color, #f4a100); color: #fff; font-size: 13px; font-weight: 700; }
  .row { display: flex; align-items: center; gap: 12px; padding: 10px 16px; border-top: 1px solid var(--divider-color); cursor: pointer; }
  .row:hover, .row:focus-visible { background: rgba(127,127,127,.08); outline: none; }
  .row.dim .name { color: var(--secondary-text-color); font-weight: 500; }
  .ico { width: 36px; height: 36px; flex: none; border-radius: 10px; display: grid; place-items: center; background: rgba(127,127,127,.12); }
  .ico img { width: 24px; height: 24px; border-radius: 4px; object-fit: contain; }
  .ico:has(img) { background: #fff; box-shadow: inset 0 0 0 1px rgba(0,0,0,.08); }
  .ico ha-icon { --mdc-icon-size: 22px; }
  .docker { color: #1d91e6; } .proxmox { color: #e57000; } .nextcloud { color: #0082c9; } .apt { color: #d6a100; } .ha { color: #18bcf2; }
  .txt { flex: 1; min-width: 0; }
  .name { font-weight: 600; color: var(--primary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub { font-size: 12.5px; color: var(--secondary-text-color); margin-top: 2px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .sub code { font-size: 12px; background: rgba(127,127,127,.12); padding: 1px 5px; border-radius: 4px; }
  .sep { margin: 0 6px; opacity: .6; }
  .warn { color: var(--error-color, #db4437); font-weight: 600; }
  .pill { flex: none; display: inline-flex; align-items: center; gap: 4px; font-size: 12.5px; font-weight: 600; padding: 4px 10px; border-radius: 12px; white-space: nowrap; }
  .pill ha-icon { --mdc-icon-size: 14px; }
  .pill.new { background: rgba(67,160,71,.15); color: var(--success-color, #2e7d32); }
  .pill.mid { background: rgba(244,161,0,.18); color: #b26a00; }
  .pill.old { background: rgba(219,68,55,.15); color: var(--error-color, #c62828); }
  .pill.ok  { background: transparent; color: var(--success-color, #2e7d32); }
  .pill.err { background: rgba(127,127,127,.15); color: var(--secondary-text-color); }
  button.ghost.active { background: var(--primary-color); color: var(--text-primary-color, #fff); border-color: transparent; }
  button.eye { background: transparent; color: var(--primary-text-color); padding: 6px; border-radius: 50%; flex: none; }
  button.eye:hover { background: rgba(127,127,127,.15); }
  button.eye.off { color: var(--secondary-text-color); }
  button.eye:disabled { opacity: .35; cursor: default; }
  button.eye ha-icon { --mdc-icon-size: 22px; }
  .masked .name, .masked .gname, .masked .sub, .masked .ico, .masked .gico { opacity: .4; text-decoration: line-through; }
  .masked .ico, .masked .gico { text-decoration: none; }
  .editbar { display: flex; align-items: center; gap: 8px; margin-top: 12px; padding: 10px 14px; border-radius: 10px; font-size: 13.5px;
             background: rgba(3,169,244,.1); color: var(--primary-text-color); }
  .editbar ha-icon { --mdc-icon-size: 18px; color: var(--primary-color); }
  .empty { padding: 32px; text-align: center; color: var(--secondary-text-color); font-size: 16px; }
  @media (max-width: 600px) { ha-card { padding: 14px; } .sub { white-space: normal; } }
`;

if (!customElements.get("homelab-updates-card")) {
  customElements.define("homelab-updates-card", HomelabUpdatesCard);
}
window.customCards = window.customCards || [];
if (!window.customCards.some((c) => c.type === "homelab-updates-card")) {
  window.customCards.push({
    type: "homelab-updates-card",
    name: "Homelab Updates",
    description: "Mises à jour disponibles, regroupées par environnement / nœud.",
  });
}
