import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { ChevronRight } from "lucide-react";

/**
 * The left bar of the main window: the other parts of the project (Yo'l xo'jaligi is the first of them). Like the
 * header and the dock it is tucked away until its arrow is pressed. Picking a part folds the bar: the part opens in
 * its place.
 * items: [{ key, Icon, label, hint?, count?, live? }]
 */
export default function SideBar({ items, onPick }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    const onKey = (e) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);
  return (
    <div className={`rv-side ${open ? "open" : ""}`}>
      <nav className="rv-side-body" aria-label={t("nav.sections")} aria-hidden={!open} inert={!open}>
        <div className="hd">{t("nav.sections")}</div>
        {items.map(({ key, Icon, label, hint, count }) => (
          <button key={key} type="button" className="rv-side-btn" onClick={() => { setOpen(false); onPick(key); }}>
            <span className="ic"><Icon size={18} /></span>
            <span className="lbl"><b>{label}</b>{hint && <span>{hint}</span>}</span>
            {count > 0 && <em>{count}</em>}
          </button>
        ))}
      </nav>
      <button type="button" className="rv-side-tab" onClick={() => setOpen((o) => !o)} aria-expanded={open}
        aria-label={open ? t("common.close") : t("nav.sections")} title={open ? t("common.close") : t("nav.sections")}>
        <ChevronRight size={18} />
        {!open && items.some((x) => x.live) && <i className="live" />}
      </button>
    </div>
  );
}
