import { useCallback, useEffect, useMemo, useState } from "react";
import { App } from "antd";
import { useTranslation } from "react-i18next";
import api, { get } from "../../api";
import { isAdmin, useAuth } from "../../store/auth";
import { store } from "../../utils";
import { CLASS_VIEW_KEY, DEFAULT_CLASS_VIEW } from "./classes";

/** A work goes on between its start and its end; one finished ahead of time is done at once. */
export const statusOf = (w, now) => (w.closedAt || new Date(w.endsAt) <= now ? "done" : new Date(w.startsAt) > now ? "planned" : "active");
export const STATUS_COLORS = { active: "#dc2626", planned: "#f59e0b", done: "#64748b" };

/** "3463 km PK3": the km post and the picket after it, as the marks stand on the map (3463.3 = post 3463 + 300 m). */
export function kmLabel(t, km) {
  const n = Math.floor(km + 1e-6);
  const m = Math.round((km - n) * 1000);
  const post = t("roadworks.km", { n });
  if (!m) return post;
  return m % 100 === 0 ? `${post} ${t("roadworks.pk", { n: m / 100 })}` : `${post} + ${m} ${t("roadworks.m")}`;
}
export const lengthLabel = (t, m) => (m >= 1000 ? `${(m / 1000).toLocaleString("ru-RU", { maximumFractionDigits: 1 })} ${t("common.km")}` : `${m} ${t("roadworks.m")}`);

const NO_DRAFT = { start: null, end: null, path: null, lengthM: null, changed: false };
const point = (p) => ({ lat: p.lat, lng: p.lng });

/**
 * The protocols of works on the track (Yo'l xo'jaligi): the list, the one that is selected, and the protocol that is
 * being written with its stretch picked on the map. Shared by the list panel and the map layer.
 */
