import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Check, Spline } from "lucide-react";
import { CLASS_PARAMS } from "./classes";
import { store } from "../../utils";

const POS_KEY = "rv_cls_dial_pos"; // where the dial was dragged: its centre as shares of the window (so it survives a resize)
const HALF = 26; // half the dial
const DRAG_PX = 5; // a press that moves less than this is a click
const clamp = (x, y) => [Math.min(Math.max(x, HALF + 6), window.innerWidth - HALF - 6), Math.min(Math.max(y, HALF + 84), window.innerHeight - HALF - 6)];

/**
 * The switches of the classification of the tracks: a round "dial" on the right of the map, in the look of the
 * tools turntable. It opens into a card where each parameter (its kind, the electrification, the fence) is switched
 * on and off, and each of its values too. The dial's ring lights up with the colours of what is shown.
 * It can be dragged anywhere on the map (a press that does not move is a click); the place is kept, a double click
 * puts it back.
 */
export default function ClassesDial({ rw }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [pos, setPos] = useState(() => store.get(POS_KEY, null)); // {fx, fy} | null (the place by default)
  const [dragging, setDragging] = useState(false);
  const drag = useRef(null);
  const [, redraw] = useState(0);
  useEffect(() => { // the window changes: the dial stays inside it
    const onResize = () => redraw((x) => x + 1);
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);
  const at = pos ? clamp(pos.fx * window.innerWidth, pos.fy * window.innerHeight) : null;
  const down = (e) => {
    if (e.button !== 0) return;
    const r = e.currentTarget.getBoundingClientRect();
    drag.current = { sx: e.clientX, sy: e.clientY, dx: e.clientX - (r.left + HALF), dy: e.clientY - (r.top + HALF), moved: false };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const move = (e) => {
    const d = drag.current;
    if (!d) return;
    if (!d.moved && Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < DRAG_PX) return;
    if (!d.moved) { d.moved = true; setDragging(true); }
    const [x, y] = clamp(e.clientX - d.dx, e.clientY - d.dy);
    setPos({ fx: x / window.innerWidth, fy: y / window.innerHeight });
  };
  const up = () => {
    const d = drag.current;
    drag.current = null;
    if (!d) return;
    if (d.moved) { setDragging(false); setPos((p) => { store.set(POS_KEY, p); return p; }); } else setOpen((o) => !o);
  };
  const reset = () => { setPos(null); store.set(POS_KEY, null); };
  // the card opens where there is room: to the right of a dial on the left half, downwards from one in the top half
  const toRight = at && at[0] < window.innerWidth / 2;
  const toBottom = at && at[1] < window.innerHeight / 2;
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  const set = (param, patch) => rw.setClassView((v) => ({ ...v, [param]: { ...v[param], ...patch } }));
  const on = CLASS_PARAMS.filter((p) => rw.classView[p.key]?.on);
  // the ring: one arc per parameter switched on, in the colour of its first value shown
  const colors = on.map((p) => (p.values.find((v) => !v.hidden && !rw.classView[p.key].off.includes(v.key)) || p.values[0]).color);
  const ring = colors.length
    ? `conic-gradient(${colors.map((c, i) => `${c} ${(i * 360) / colors.length + 4}deg ${((i + 1) * 360) / colors.length - 4}deg, transparent 0 ${((i + 1) * 360) / colors.length}deg`).join(",")})`
    : "none";
  return (
    <div className={`rv-cls-dial ${open ? "open" : ""} ${dragging ? "dragging" : ""} ${at ? "moved" : ""} ${toRight ? "to-right" : ""} ${toBottom ? "to-bottom" : ""}`}
      style={at ? { left: at[0] - HALF, top: at[1] - HALF, right: "auto", bottom: "auto" } : undefined}>
      {open && (
        <div className="rv-cls-card" role="dialog" aria-label={t("roadworks.cls.view")}>
          <div className="top"><b>{t("roadworks.cls.view")}</b><span>{t("roadworks.cls.viewHint")}</span></div>
          {CLASS_PARAMS.map((p) => {
            const view = rw.classView[p.key];
            return (
              <section key={p.key} className={view.on ? "on" : ""}>
                <button type="button" className="ph" aria-pressed={view.on} onClick={() => set(p.key, { on: !view.on })}>
                  <span>{t(`roadworks.cls.p.${p.key}`)}</span><i className="sw-toggle" />
                </button>
                <div className="vals">
                  {p.values.filter((v) => !v.hidden).map((v) => {
                    const shown = view.on && !view.off.includes(v.key);
                    return (
                      <button key={v.key} type="button" className={`val ${shown ? "on" : ""}`} disabled={!view.on} aria-pressed={shown}
                        onClick={() => set(p.key, { off: view.off.includes(v.key) ? view.off.filter((x) => x !== v.key) : [...view.off, v.key] })}>
                        <i className={`sw ${p.key}`} style={{ "--c": v.color }} />
                        <span>{t(`roadworks.cls.v.${p.key}.${v.key}`)}</span>
                        <em>{shown && <Check size={12} strokeWidth={3} />}</em>
                      </button>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}
      {/* (Enter / Space still open it: a keyboard "click" comes with no pointer press) */}
      <button type="button" className="hub" aria-expanded={open} title={`${t("roadworks.cls.view")} · ${t("roadworks.cls.dragHint")}`} aria-label={t("roadworks.cls.view")}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={() => { drag.current = null; setDragging(false); }}
        onClick={(e) => { if (e.detail === 0) setOpen((o) => !o); }} onDoubleClick={reset}>
        <i className="ring" style={{ background: ring }} />
        <Spline size={20} />
        {on.length > 0 && <b>{on.length}</b>}
      </button>
    </div>
  );
}
