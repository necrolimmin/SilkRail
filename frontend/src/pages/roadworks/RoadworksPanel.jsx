import { Button, DatePicker, Form, Input, Popconfirm, Select } from "antd";
import dayjs from "dayjs";
import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { ArrowLeft, ChevronDown, CircleCheck, Construction, Crosshair, MapPinned, Pencil, Plus, Spline, Trash2, X } from "lucide-react";
import { dateTime } from "../../utils";
import { kmLabel, lengthLabel } from "./useRoadworks";
import WorkFacts from "./WorkFacts";
import EndInput from "./EndInput";
import { CLASS_PARAMS, valueOf } from "./classes";

const TIME = "DD.MM.YYYY HH:mm";
const stretchText = (t, a, b) => `${kmLabel(t, a)} — ${kmLabel(t, b)}`;

/**
 * Yo'l xo'jaligi beside the map: the list of the works on the track (those going on and ahead, and the archive), and
 * the protocol a track worker writes. `onClose` is absent on the track worker's own page, where the list is the page.
 */
export default function RoadworksPanel({ rw, zoom, bbox, onClose }) {
  const { t } = useTranslation();
  return (
    <>
      {/* on a phone the list would cover the map: it steps aside while an end of the stretch is being clicked */}
      <aside className={`rv-rw-panel rv-card ${rw.picking ? "picking" : ""}`}>
        {rw.form ? <ProtocolForm rw={rw} t={t} zoom={zoom} /> : <WorkList rw={rw} t={t} onClose={onClose} />}
      </aside>
      <PickBanner rw={rw} t={t} />
    </>
  );
}

/**
 * The classification of the tracks beside the map: what was classified, and a new one. The track worker's and the
 * admins' only; it is opened from the profile menu (not from Yo'l xo'jaligi).
 */
export function ClassesPanel({ rw, zoom, bbox, onClose }) {
  const { t } = useTranslation();
  return (
    <>
      <aside className={`rv-rw-panel rv-card ${rw.picking ? "picking" : ""}`}>
        {rw.classForm ? <ClassForm rw={rw} t={t} zoom={zoom} /> : <>
          <header className="rv-rw-head">
            <span className="ic"><Spline size={19} /></span>
            <div><b>{t("roadworks.cls.newTitle")}</b><span>{t("roadworks.cls.recent")}</span></div>
            <button type="button" className="x" onClick={onClose} aria-label={t("common.close")} title={t("common.close")}><X size={16} /></button>
          </header>
          <ClassTab rw={rw} t={t} bbox={bbox} />
        </>}
      </aside>
      <PickBanner rw={rw} t={t} />
    </>
  );
}

/** "Click the start / the end on the map", over the map while an end of the stretch is being picked. */
function PickBanner({ rw, t }) {
  return rw.picking ? (
    <div className="rv-rw-banner rv-card" role="status">
      <Crosshair size={15} />
      <span>{t(rw.picking === "start" ? "roadworks.pickStart" : "roadworks.pickEnd")}</span>
      <a onClick={rw.stopPicking}>{t("common.cancel")}</a>
    </div>
  ) : null;
}

