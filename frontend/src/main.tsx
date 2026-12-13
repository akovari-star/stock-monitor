import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./styles.css";

document.documentElement.lang = (() => {
  try {
    return JSON.parse(localStorage.getItem("stockmonitor.prefs") || "{}").lang || "hu";
  } catch {
    return "hu";
  }
})();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