export function useRoadworks() {
  const { t } = useTranslation();
  const { message } = App.useApp();
  const { user } = useAuth();
  const canWrite = isAdmin(user) || user?.role === "trackman";
  const [rows, setRows] = useState([]); // the works going on and the ones ahead
  const [archive, setArchive] = useState(null); // the finished ones; asked for when the archive is opened
  const [tab, setTab] = useState("current");
  const [now, setNow] = useState(() => new Date());
  const [selected, setSelected] = useState(null); // {id, tick}: a new tick makes the map fly to the stretch
  const [form, setForm] = useState(null); // null | {id?, ...the protocol being changed}
  const [draft, setDraft] = useState(NO_DRAFT); // the stretch of the protocol being written
  const [picking, setPicking] = useState(null); // null | "start" | "end": the end the next click on the map sets
  const [busy, setBusy] = useState(false);
  // the classification of the tracks: the stretches, what of them is shown, the classification being written
  const [classes, setClasses] = useState([]);
  const [classView, setClassViewState] = useState(() => ({ ...DEFAULT_CLASS_VIEW, ...store.get(CLASS_VIEW_KEY, {}) }));
  const setClassView = useCallback((fn) => setClassViewState((v) => { const n = fn(v); store.set(CLASS_VIEW_KEY, n); return n; }), []);
  const [classFocus, setClassFocus] = useState(null); // {paths, tick}: the map flies there
  const focusClass = useCallback((items) => setClassFocus({ paths: items.map((c) => c.path), tick: Date.now() }), []);
  const [classForm, setClassForm] = useState(null); // null | {} (a new one) | {group} (one of the list being changed)

  const fail = useCallback((e) => {
    const code = e?.response?.data?.detail;
    message.error(typeof code === "string" ? t(`roadworks.err.${code}`, { defaultValue: t("common.error") }) : t("common.error"));
  }, [message, t]);

  const load = useCallback(() => get("/api/roadworks").then(setRows).catch(() => {}), []);
  const loadClasses = useCallback(() => get("/api/roadworks/classes").then(setClasses).catch(() => {}), []);
  useEffect(() => { loadClasses(); }, [loadClasses]);
  const loadArchive = useCallback(() => get("/api/roadworks", { archive: true }).then(setArchive).catch(() => setArchive([])), []);
  useEffect(() => {
    load();
    const a = setInterval(load, 60000);
    const b = setInterval(() => setNow(new Date()), 20000); // a work starts and ends by the clock, with no reload
    return () => { clearInterval(a); clearInterval(b); };
  }, [load]);
  useEffect(() => { if (tab === "archive") loadArchive(); }, [tab, loadArchive]);

  // those going on first, then the ones ahead by their start
  const current = useMemo(() => rows.map((w) => ({ ...w, status: statusOf(w, now) })).filter((w) => w.status !== "done")
    .sort((a, b) => (a.status === b.status ? new Date(a.startsAt) - new Date(b.startsAt) : a.status === "active" ? -1 : 1)), [rows, now]);
  const done = useMemo(() => (archive || []).map((w) => ({ ...w, status: "done" })), [archive]);
  const selectedWork = useMemo(() => (selected ? [...current, ...done].find((w) => w.id === selected.id) || null : null), [selected, current, done]);
  // on the map: everything going on or ahead, and a finished one while it is the selected one
  const onMap = useMemo(() => (selectedWork?.status === "done" ? [...current, selectedWork] : current), [current, selectedWork]);

  const select = useCallback((id, fly = true) => setSelected((s) => (id == null ? null : { id, tick: fly ? Date.now() : s?.tick })), []);

  /** a new classification, or (`group`, a card of the list) the one saved together, to be changed */
  const openClassForm = useCallback((group) => {
    setForm(null);
    setClassForm(group?.items ? { group } : {});
    const path = group?.items?.[0]?.path;
    setDraft(path?.length > 1 ? {
      start: { km: group.kmFrom, lat: path[0][0], lng: path[0][1] }, end: { km: group.kmTo, lat: path.at(-1)[0], lng: path.at(-1)[1] },
      path, lengthM: group.lengthM, changed: false,
    } : NO_DRAFT);
    setPicking(null);
  }, []);
  const closeClassForm = useCallback(() => { setClassForm(null); setDraft(NO_DRAFT); setPicking(null); }, []);
  const saveClass = useCallback(async (v) => {
    if (!draft.path) { message.warning(t("roadworks.needStretch")); return; }
    const given = Object.fromEntries(Object.entries(v).filter(([, x]) => x));
    if (!Object.keys(given).length) { message.warning(t("roadworks.cls.needParam")); return; }
    const group = classForm?.group;
    setBusy(true);
    try {
      // a card being changed is replaced whole (a value cleared is no longer classified there); its stretch is sent
      // only when it was picked anew
      if (group) await api.put("/api/roadworks/classes", { ids: group.items.map((c) => c.id), ...given, ...(draft.changed ? { start: point(draft.start), end: point(draft.end) } : {}) });
      else await api.post("/api/roadworks/classes", { start: point(draft.start), end: point(draft.end), ...given });
      message.success(t("roadworks.cls.saved"));
      closeClassForm();
      // what was just classified is shown, whatever was switched off before
      setClassView((cv) => Object.fromEntries(Object.entries(cv).map(([k, x]) => [k, given[k] ? { on: true, off: x.off.filter((o) => o !== given[k]) } : x])));
      await loadClasses();
    } catch (e) { fail(e); } finally { setBusy(false); }
  }, [draft, classForm, message, t, closeClassForm, setClassView, loadClasses, fail]);
  /** deletes one classified stretch, or several (a whole group saved together) */
  const removeClass = useCallback(async (c) => {
    try {
      for (const x of Array.isArray(c) ? c : [c]) await api.delete(`/api/roadworks/classes/${x.id}`);
      message.success(t("roadworks.cls.deleted"));
    } catch (e) { fail(e); }
    await loadClasses();
  }, [message, t, loadClasses, fail]);
  // the list for whoever writes: what was saved together (one form) on one stretch is one card, newest first
  const classGroups = useMemo(() => {
    const by = new Map();
    for (const c of classes) {
      // (saved before the batches were kept: by its author and the second it was saved)
      const k = `${c.batch > 0 ? c.batch : `${c.author}@${(c.createdAt || "").slice(0, 19)}`}|${c.kmFrom}|${c.kmTo}`;
      if (!by.has(k)) by.set(k, { key: k, kmFrom: c.kmFrom, kmTo: c.kmTo, lengthM: c.lengthM, author: c.author, createdAt: c.createdAt, items: [] });
      by.get(k).items.push(c);
    }
    return [...by.values()].sort((a, b) => (a.createdAt < b.createdAt ? 1 : -1));
  }, [classes]);

  const openForm = useCallback((w) => {
    setClassForm(null);
    setForm(w ? { id: w.id, startsAt: w.startsAt, endsAt: w.endsAt, reason: w.reason, note: w.note } : {});
    setDraft(w ? { start: { km: w.kmFrom, lat: w.from[0], lng: w.from[1] }, end: { km: w.kmTo, lat: w.to[0], lng: w.to[1] }, path: w.path, lengthM: w.lengthM, changed: false } : NO_DRAFT);
    setPicking(null);
  }, []);
  const closeForm = useCallback(() => { setForm(null); setDraft(NO_DRAFT); setPicking(null); }, []);
  /** the stretch is picked anew: first its start, then its end */
  const startPicking = useCallback(() => { setDraft({ ...NO_DRAFT, changed: true }); setPicking("start"); }, []);

  const pickAt = useCallback(async (ll) => {
    if (!picking || busy) return;
    setBusy(true);
    try {
      const { data: mark } = await api.post("/api/roadworks/pick", point(ll));
      if (picking === "start") {
        setDraft({ ...NO_DRAFT, start: mark, changed: true });
        setPicking("end");
        return;
      }
      // the server draws the track between the two marks; a pair it cannot join leaves the end to be clicked again
      const { data: s } = await api.post("/api/roadworks/stretch", { start: point(draft.start), end: point(mark) });
      setDraft({ start: s.start, end: s.end, path: s.path, lengthM: s.lengthM, changed: true });
      setPicking(null);
    } catch (e) { fail(e); } finally { setBusy(false); }
  }, [picking, busy, draft.start, fail]);

  /** An end typed in (a km, a picket, a station) instead of clicked; with both ends known the track is drawn. */
  const setEnd = useCallback(async (k, mark) => {
    const d = { ...draft, [k]: mark, path: null, lengthM: null, changed: true };
    setDraft(d);
    setPicking(null);
    if (!d.start || !d.end) return;
    setBusy(true);
    try {
      const { data: s } = await api.post("/api/roadworks/stretch", { start: point(d.start), end: point(d.end) });
      setDraft({ start: s.start, end: s.end, path: s.path, lengthM: s.lengthM, changed: true });
    } catch (e) { fail(e); } finally { setBusy(false); }
  }, [draft, fail]);

  const refresh = useCallback(() => Promise.all([load(), archive ? loadArchive() : null]), [load, loadArchive, archive]);

  const save = useCallback(async (v) => {
    if (!draft.path) { message.warning(t("roadworks.needStretch")); return; }
    const body = {
      startsAt: v.startsAt.toISOString(), endsAt: v.endsAt.toISOString(), reason: v.reason, note: v.note || "",
      ...(form?.id && !draft.changed ? {} : { start: point(draft.start), end: point(draft.end) }),
    };
    setBusy(true);
    try {
      const { data: w } = form?.id ? await api.patch(`/api/roadworks/${form.id}`, body) : await api.post("/api/roadworks", body);
      message.success(t("roadworks.saved"));
      closeForm();
      await refresh();
      setTab(statusOf(w, new Date()) === "done" ? "archive" : "current");
      select(w.id);
    } catch (e) { fail(e); } finally { setBusy(false); }
  }, [draft, form, message, t, closeForm, refresh, select, fail]);

  const finish = useCallback(async (w) => {
    try { await api.post(`/api/roadworks/${w.id}/finish`); message.success(t("roadworks.finished")); select(null); await refresh(); } catch (e) { fail(e); }
  }, [message, t, refresh, select, fail]);
  const remove = useCallback(async (w) => {
    try { await api.delete(`/api/roadworks/${w.id}`); message.success(t("roadworks.deleted")); select(null); await refresh(); } catch (e) { fail(e); }
  }, [message, t, refresh, select, fail]);

  return {
    canWrite, current, done, archiveLoaded: archive != null, onMap, tab, setTab, selected, selectedWork, select,
    classes, classGroups, classView, setClassView, classFocus, focusClass, classForm, openClassForm, closeClassForm, saveClass, removeClass,
    writing: !!form || !!classForm, // a protocol or a classification is being written: the stretch is picked on the map
    form, draft, picking, busy, openForm, closeForm, startPicking, stopPicking: () => setPicking(null), pickAt, setEnd, save, finish, remove,
    activeCount: current.filter((w) => w.status === "active").length,
  };
}
