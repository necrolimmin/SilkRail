/**
 * The classification of the tracks (keys match backend roadworks.CLASSES). Every value has its colour on the map; the
 * three parameters are drawn so that they can be seen together on one track: the kind as a wide band, the
 * electrification as a thin line in its middle, the fence as dots along it.
 * A value with `hidden` is stored but not drawn ("no fence": an open area is not marked on the map).
 */
export const CLASS_PARAMS = [
  {
    key: "type",
    values: [
      { key: "double_el", color: "#e11d48" },
      { key: "double", color: "#2563eb" },
      { key: "single_el", color: "#f97316" },
      { key: "single", color: "#0891b2" },
      { key: "station", color: "#7c3aed" },
      { key: "border", color: "#111827", dash: "12 8" },
    ],
    style: (v) => ({ color: v.color, weight: 9, opacity: 0.7, lineCap: "butt", lineJoin: "round", dashArray: v.dash }),
  },
  {
    key: "electric",
    values: [
      { key: "yes", color: "#facc15" },
      { key: "no", color: "#64748b" },
    ],
    style: (v) => ({ color: v.color, weight: 3, opacity: 1, lineCap: "round", lineJoin: "round" }),
  },
  {
    key: "fence",
    values: [
      { key: "none", color: "#94a3b8", hidden: true },
      { key: "wire", color: "#16a34a" },
      { key: "metal", color: "#334155" },
    ],
    style: (v) => ({ color: v.color, weight: 5, opacity: 1, lineCap: "round", dashArray: "1 11" }),
  },
];
export const PARAM = Object.fromEntries(CLASS_PARAMS.map((p) => [p.key, p]));
export const valueOf = (param, value) => PARAM[param]?.values.find((v) => v.key === value);

/** what is shown: {type: {on, off: [values switched off]}, ...}; nothing until it is switched on on the dial */
export const DEFAULT_CLASS_VIEW = Object.fromEntries(CLASS_PARAMS.map((p) => [p.key, { on: false, off: [] }]));
export const CLASS_VIEW_KEY = "rv_track_classes_view";
