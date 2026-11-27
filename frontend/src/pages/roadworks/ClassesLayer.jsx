import L from "leaflet";
import { Popconfirm, Button } from "antd";
import { useEffect, useMemo } from "react";
import { Pane, Polyline, Popup, Tooltip, useMap } from "react-leaflet";
import { useTranslation } from "react-i18next";
import { Trash2 } from "lucide-react";
import { dateTime } from "../../utils";
import { CLASS_PARAMS } from "./classes";
import { kmLabel, lengthLabel } from "./useRoadworks";

/**
 * The classification of the tracks on the map (inside a MapContainer), shown by the switches of the classes dial.
 * The layers always lie in one order, whatever was switched on first: each parameter has a map pane of its own at a
 * fixed height - the kind (a wide band) at the bottom, the electrification (a thin line) on it, the fence (dots) on
 * top; the works on the track are above them all (RoadworksLayer). The panes are SVG and let the clicks through
 * wherever they draw nothing, so the map's other lines stay clickable.
 * A click on a line shows what it is; whoever may, deletes it right there.
 */
// the pane of each parameter: its height on the map and its own SVG renderer
export const CLASS_PANES = Object.fromEntries(CLASS_PARAMS.map((p, i) => {
  const name = `rv-cls-${p.key}`;
  return [p.key, { name, zIndex: 401 + i, renderer: L.svg({ pane: name }) }];
}));

export default function ClassesLayer({ rw }) {
  const { t } = useTranslation();
  const map = useMap();
  const shown = useMemo(() => CLASS_PARAMS.flatMap((p) => (rw.classView[p.key]?.on
    ? rw.classes.filter((c) => c.param === p.key && c.path.length > 1)
      .map((c) => ({ c, v: p.values.find((x) => x.key === c.value), p }))
      .filter(({ v }) => v && !v.hidden && !rw.classView[p.key].off.includes(v.key))
    : [])), [rw.classes, rw.classView]);
  const editing = rw.writing;
  // "show on the map" in the list of the classification
  useEffect(() => {
    const f = rw.classFocus;
    if (!f?.paths?.length) return;
    const narrow = map.getSize().x < 760;
    map.flyToBounds(L.latLngBounds(f.paths.flat()), { paddingTopLeft: [narrow ? 30 : 420, 110], paddingBottomRight: [80, 90], maxZoom: 16, duration: 0.8 });
  }, [rw.classFocus?.tick]); // eslint-disable-line

  return CLASS_PARAMS.map((param) => (
    <Pane key={param.key} name={CLASS_PANES[param.key].name} className="rv-svg-pane" style={{ zIndex: CLASS_PANES[param.key].zIndex }}>
      {shown.filter(({ p }) => p.key === param.key).map(({ c, v, p }) => (
    <Polyline key={`c${c.id}-${editing ? "e" : "v"}`} renderer={CLASS_PANES[p.key].renderer}
      positions={c.path} pathOptions={{ ...p.style(v), ...(editing ? { opacity: 0.35 } : {}) }} interactive={!editing}>
      <Tooltip sticky>
        <b>{t(`roadworks.cls.p.${p.key}`)}:</b> {t(`roadworks.cls.v.${p.key}.${v.key}`)}
      </Tooltip>
      <Popup maxWidth={300} minWidth={220}>
        <div className="rv-cls-pop">
          <div className="hd"><i className={`sw ${p.key}`} style={{ "--c": v.color }} /><span>{t(`roadworks.cls.p.${p.key}`)}</span></div>
          <b>{t(`roadworks.cls.v.${p.key}.${v.key}`)}</b>
          <span>{kmLabel(t, c.kmFrom)} — {kmLabel(t, c.kmTo)} · {lengthLabel(t, c.lengthM)}</span>
          <span>{c.author} · {dateTime(c.createdAt)}</span>
          {c.canEdit && (
            <Popconfirm title={t("roadworks.cls.deleteConfirm")} onConfirm={() => { map.closePopup(); rw.removeClass(c); }} okButtonProps={{ danger: true }}>
              <Button size="small" danger icon={<Trash2 size={13} />} style={{ marginTop: 6 }}>{t("common.delete")}</Button>
            </Popconfirm>
          )}
        </div>
      </Popup>
    </Polyline>
      ))}
    </Pane>
  ));
}
