import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach } from "vitest";

import { setAccessToken } from "../services/api";

afterEach(() => {
  cleanup();
  setAccessToken(null);
  document.cookie = "trustlayer_csrf_token=; Path=/; Max-Age=0";
  window.history.replaceState({}, "", "/");
  window.localStorage.clear();
  window.sessionStorage.clear();
});