function WorkList({ rw, t, onClose }) {
  const list = rw.tab === "archive" ? rw.done : rw.current;
  const openRef = useRef(null);
  // a stretch clicked on the map opens its card: bring the card into view
  useEffect(() => { openRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }, [rw.selected?.id]);
  return (
    <>
      <header className="rv-rw-head">
        <span className="ic"><Construction size={19} /></span>
        <div><b>{t("roadworks.title")}</b><span>{t("roadworks.sub")}</span></div>
        {onClose && <button type="button" className="x" onClick={onClose} aria-label={t("common.close")} title={t("common.close")}><X size={16} /></button>}
      </header>
      <div className="rv-rw-tabs" role="tablist">
        {[["current", rw.current.length], ["archive", null]].map(([k, n]) => (
          <button key={k} type="button" role="tab" aria-selected={rw.tab === k} className={rw.tab === k ? "on" : ""} onClick={() => { rw.setTab(k); rw.select(null); }}>
            {t(`roadworks.tabs.${k}`)}{n != null && <em>{n}</em>}
          </button>
        ))}
      </div>
      {rw.canWrite && (
        <Button type="primary" icon={<Plus size={16} />} block onClick={() => rw.openForm(null)}>{t("roadworks.add")}</Button>
      )}
      <div className="rv-rw-list">
        {list.length === 0 && (rw.tab === "current" || rw.archiveLoaded) && (
          <p className="rv-rw-empty">{t(rw.tab === "archive" ? "roadworks.emptyArchive" : "roadworks.empty")}</p>
        )}
        {list.map((w) => {
          const on = rw.selected?.id === w.id;
          return (
            <article key={w.id} ref={on ? openRef : null} className={`rv-rw-item ${w.status} ${on ? "on" : ""}`}>
              <button type="button" className="row" aria-expanded={on} onClick={() => rw.select(on ? null : w.id)}>
                <i />
                <span className="txt">
                  <b>{w.reason}</b>
                  <span>{stretchText(t, w.kmFrom, w.kmTo)} · {lengthLabel(t, w.lengthM)}</span>
                  <span>{dateTime(w.startsAt)} → {dateTime(w.closedAt || w.endsAt)}</span>
                </span>
                <span className={`tag ${w.status}`}>{t(`roadworks.status.${w.status}`)}</span>
              </button>
              {on && (
                <div className="more">
                  <WorkFacts w={w} t={t} head={false} />
                  <div className="acts">
                    <Button size="small" icon={<MapPinned size={14} />} onClick={() => rw.select(w.id)}>{t("roadworks.show")}</Button>
                    {w.canEdit && <Button size="small" icon={<Pencil size={14} />} onClick={() => rw.openForm(w)}>{t("roadworks.edit")}</Button>}
                    {w.canEdit && w.status === "active" && (
                      <Popconfirm title={t("roadworks.finishConfirm")} onConfirm={() => rw.finish(w)}>
                        <Button size="small" icon={<CircleCheck size={14} />}>{t("roadworks.finish")}</Button>
                      </Popconfirm>
                    )}
                    {w.canEdit && (
                      <Popconfirm title={t("roadworks.deleteConfirm")} onConfirm={() => rw.remove(w)} okButtonProps={{ danger: true }}>
                        <Button size="small" danger icon={<Trash2 size={14} />} aria-label={t("common.delete")} />
                      </Popconfirm>
                    )}
                  </div>
                </div>
              )}
            </article>
          );
        })}
      </div>
    </>
  );
}

/** The classification for those who write it: a new one, and what was classified where the map looks now (or all of
 * it), newest first. What was saved together is one card: closed, it tells where from and where to; a click opens it,
 * shows the stretch on the map and its values (each can be deleted alone), and lets it be changed. */
