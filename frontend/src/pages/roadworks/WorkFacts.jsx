import { dateTime } from "../../utils";
import { kmLabel, lengthLabel } from "./useRoadworks";

/** What a protocol says, as rows: shown in the popup of a stretch on the map and in the open card of the list. */
export default function WorkFacts({ w, t, head = true }) {
  const rows = [
    [t("roadworks.stretch"), `${kmLabel(t, w.kmFrom)} — ${kmLabel(t, w.kmTo)} · ${lengthLabel(t, w.lengthM)}`],
    [t("roadworks.start"), dateTime(w.startsAt)],
    [t("roadworks.end"), dateTime(w.endsAt)],
    ...(w.closedAt ? [[t("roadworks.closedEarly"), dateTime(w.closedAt)]] : []),
    ...(w.note ? [[t("roadworks.note"), w.note]] : []),
    [t("roadworks.author"), w.author || "—"],
    [t("roadworks.created"), dateTime(w.createdAt)],
    ...(w.updatedAt && !w.closedAt ? [[t("roadworks.updated"), dateTime(w.updatedAt)]] : []),
  ];
  return (
    <div className="rv-rw-facts">
      {head && (
        <div className="hd">
          <i className={w.status} />
          <b>{w.reason}</b>
          <span className={`tag ${w.status}`}>{t(`roadworks.status.${w.status}`)}</span>
        </div>
      )}
      <dl>
        {rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}
      </dl>
    </div>
  );
}
