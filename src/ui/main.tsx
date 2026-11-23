import { createRoot } from "react-dom/client";
import "@fontsource-variable/inter";
import "@hyperframes/player";
import "./styles.css";
import { App } from "./App";

createRoot(document.getElementById("app")!).render(<App />);