function ClassTab({ rw, t, bbox }) {
  const [everywhere, setEverywhere] = useState(false);
  const [open, setOpen] = useState(null); // the key of the card open
  const toggle = (g) => {
    if (open === g.key) { setOpen(null); return; }
    setOpen(g.key);
    rw.focusClass(g.items);
  };
  const box = bbox ? bbox.split(",").map(Number) : null;
  const inSight = (g) => !box || g.items.some((c) => c.path.some(([la, ln]) => ln >= box[0] && ln <= box[2] && la >= box[1] && la <= box[3]));
  const list = everywhere ? rw.classGroups : rw.classGroups.filter(inSight);
  return (
    <div className="rv-rw-list">
      <Button type="primary" icon={<Plus size={16} />} block onClick={() => rw.openClassForm(null)}>{t("roadworks.cls.add")}</Button>
      <div className="rv-rw-tabs rv-cls-where" role="tablist">
        {[[false, t("roadworks.cls.inSight")], [true, t("roadworks.cls.everywhere")]].map(([k, label]) => (
          <button key={String(k)} type="button" role="tab" aria-selected={everywhere === k} className={everywhere === k ? "on" : ""} onClick={() => setEverywhere(k)}>
            {label}{k === everywhere && <em>{list.length}</em>}
          </button>
        ))}
      </div>
      {list.length === 0 && <p className="rv-rw-empty">{t(everywhere ? "roadworks.cls.none" : "roadworks.cls.noneInSight")}</p>}
      {list.slice(0, 100).map((g) => {
        const on = open === g.key;
        return (
        <article key={g.key} className={`rv-cls-card-item ${on ? "open" : ""}`}>
          <button type="button" className="row" aria-expanded={on} onClick={() => toggle(g)}>
            <span className="txt">
              <b>{kmLabel(t, g.kmFrom)} — {kmLabel(t, g.kmTo)}</b>
              <span>{lengthLabel(t, g.lengthM)}</span>
            </span>
            {/* what it is classified by, at a glance: one swatch per value */}
            <span className="sws" aria-hidden>
              {g.items.map((c) => <i key={c.id} className={`sw ${c.param}`} style={{ "--c": valueOf(c.param, c.value)?.color }} />)}
            </span>
            <ChevronDown size={16} className="chev" />
          </button>
          {on && <>
          <p className="who">{g.author} · {dateTime(g.createdAt)}</p>
          <div className="chips">
            {g.items.map((c) => {
              const v = valueOf(c.param, c.value);
              return (
                <span key={c.id} className="chip" title={t(`roadworks.cls.p.${c.param}`)}>
                  <i className={`sw ${c.param}`} style={{ "--c": v?.color }} />
                  <span>{t(`roadworks.cls.v.${c.param}.${c.value}`)}</span>
                  {c.canEdit && (
                    <Popconfirm title={t("roadworks.cls.deleteConfirm")} onConfirm={() => rw.removeClass(c)} okButtonProps={{ danger: true }}>
                      <button type="button" aria-label={t("common.delete")} title={t("common.delete")}><X size={12} /></button>
                    </Popconfirm>
                  )}
                </span>
              );
            })}
          </div>
          <div className="acts">
            <Button size="small" icon={<MapPinned size={14} />} onClick={() => rw.focusClass(g.items)} aria-label={t("roadworks.show")} title={t("roadworks.show")} />
            {g.items.every((c) => c.canEdit) && <>
              <Button size="small" icon={<Pencil size={14} />} onClick={() => rw.openClassForm(g)}>{t("roadworks.edit")}</Button>
              <Popconfirm title={t("roadworks.cls.deleteAllConfirm")} onConfirm={() => rw.removeClass(g.items)} okButtonProps={{ danger: true }}>
                <Button size="small" danger icon={<Trash2 size={14} />}>{t("roadworks.cls.deleteAll")}</Button>
              </Popconfirm>
            </>}
          </div>
          </>}
        </article>
        );
      })}
    </div>
  );
}

/** The ends of the stretch, picked by two clicks on the map (shared by the protocol and the classification). */
function StretchPicker({ rw, t, zoom }) {
  const { draft } = rw;
  return (
    <div className={`rv-rw-stretch ${rw.picking ? "picking" : ""}`}>
      {[["start", "A"], ["end", "B"]].map(([k, letter]) => (
        <div key={k} className={`end ${rw.picking === k ? "now" : ""}`}>
          <i>{letter}</i>
          <span>{t(`roadworks.${k === "start" ? "from" : "to"}`)}</span>
          {/* typed in, or clicked on the map (then it shows what the click took) */}
          <div className="in">
            <EndInput t={t} value={draft[k]} other={draft[k === "start" ? "end" : "start"]} onPick={(p) => rw.setEnd(k, p)}
              placeholder={rw.picking === k ? t("roadworks.clickMap") : t("roadworks.typePh")} />
          </div>
        </div>
      ))}
      <p className="hint typed">{t("roadworks.typeHint")}</p>
      {draft.path && <div className="len">{t("roadworks.length")}: <b>{lengthLabel(t, draft.lengthM)}</b></div>}
      <Button icon={<Crosshair size={15} />} block onClick={rw.picking ? rw.stopPicking : rw.startPicking} loading={rw.busy && !!rw.picking}>
        {rw.picking ? t("common.cancel") : t(draft.start ? "roadworks.repick" : "roadworks.pickBtn")}
      </Button>
      {zoom < 13 && <p className="hint">{t("roadworks.zoomHint")}</p>}
    </div>
  );
}

