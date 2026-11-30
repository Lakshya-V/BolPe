import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import { UiLanguageProvider } from "./i18n/UiLanguage.jsx";
import "./styles.css";

if (import.meta.env.PROD && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js", { updateViaCache: "none" }).catch((error) => {
      console.warn("BolPe service worker registration failed", error);
    });
  });
}

createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <UiLanguageProvider>
      <App />
    </UiLanguageProvider>
  </React.StrictMode>,
);
