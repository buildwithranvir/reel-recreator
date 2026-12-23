import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import App from "./App";
import Guard from "./components/Guard";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <Guard what="This page">
      <App />
    </Guard>
  </StrictMode>,
);
