/* Störmelder: Badge mit Popup für den Dashboard-Header. */

const CATEGORY_ORDER = [
  "integration",
  "problem",
  "repair",
  "unavailable",
  "battery",
  "update",
];

const CATEGORY_LABELS = {
  integration: "Integrationen",
  problem: "Gerätefehler",
  repair: "Reparaturen",
  unavailable: "Nicht verfügbar",
  battery: "Batterie",
  update: "Updates",
};

const SEVERITY = {
  critical: { color: "var(--error-color, #db4437)", icon: "mdi:alert-octagon" },
  warning: { color: "var(--warning-color, #ffa600)", icon: "mdi:alert" },
  info: { color: "var(--info-color, #039be5)", icon: "mdi:information" },
  ok: { color: "var(--success-color, #43a047)", icon: "mdi:check-circle" },
};

const URL_PARAM = "stoermelder";

const escapeHtml = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]
  );

const formatSince = (iso) => {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const time = date.toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit" });
  if (date.toDateString() === now.toDateString()) return `seit ${time}`;
  const day = date.toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" });
  return `seit ${day}, ${time}`;
};

class StoermelderBadge extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._issues = [];
    this._severity = "ok";
    this._loaded = false;
    this._unsub = null;
    this._subscribing = false;
    this._onLocationChanged = () => this._checkUrl();
  }

  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config || {};
    this._render();
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first || (!this._unsub && !this._subscribing)) this._subscribe();
  }

  get hass() {
    return this._hass;
  }

  connectedCallback() {
    window.addEventListener("location-changed", this._onLocationChanged);
    window.addEventListener("popstate", this._onLocationChanged);
    if (this._hass && !this._unsub) this._subscribe();
    this._render();
    this._checkUrl();
  }

  disconnectedCallback() {
    window.removeEventListener("location-changed", this._onLocationChanged);
    window.removeEventListener("popstate", this._onLocationChanged);
    if (this._unsub) {
      this._unsub.then((unsub) => unsub()).catch(() => {});
      this._unsub = null;
    }
  }

  async _subscribe() {
    if (!this._hass || this._subscribing || !this.isConnected) return;
    this._subscribing = true;
    try {
      this._unsub = this._hass.connection.subscribeMessage(
        (msg) => {
          this._issues = msg.issues || [];
          this._severity = msg.severity || "ok";
          this._loaded = Boolean(msg.loaded);
          this._render();
          this._renderDialog();
        },
        { type: "stoermelder/subscribe" }
      );
      await this._unsub;
    } catch (err) {
      this._unsub = null;
      // eslint-disable-next-line no-console
      console.warn("Störmelder: Abo fehlgeschlagen", err);
    } finally {
      this._subscribing = false;
    }
  }

  get _active() {
    return this._issues.filter((i) => !i.muted_until);
  }

  get _editMode() {
    return Boolean(this.preview) || new URLSearchParams(location.search).has("edit");
  }

  _checkUrl() {
    const params = new URLSearchParams(location.search);
    if (params.get(URL_PARAM) !== "open") return;
    params.delete(URL_PARAM);
    const query = params.toString();
    history.replaceState(
      history.state,
      "",
      `${location.pathname}${query ? `?${query}` : ""}${location.hash}`
    );
    this._open();
  }

  _render() {
    if (!this.shadowRoot) return;
    const count = this._active.length;
    const hidden =
      count === 0 &&
      !this._config.show_when_ok &&
      !this._editMode &&
      !(this._dialog && this._dialog.open);
    const sev = SEVERITY[this._severity] || SEVERITY.ok;
    const label = this._loaded
      ? count === 0
        ? "Alles in Ordnung"
        : `${count} ${count === 1 ? "Meldung" : "Meldungen"}`
      : "Störmelder";
    if (!this._chip) {
      this.shadowRoot.innerHTML = `
        <style>${StoermelderBadge.styles}</style>
        <button class="chip" type="button" part="chip">
          <ha-icon class="icon"></ha-icon>
          <span class="label"></span>
        </button>
        <dialog part="dialog"></dialog>`;
      this._chip = this.shadowRoot.querySelector(".chip");
      this._dialog = this.shadowRoot.querySelector("dialog");
      this._chip.addEventListener("click", () => this._open());
      this._dialog.addEventListener("click", (ev) => {
        if (ev.target === this._dialog) this._dialog.close();
      });
      this._dialog.addEventListener("close", () => this._render());
    }
    this.style.display = hidden ? "none" : "";
    this._chip.style.setProperty("--sm-color", sev.color);
    this._chip.querySelector(".icon").setAttribute("icon", sev.icon);
    this._chip.querySelector(".label").textContent = label;
    this._chip.setAttribute("aria-label", `Störmelder: ${label}`);
  }

  _open() {
    if (!this._dialog) this._render();
    this._renderDialog();
    if (!this._dialog.open) {
      if (this.style.display === "none") this.style.display = "";
      this._dialog.showModal();
    }
  }

  _close() {
    if (this._dialog && this._dialog.open) this._dialog.close();
    this._render();
  }

  _renderDialog() {
    if (!this._dialog) return;
    const isAdmin = Boolean(this._hass && this._hass.user && this._hass.user.is_admin);
    const groups = CATEGORY_ORDER.map((category) => {
      const items = this._issues
        .filter((i) => i.category === category)
        .sort((a, b) => {
          const muted = Number(Boolean(a.muted_until)) - Number(Boolean(b.muted_until));
          return muted || new Date(a.since) - new Date(b.since);
        });
      return { category, items };
    }).filter((g) => g.items.length);

    const body = groups.length
      ? groups
          .map(
            ({ category, items }) => `
          <section>
            <h3>${escapeHtml(CATEGORY_LABELS[category] || category)} <span class="count">${items.length}</span></h3>
            <ul>
              ${items
                .map((item) => {
                  const muted = Boolean(item.muted_until);
                  const meta = [
                    item.detail,
                    item.integration && item.integration.title,
                    formatSince(item.since),
                  ]
                    .filter(Boolean)
                    .map(escapeHtml)
                    .join(" · ");
                  const action = isAdmin
                    ? `<button class="mute" type="button" data-key="${escapeHtml(item.key)}" data-muted="${muted}">${
                        muted ? "Stumm aufheben" : "24 h stumm"
                      }</button>`
                    : "";
                  return `<li class="${muted ? "muted" : ""}">
                    <a href="${escapeHtml(item.link || "#")}" data-link="${escapeHtml(item.link || "")}">
                      <span class="title">${escapeHtml(item.title)}</span>
                      <span class="meta">${meta}${
                        muted ? ` · stumm bis ${escapeHtml(formatSince(item.muted_until).replace("seit ", ""))}` : ""
                      }</span>
                    </a>
                    ${action}
                  </li>`;
                })
                .join("")}
            </ul>
          </section>`
          )
          .join("")
      : `<p class="empty">Alles in Ordnung</p>`;

    this._dialog.innerHTML = `
      <header>
        <h2>Störmelder</h2>
        <button class="close" type="button" aria-label="Schließen">✕</button>
      </header>
      <div class="content">${body}</div>`;
    this._dialog.querySelector(".close").addEventListener("click", () => this._close());
    this._dialog.querySelectorAll("a[data-link]").forEach((a) =>
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        const link = a.dataset.link;
        if (!link) return;
        this._close();
        history.pushState(null, "", link);
        window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
      })
    );
    this._dialog.querySelectorAll("button.mute").forEach((button) =>
      button.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const muted = button.dataset.muted === "true";
        button.disabled = true;
        try {
          await this._hass.callWS({
            type: muted ? "stoermelder/unmute" : "stoermelder/mute",
            key: button.dataset.key,
          });
        } catch (err) {
          button.disabled = false;
          // eslint-disable-next-line no-console
          console.warn("Störmelder: Aktion fehlgeschlagen", err);
        }
      })
    );
  }

  static get styles() {
    return `
      :host { display: inline-block; }
      .chip {
        display: inline-flex; align-items: center; gap: 6px;
        height: var(--ha-badge-size, 36px); padding: 0 12px 0 8px;
        border-radius: var(--ha-badge-border-radius, 18px);
        border: var(--ha-card-border-width, 1px) solid var(--ha-card-border-color, var(--divider-color, #e0e0e0));
        background: var(--ha-card-background, var(--card-background-color, #fff));
        color: var(--primary-text-color);
        font: inherit; font-size: 14px; font-weight: 500; cursor: pointer;
        box-shadow: var(--ha-card-box-shadow, none);
      }
      .chip:focus-visible { outline: 2px solid var(--sm-color); outline-offset: 2px; }
      .icon { color: var(--sm-color); --mdc-icon-size: 18px; }
      dialog {
        width: min(560px, calc(100vw - 32px)); max-height: min(80vh, 720px);
        padding: 0; border: none; border-radius: var(--ha-dialog-border-radius, 24px);
        background: var(--ha-card-background, var(--card-background-color, #fff));
        color: var(--primary-text-color);
        box-shadow: 0 8px 32px rgba(0, 0, 0, 0.3);
      }
      dialog::backdrop { background: rgba(0, 0, 0, 0.4); }
      header { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px 8px; }
      h2 { margin: 0; font-size: 20px; font-weight: 500; }
      .close { border: none; background: none; color: var(--secondary-text-color); font-size: 18px; cursor: pointer; padding: 8px; }
      .content { padding: 0 20px 20px; overflow-y: auto; max-height: calc(min(80vh, 720px) - 64px); }
      h3 { font-size: 14px; font-weight: 600; margin: 16px 0 6px; color: var(--secondary-text-color); }
      .count { font-weight: 400; }
      ul { list-style: none; margin: 0; padding: 0; }
      li { display: flex; align-items: center; gap: 8px; border-top: 1px solid var(--divider-color, #e0e0e0); }
      li:first-child { border-top: none; }
      li a { flex: 1; display: flex; flex-direction: column; gap: 2px; padding: 10px 0; color: inherit; text-decoration: none; min-width: 0; }
      li a:hover .title { text-decoration: underline; }
      .title { font-size: 15px; }
      .meta { font-size: 13px; color: var(--secondary-text-color); overflow-wrap: anywhere; }
      li.muted { opacity: 0.55; }
      .mute {
        flex: none; border: 1px solid var(--divider-color, #e0e0e0); border-radius: 16px;
        background: none; color: var(--primary-text-color); font: inherit; font-size: 12px;
        padding: 4px 10px; cursor: pointer;
      }
      .mute:disabled { opacity: 0.5; cursor: default; }
      .empty { margin: 16px 0 8px; color: var(--secondary-text-color); }
    `;
  }
}

if (!customElements.get("stoermelder-badge")) {
  customElements.define("stoermelder-badge", StoermelderBadge);
  window.customBadges = window.customBadges || [];
  window.customBadges.push({
    type: "stoermelder-badge",
    name: "Störmelder",
    description: "Offene Statusmeldungen mit Popup",
    preview: true,
  });
}
