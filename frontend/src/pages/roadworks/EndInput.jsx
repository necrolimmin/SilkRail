import { AutoComplete } from "antd";
import { useEffect, useRef, useState } from "react";
import { get } from "../../api";
import { kmLabel } from "./useRoadworks";

/**
 * An end of a stretch typed in: "3430", "3430 ПК3", "3430+250" or a station's name. The same km stands on several
 * lines, so every place found is offered, told by the station near it and its MTU; for the second end the places
 * nearest to the first one come first.
 */
export default function EndInput({ t, value, other, onPick, placeholder }) {
  const [text, setText] = useState("");
  const [opts, setOpts] = useState([]);
  const [loading, setLoading] = useState(false);
  const timer = useRef(null);
  const seq = useRef(0);
  useEffect(() => () => clearTimeout(timer.current), []);
  // what is picked shows as the km of the mark (also when it was clicked on the map)
  useEffect(() => { setText(value ? kmLabel(t, value.km) : ""); }, [value?.lat, value?.lng, value?.km]); // eslint-disable-line

  const search = (q) => {
    clearTimeout(timer.current);
    if (q.trim().length < 1) { setOpts([]); return; }
    timer.current = setTimeout(async () => {
      const n = ++seq.current;
      setLoading(true);
      try {
        const r = await get("/api/roadworks/find", { q, ...(other ? { lat: other.lat, lng: other.lng } : {}) });
        if (n !== seq.current) return;
        setOpts(r.length ? r.map((p, i) => ({
          value: String(i), p,
          label: (
            <div className="rv-end-opt">
              <b>{kmLabel(t, p.km)}{p.station ? ` · ${p.station}` : ""}</b>
              <span>{[!p.station && p.near && t("roadworks.near", { name: p.near }), p.mtu && `${p.mtu} MTU`].filter(Boolean).join(" · ")}</span>
            </div>
          ),
        })) : [{ value: "none", disabled: true, label: <span className="rv-muted">{t("roadworks.findNone")}</span> }]);
      } catch { if (n === seq.current) setOpts([]); } finally { if (n === seq.current) setLoading(false); }
    }, 300);
  };

  return (
    <AutoComplete value={text} options={opts} style={{ width: "100%" }} popupMatchSelectWidth={300} placeholder={placeholder}
      onChange={setText} onSearch={search} notFoundContent={loading ? "…" : null}
      onSelect={(_, o) => { if (o.p) { onPick(o.p); setOpts([]); } }}
      onBlur={() => setText(value ? kmLabel(t, value.km) : "")} />
  );
}
