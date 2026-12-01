import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import api, { tokens } from "../api";
import { store } from "../utils";
import { applyPalette, DEFAULT_PALETTE, paletteByKey } from "../palettes";

const Ctx = createContext(null);
/** After how many minutes without a touch the user is signed out; each user picks his own in the profile. */
export const IDLE_CHOICES = [5, 10, 15, 25, 30, 60, 120];
export const IDLE_DEFAULT = 25;
const IDLE_SIGNS = ["pointerdown", "pointermove", "keydown", "wheel", "touchstart", "scroll"];

export function AuthProvider({ children }) {
  const { i18n } = useTranslation();
  const [user, setUser] = useState(null);
  // minutes of idleness the user was signed out after: the sign-in page says why it is shown
  const [idleOut, setIdleOut] = useState(null);
  const [ready, setReady] = useState(false);
  const [theme, setThemeState] = useState(store.get("rv_theme", "light"));
  const [locked, setLocked] = useState(store.get("rv_locked", false));
  const [palette, setPaletteState] = useState(() => paletteByKey(store.get("rv_palette", DEFAULT_PALETTE)).key);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    applyPalette(palette, theme);
  }, [theme, palette]);
  const setPalette = (k) => { setPaletteState(k); store.set("rv_palette", k); };

  useEffect(() => {
    if (!tokens.access) { setReady(true); return; }
    api.get("/api/user/me").then((r) => setUser(r.data)).catch(() => tokens.clear()).finally(() => setReady(true));
  }, []);

  const login = useCallback(async (payload) => {
    const { data } = await api.post("/api/auth/login", payload);
    tokens.set(data.accessToken, data.refreshToken);
    setIdleOut(null);
    setUser(data.user);
    return data.user;
  }, []);

  const refreshUser = useCallback(() => api.get("/api/user/me").then((r) => { setUser(r.data); return r.data; }), []);

  const logout = useCallback(() => {
    tokens.clear();
    setUser(null);
    setLocked(false);
    store.set("rv_locked", false);
  }, []);

  // Nobody at the screen: after the user's own number of minutes without a touch the session is closed. The clock
  // is read, not counted, so a computer that slept signs out on waking.
  const idleMinutes = user ? (user.idleMinutes || IDLE_DEFAULT) : null;
  useEffect(() => {
    if (!idleMinutes) return undefined;
    let last = Date.now();
    const touch = () => { last = Date.now(); };
    const check = () => {
      if (Date.now() - last < idleMinutes * 60000) return;
      logout();
      setIdleOut(idleMinutes);
    };
    for (const e of IDLE_SIGNS) window.addEventListener(e, touch, { passive: true, capture: true });
    const timer = setInterval(check, 15000);
    document.addEventListener("visibilitychange", check);
    return () => {
      for (const e of IDLE_SIGNS) window.removeEventListener(e, touch, { capture: true });
      clearInterval(timer);
      document.removeEventListener("visibilitychange", check);
    };
  }, [idleMinutes, logout]);
  const setIdleMinutes = (n) => api.patch("/api/user/me", { idleMinutes: n }).then((r) => setUser(r.data));

  const setTheme = (t) => {
    setThemeState(t);
    store.set("rv_theme", t);
    if (user) api.patch("/api/user/me", { theme: t }).catch(() => {});
  };
  const setLang = (l) => {
    i18n.changeLanguage(l);
    try { localStorage.setItem("rv_lang", l); } catch { /* noop */ }
    if (user) api.patch("/api/user/me", { lang: l }).catch(() => {});
  };
  const lock = (v) => { setLocked(v); store.set("rv_locked", v); };

  return (
    <Ctx.Provider value={{ user, ready, login, logout, theme, setTheme, setLang, lang: i18n.language, locked, lock, palette, setPalette, refreshUser, setIdleMinutes, idleOut }}>
      {children}
    </Ctx.Provider>
  );
}

export const useAuth = () => useContext(Ctx);

/** Pages an admin can grant per user (keys match backend auth.PAGES). */
export const GRANT_PAGES = ["map", "dashboard", "cameras"];
/** Every page; "roadworks" is the track worker's own page (role "trackman"): the others open that section from the map. */
export const PAGE_PATHS = { map: "/", dashboard: "/dashboard", cameras: "/cameras", roadworks: "/roadworks" };
export const isAdmin = (user) => ["superadmin", "admin"].includes(user?.role);
export const canSee = (user, page) => !user?.pages || user.pages.includes(page);
export const homePath = (user) => PAGE_PATHS[Object.keys(PAGE_PATHS).find((p) => canSee(user, p))] || "/profile";
