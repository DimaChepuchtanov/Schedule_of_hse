import { lessonParts } from "../model.js";
import Icon from "./Icon.jsx";

export default function LessonCard({ entry, onOpen, onDragStart, commented = false, overlapping = false }) {
  const { title, description, kind, label } = lessonParts(entry);
  const classes = ["sp-lesson", "sp-lesson--" + kind];
  const accessibleLabel = ["Подробнее: " + title, ...entry.groups];
  if (commented) {
    classes.push("sp-lesson--commented");
    accessibleLabel.push("есть комментарии");
  }
  if (overlapping) {
    classes.push("sp-lesson--overlap");
    accessibleLabel.push("наложение");
  }

  return (
    <button
      className={classes.join(" ")}
      onClick={() => onOpen(entry)}
      draggable={onDragStart ? true : undefined}
      onDragStart={onDragStart ? (event) => onDragStart(event, entry) : undefined}
      type="button"
      aria-label={accessibleLabel.join(", ")}
    >
      <span className="sp-lesson__top">
        <span className="sp-lesson__type">{label}</span>
        <Icon name="arrow" size={13} />
      </span>
      {(overlapping || commented) && (
        <span className="se-lesson-statuses">
          {overlapping && <span className="se-overlap-mark">Наложение</span>}
          {commented && <span className="se-comment-mark">Комментарий</span>}
        </span>
      )}
      <strong className="sp-lesson__title">{title}</strong>
      {description && <span className="sp-lesson__description">{description}</span>}
      <span className="sp-lesson__groups">
        <Icon name="users" size={13} />
        <span>{entry.groups.length ? entry.groups.join(", ") : entry.course}</span>
      </span>
    </button>
  );
}
