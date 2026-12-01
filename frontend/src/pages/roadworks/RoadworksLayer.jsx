import L from "leaflet";
import { Fragment, useEffect } from "react";
import { Marker, Pane, Polyline, Popup, useMap, useMapEvents } from "react-leaflet";
import { useTranslation } from "react-i18next";
import { roadworkEndIcon, roadworkIcon } from "../map/layers";
import { STATUS_COLORS } from "./useRoadworks";
import WorkFacts from "./WorkFacts";

const CASING = { color: "#ffffff", opacity: 0.95, lineCap: "round", lineJoin: "round" };
// the works lie above the classification of the tracks (its panes are 401..403): a pane of their own, SVG, which
// lets the clicks through where it draws nothing
const PANE = "rv-rw-works";
const RENDERER = L.svg({ pane: PANE });
const DRAFT = { color: "#b91c1c", weight: 6, opacity: 0.9, dashArray: "2 10", lineCap: "round" };

/**
 * The works on the track, drawn on the map (inside a MapContainer): every stretch in the colour of its state with a
 * warning sign in its middle; a click shows the protocol. While a protocol is being written, a click on the map sets
 * an end of its stretch.
 */
export default function RoadworksLayer({ rw, padLeft = 400, works = true }) {
  const { t } = useTranslation();
  const map = useMap();
  useMapEvents({ click: (e) => { if (rw.picking) rw.pickAt(e.latlng); } });
  useEffect(() => {
    const el = map.getContainer();
    el.classList.toggle("rv-picking", !!rw.picking);
    return () => el.classList.remove("rv-picking");
  }, [map, rw.picking]);
  // the stretch picked in the list is brought into view, clear of the list itself
  useEffect(() => {
    const w = rw.selectedWork;
    if (!w || !rw.selected?.tick || w.path.length < 2) return;
    const narrow = map.getSize().x < 760;
    map.flyToBounds(L.latLngBounds(w.path), { paddingTopLeft: [narrow ? 30 : padLeft, 110], paddingBottomRight: [60, 90], maxZoom: 15, duration: 0.8 });
  }, [rw.selected?.tick]); // eslint-disable-line
  // the stretch just drawn for the protocol is shown whole
  useEffect(() => {
    if (!rw.draft.path || !rw.draft.changed) return;
    const narrow = map.getSize().x < 760;
    map.flyToBounds(L.latLngBounds(rw.draft.path), { paddingTopLeft: [narrow ? 30 : padLeft, 110], paddingBottomRight: [60, 90], maxZoom: 16, duration: 0.6 });
  }, [rw.draft.path]); // eslint-disable-line

  // an end typed in is brought into view (the whole stretch is, once both ends are known)
  const lone = !rw.draft.path && (rw.draft.end || rw.draft.start);
  useEffect(() => {
    if (lone && rw.draft.changed && !rw.picking) map.flyTo([lone.lat, lone.lng], Math.max(map.getZoom(), 14), { duration: 0.6 });
  }, [lone?.lat, lone?.lng]); // eslint-disable-line

  const editing = rw.writing; // while a protocol is written the others step back, and clicks belong to the picking
  return (
    <Pane name={PANE} className="rv-svg-pane" style={{ zIndex: 410 }}>
      {works && rw.onMap.filter((w) => w.path.length > 1 && w.id !== rw.form?.id).map((w) => {
        const on = rw.selected?.id === w.id;
        const color = STATUS_COLORS[w.status];
        const facts = <Popup maxWidth={320} minWidth={240}><WorkFacts w={w} t={t} /></Popup>;
        const click = { click: () => rw.select(w.id, false) };
        return (
          <Fragment key={`${w.id}-${editing ? "e" : "v"}`}>
            <Polyline renderer={RENDERER} positions={w.path} pathOptions={{ ...CASING, weight: on ? 13 : 9, opacity: editing ? 0.4 : 0.95 }} interactive={false} />
            <Polyline renderer={RENDERER} positions={w.path} interactive={!editing} eventHandlers={click}
              pathOptions={{ color, weight: on ? 8 : 5, opacity: editing ? 0.45 : 1, lineCap: "round", lineJoin: "round", dashArray: w.status === "planned" ? "10 9" : undefined }}>
              {facts}
            </Polyline>
            <Marker pane="markerPane" position={w.mid} icon={roadworkIcon(w.status, on)} interactive={!editing} opacity={editing ? 0.5 : 1} zIndexOffset={on ? 700 : 600} eventHandlers={click}>
              {facts}
            </Marker>
          </Fragment>
        );
      })}
      {rw.draft.path && <Polyline renderer={RENDERER} positions={rw.draft.path} pathOptions={{ ...CASING, weight: 11 }} interactive={false} />}
      {rw.draft.path && <Polyline renderer={RENDERER} positions={rw.draft.path} pathOptions={DRAFT} interactive={false} />}
      {rw.draft.start && <Marker pane="markerPane" position={[rw.draft.start.lat, rw.draft.start.lng]} icon={roadworkEndIcon("A")} interactive={false} zIndexOffset={800} />}
      {rw.draft.end && <Marker pane="markerPane" position={[rw.draft.end.lat, rw.draft.end.lng]} icon={roadworkEndIcon("B")} interactive={false} zIndexOffset={800} />}
    </Pane>
  );
}
