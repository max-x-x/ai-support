import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { Admin } from "./pages/Admin";
import { Store } from "./pages/Store";
import { Widget } from "./pages/Widget";
import "@fontsource/montserrat/cyrillic-400.css";
import "@fontsource/montserrat/cyrillic-500.css";
import "@fontsource/montserrat/cyrillic-600.css";
import "@fontsource/montserrat/cyrillic-700.css";
import "@fontsource/montserrat/latin-400.css";
import "@fontsource/montserrat/latin-500.css";
import "@fontsource/montserrat/latin-600.css";
import "@fontsource/montserrat/latin-700.css";
import "./styles.css";
import "./pages/workspace.css";
import "./pages/documents.css";
import "./pages/operations.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    {location.pathname === "/widget" ? (
      <Widget />
    ) : location.pathname.startsWith("/admin") ? (
      <Admin />
    ) : (
      <Store />
    )}
  </StrictMode>,
);
