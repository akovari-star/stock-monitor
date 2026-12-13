import { api } from "../api";
import { useT } from "../i18n";
import { useStore } from "../store";
import { IX } from "./icons";

export function SettingsDrawer() {
  const t = useT();
  const lang = useStore((s) => s.lang);
  const newsEnabled = useStore((s) => s.newsEnabled);
  const config = useStore((s) => s.config);
  const setPrefs = useStore((s) => s.setPrefs);
  const toast = useStore((s) => s.toast);
  const close = () => useStore.setState({ panel: null });

  return (
    <>
      <div className="drawer-backdrop" onClick={close} />
      <aside className="drawer" data-testid="settings-drawer">
        <header>
          <h2>{t("settings")}</h2>
          <button className="icon-btn" onClick={close} aria-label={t("close")}><IX /></button>
        </header>
        <div className="body">
          <div className="field">
            <label>{t("language")}</label>
            <div className="seg">
              <button className={lang === "hu" ? "active" : ""} onClick={() => setPrefs({ lang: "hu" })}>Magyar</button>
              <button className={lang === "en" ? "active" : ""} onClick={() => setPrefs({ lang: "en" })}>English</button>
            </div>
          </div>
          <div className="field">
            <label>{t("showNews")}</label>
            <input
              type="checkbox"
              checked={newsEnabled}
              disabled={config ? !config.news_enabled : false}
              onChange={(e) => setPrefs({ newsEnabled: e.target.checked })}
            />
          </div>
          {config?.smtp_configured && (
            <div className="field">
              <label>SMTP</label>
              <button
                className="btn"
                onClick={() =>
                  api.post("/api/alerts/test-email").then(() => toast("✓ " + t("testEmail"))).catch((e) => toast(e.message, "error"))
                }
              >
                {t("testEmail")}
              </button>
            </div>
          )}
          <div className="section-title" style={{ fontSize: 16 }}>{t("shortcuts")}</div>
          <p className="muted small" style={{ lineHeight: 1.7 }}>{t("shortcutsText")}</p>
          <div className="section-title" style={{ fontSize: 16 }}>{t("dataSource")}</div>
          <p className="small">
            {config?.source} · Stock Monitor {config?.version}
          </p>
          <div className="muted small">{t("limitations")}:</div>
          <ul className="muted small" style={{ paddingLeft: 18, lineHeight: 1.6 }}>
            {config?.limitations.map((l, i) => (
              <li key={i}>{l}</li>
            ))}
          </ul>
          {config?.desktop ? (
            <p className="muted small" style={{ marginTop: 24 }}>{t("dataFolder")}</p>
          ) : (
          <div style={{ marginTop: 24 }}>
            <button
              className="btn danger"
              onClick={async () => {
                await api.post("/api/auth/logout").catch(() => undefined);
                useStore.setState({ auth: "login", panel: null });
              }}
            >
              {t("logout")}
            </button>
          </div>
          )}
        </div>
      </aside>
    </>
  );
}
