import { useState } from "react";
import { api } from "../api";
import { useT } from "../i18n";

export function Login({ onDone }: { onDone: () => void }) {
  const t = useT();
  const [pw, setPw] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="login">
      <form
        onSubmit={async (e) => {
          e.preventDefault();
          setBusy(true);
          setErr("");
          try {
            await api.post("/api/auth/login", { password: pw });
            onDone();
          } catch (ex: any) {
            setErr(ex.status === 401 ? t("wrongPassword") : ex.message);
          } finally {
            setBusy(false);
          }
        }}
      >
        <h1>{t("appName")}</h1>
        <input
          type="password"
          autoFocus
          autoComplete="current-password"
          placeholder={t("password")}
          aria-label={t("password")}
          value={pw}
          onChange={(e) => setPw(e.target.value)}
        />
        <button className="btn primary" style={{ height: 40 }} disabled={busy || !pw}>
          {t("login")}
        </button>
        <div className="err">{err}</div>
      </form>
    </div>
  );
}
