import axios from "axios";

export const API_URL = import.meta.env.VITE_API_URL || "";
// The sign-in lives as long as the tab: it is kept in sessionStorage, so a closed browser or a new tab opens on the
// sign-in page. Some browsers bring a closed tab back together with its sessionStorage ("continue where you left
// off"); the time the page was left tells that apart from a reload, which comes back within seconds.
const RELOAD_MS = 20000;
const store = {
  get: (k) => { try { return sessionStorage.getItem(k); } catch { return null; } },
  set: (k, v) => { try { v == null ? sessionStorage.removeItem(k) : sessionStorage.setItem(k, v); } catch { /* noop */ } },
};
try {
  for (const k of ["rv_access", "rv_refresh"]) localStorage.removeItem(k); // where they were kept before, for days
  const left = Number(sessionStorage.getItem("rv_left") || 0);
  sessionStorage.removeItem("rv_left");
  if (left && Date.now() - left > RELOAD_MS) for (const k of ["rv_access", "rv_refresh"]) sessionStorage.removeItem(k);
} catch { /* noop */ }
window.addEventListener("pagehide", () => { store.set("rv_left", String(Date.now())); });
export const tokens = {
  get access() { return store.get("rv_access"); },
  get refresh() { return store.get("rv_refresh"); },
  set(a, r) { store.set("rv_access", a); store.set("rv_refresh", r); },
  clear() { store.set("rv_access", null); store.set("rv_refresh", null); },
};

const api = axios.create({ baseURL: API_URL });
api.interceptors.request.use((cfg) => {
  if (tokens.access) cfg.headers.Authorization = `Bearer ${tokens.access}`;
  return cfg;
});

let refreshing = null;
api.interceptors.response.use(
  (r) => r,
  async (err) => {
    const orig = err.config;
    if (err.response?.status === 401 && tokens.refresh && !orig._retry && !orig.url.includes("/auth/")) {
      orig._retry = true;
      try {
        refreshing = refreshing || axios.post(`${API_URL}/api/auth/refresh`, { refreshToken: tokens.refresh });
        const { data } = await refreshing;
        tokens.set(data.accessToken, data.refreshToken);
        return api(orig);
      } catch (e) {
        tokens.clear();
        window.location.href = "/login";
        throw e;
      } finally { refreshing = null; }
    }
    throw err;
  }
);
export default api;

export const get = (url, params) => api.get(url, { params }).then((r) => r.data);