function ClassForm({ rw, t, zoom }) {
  const group = rw.classForm?.group;
  const initial = group ? Object.fromEntries(group.items.map((c) => [c.param, c.value])) : {};
  return (
    <>
      <header className="rv-rw-head">
        <button type="button" className="x" onClick={rw.closeClassForm} aria-label={t("common.cancel")} title={t("common.cancel")}><ArrowLeft size={16} /></button>
        <div><b>{t(group ? "roadworks.cls.editTitle" : "roadworks.cls.newTitle")}</b><span>{t("roadworks.cls.formHint")}</span></div>
      </header>
      <Form key={group?.key || "new"} layout="vertical" className="rv-rw-form" requiredMark={false} initialValues={initial} onFinish={rw.saveClass}>
        <div className="step"><em>1</em>{t("roadworks.cls.stretch")}</div>
        <StretchPicker rw={rw} t={t} zoom={zoom} />
        <div className="step" style={{ marginTop: 14 }}><em>2</em>{t("roadworks.cls.params")}</div>
        <p className="rv-cls-note">{t("roadworks.cls.paramsHint")}</p>
        {CLASS_PARAMS.map((p) => (
          <Form.Item key={p.key} name={p.key} label={t(`roadworks.cls.p.${p.key}`)}>
            <Select allowClear placeholder={t("roadworks.cls.keep")} popupMatchSelectWidth={false}
              options={p.values.map((v) => ({
                value: v.key,
                label: <span className="rv-cls-val"><i className={`sw ${p.key}`} style={{ "--c": v.color }} />{t(`roadworks.cls.v.${p.key}.${v.key}`)}</span>,
              }))} />
          </Form.Item>
        ))}
        <div className="foot">
          <Button onClick={rw.closeClassForm}>{t("common.cancel")}</Button>
          <Button type="primary" htmlType="submit" loading={rw.busy && !rw.picking}>{t("common.save")}</Button>
        </div>
      </Form>
    </>
  );
}

function ProtocolForm({ rw, t, zoom }) {
  const [form] = Form.useForm();
  const startsAt = Form.useWatch("startsAt", form);
  const initial = rw.form.id
    ? { startsAt: dayjs(rw.form.startsAt), endsAt: dayjs(rw.form.endsAt), reason: rw.form.reason, note: rw.form.note }
    : { startsAt: dayjs().second(0).millisecond(0) };
  return (
    <>
      <header className="rv-rw-head">
        <button type="button" className="x" onClick={rw.closeForm} aria-label={t("common.cancel")} title={t("common.cancel")}><ArrowLeft size={16} /></button>
        <div><b>{t(rw.form.id ? "roadworks.editTitle" : "roadworks.newTitle")}</b><span>{t("roadworks.formHint")}</span></div>
      </header>
      {/* Enter in a date field confirms the date; it must not send the protocol half-written */}
      <Form form={form} layout="vertical" className="rv-rw-form" requiredMark={false} initialValues={initial} onFinish={rw.save}
        onKeyDown={(e) => { if (e.key === "Enter" && e.target.tagName === "INPUT") e.preventDefault(); }}>
        <div className="step"><em>1</em>{t("roadworks.time")}</div>
        <div className="two">
          <Form.Item name="startsAt" label={t("roadworks.start")} rules={[{ required: true, message: t("roadworks.required") }]}>
            <DatePicker showTime={{ format: "HH:mm" }} format={TIME} style={{ width: "100%" }} allowClear={false} />
          </Form.Item>
          <Form.Item name="endsAt" label={t("roadworks.end")} dependencies={["startsAt"]}
            rules={[{ required: true, message: t("roadworks.required") },
              { validator: (_, v) => (!v || !startsAt || v.isAfter(startsAt) ? Promise.resolve() : Promise.reject(new Error(t("roadworks.endAfter")))) }]}>
            <DatePicker showTime={{ format: "HH:mm" }} format={TIME} style={{ width: "100%" }}
              disabledDate={(d) => !!startsAt && d.isBefore(startsAt, "day")} />
          </Form.Item>
        </div>
        <div className="step"><em>2</em>{t("roadworks.reason")}</div>
        <Form.Item name="reason" rules={[{ required: true, whitespace: true, message: t("roadworks.required") }]}>
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 5 }} maxLength={500} placeholder={t("roadworks.reasonPh")} />
        </Form.Item>
        <Form.Item name="note" label={t("roadworks.note")}>
          <Input.TextArea autoSize={{ minRows: 2, maxRows: 5 }} maxLength={2000} placeholder={t("roadworks.notePh")} />
        </Form.Item>
        <div className="step"><em>3</em>{t("roadworks.stretch")}</div>
        <StretchPicker rw={rw} t={t} zoom={zoom} />
        <div className="foot">
          <Button onClick={rw.closeForm}>{t("common.cancel")}</Button>
          <Button type="primary" htmlType="submit" loading={rw.busy && !rw.picking}>{t("common.save")}</Button>
        </div>
      </Form>
    </>
  );
}
