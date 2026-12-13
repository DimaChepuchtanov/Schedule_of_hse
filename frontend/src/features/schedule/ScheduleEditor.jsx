import { useEffect, useRef, useState } from "react";
import { Link, Navigate, useNavigate } from "react-router";
import { scheduleEditorApi } from "./api.js";
import { filterEntries, formatDate, formatWeek, groupsForCourse, moduleLabel } from "./model.js";
import Timetable from "./components/Timetable.jsx";
import "./schedule.css";
import "./scheduleEditor.css";

const statusLabels = {
  draft: "Черновик",
  published: "Опубликовано",
  withdrawn: "Снято с публикации",
};

const commentTime = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short",
  timeStyle: "short",
  timeZone: "Asia/Yekaterinburg",
});

export default function ScheduleEditor({ uuid }) {
  const navigate = useNavigate();
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [pending, setPending] = useState(false);
  const submitting = useRef(false);
  const [filters, setFilters] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [target, setTarget] = useState(null);
  const [commentText, setCommentText] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    setError(null);
    scheduleEditorApi.detail(uuid, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure);
      });
    return () => controller.abort();
  }, [uuid, attempt]);

  async function run(action, onSuccess) {
    if (submitting.current) return;
    submitting.current = true;
    setPending(true);
    setError(null);
    setNotice("");
    try {
      onSuccess(await action());
    } catch (failure) {
      setError(failure);
    } finally {
      submitting.current = false;
      setPending(false);
    }
  }

  function openLesson(entry) {
    setSelectedId(entry.id);
    setTarget({ date: entry.date, period: entry.period });
    setCommentText("");
  }

  function move(id, date, period) {
    if (!data.permissions.can_move) return;
    run(() => scheduleEditorApi.move(uuid, id, { date, period, checksum: data.version.checksum }),
      ({ version, overlap_lesson_ids }) => {
        setData((current) => ({
          ...current,
          version,
          overlap_lesson_ids,
          schedule: {
            ...current.schedule,
            entries: current.schedule.entries.map((entry) => (
              entry.id === id ? { ...entry, date, period } : entry
            )),
          },
        }));
        if (selectedId === id) setTarget({ date, period });
        setNotice("Перенос сохранён в черновике.");
      });
  }

  function comment(event) {
    event.preventDefault();
    const text = commentText.trim();
    if (!text || !data.permissions.can_comment) return;
    run(() => scheduleEditorApi.comment(uuid, selectedId, text), ({ comment: saved }) => {
      setData((current) => ({ ...current, comments: [...current.comments, saved] }));
      setCommentText("");
      setNotice("Комментарий сохранён.");
    });
  }

  function publish() {
    run(() => scheduleEditorApi.publish(uuid, data.version.checksum), ({ version }) => {
      setData((current) => ({
        ...current,
        version,
        permissions: { can_open_draft: true, can_move: false, can_comment: false, can_publish: false },
      }));
      setNotice("Исправления опубликованы.");
    });
  }

  if (error?.status === 401) return <Navigate to="/auth/" replace />;
  const permissions = data?.permissions;
  const base = data?.version.kind === "BASE";
  const course = filters?.course ?? data?.schedule.courses[0]?.name ?? "";
  const groups = data ? groupsForCourse(data.schedule, course) : [];
  const group = filters?.group ?? groups[0] ?? "";
  const entries = data ? filterEntries(data.schedule, { course, group }) : [];
  const overlappingLessons = new Set([
    ...(data?.overlap_lesson_ids ?? []),
    ...(error?.overlapLessonIds ?? []),
  ]);
  const filtersHideOverlap = entries.filter((entry) => overlappingLessons.has(entry.id)).length < overlappingLessons.size;
  const selected = data?.schedule.entries.find((entry) => entry.id === selectedId);
  const comments = data?.comments.filter((item) => item.lesson_uuid === selectedId);

  return (
    <main className="schedule-page schedule-editor">
      <div className="sp-shell">
        <header className="se-header">
          <div>
            <Link to="/menu/?section=history">← История расписаний</Link>
            <h1>Расписание{data && ` · версия ${data.version.revision}`}</h1>
            {data && (
              <p>
                {data.version.module_id ? moduleLabel(data.version) : "Без модуля"}
                {" · "}{base ? "Базовая неделя" : formatWeek(data.version.week_start)}
                {" · "}{statusLabels[data.version.status]}
              </p>
            )}
          </div>
          <div className="se-actions">
            {data?.draft_version_id ? (
              <Link
                className="sp-button sp-button--primary"
                to={"/schedule-edit/" + data.draft_version_id + "/"}
              >
                {permissions.can_open_draft ? "Открыть черновик правок" : "Открыть черновик для комментариев"}
              </Link>
            ) : permissions?.can_open_draft && (
              <button
                type="button" className="sp-button sp-button--primary" disabled={pending}
                onClick={() => run(() => scheduleEditorApi.draft(uuid), ({ version }) => {
                  navigate("/schedule-edit/" + version.uuid + "/");
                })}
              >
                Открыть черновик правок
              </button>
            )}
            {permissions?.can_publish && (
              <button type="button" className="sp-button sp-button--primary" onClick={publish} disabled={pending}>
                Опубликовать исправления
              </button>
            )}
          </div>
        </header>
        {notice && <p role="status" className="se-notice">{notice}</p>}
        {error && (
          <div role="alert" className="se-error">
            <p>{error.message}</p>
            {error.conflicts?.length > 0 && (
              <ul>{error.conflicts.map((conflict) => <li key={conflict}>{conflict}</li>)}</ul>
            )}
            <button type="button" className="sp-button" onClick={() => setAttempt((value) => value + 1)}>
              Обновить расписание
            </button>
          </div>
        )}
        {!data && !error && <p role="status">Загружаем расписание…</p>}
        {data && (
          <>
            {permissions.can_comment && !selected && (
              <p className="se-notice">Нажмите на занятие, чтобы оставить комментарий.</p>
            )}
            {data.version.status === "published" && !data.draft_version_id && (
              <p className="se-notice">
                {permissions.can_open_draft
                  ? "Откройте черновик правок, чтобы комментировать занятия."
                  : "Комментарии к занятиям станут доступны, когда администратор откроет черновик правок."}
              </p>
            )}
            {permissions.can_move && data.incomplete_entries > 0 && (
              <p className="se-notice">
                В исходном файле у {data.incomplete_entries} занятий не определён преподаватель
                или аудитория. Для них проверьте занятость вручную.
              </p>
            )}
            <div className="se-filters">
              <label className="sp-field">
                <span>Курс</span>
                <select value={course} onChange={(event) => setFilters({ course: event.target.value, group: "" })}>
                  <option value="">Все курсы</option>
                  {data.schedule.courses.map((item) => <option key={item.name}>{item.name}</option>)}
                </select>
              </label>
              <label className="sp-field">
                <span>Группа</span>
                <select value={group} onChange={(event) => setFilters({ course, group: event.target.value })}>
                  <option value="">Все группы</option>
                  {groups.map((item) => <option key={item}>{item}</option>)}
                </select>
              </label>
              {filtersHideOverlap && (
                <button type="button" className="sp-button" onClick={() => setFilters({ course: "", group: "" })}>
                  Показать все группы
                </button>
              )}
            </div>
            <div className={selected ? "se-workspace se-workspace--with-lesson" : "se-workspace"}>
              <Timetable
                data={data.schedule}
                entries={entries}
                mode="week"
                base={base}
                onOpen={openLesson}
                onMove={permissions.can_move && !pending ? move : undefined}
                commentedLessons={new Set(data.comments.map((item) => item.lesson_uuid))}
                overlappingLessons={overlappingLessons}
              />
              {selected && (
                <aside className="se-lesson" aria-label="Занятие и комментарии">
                  <div className="se-lesson__heading">
                    <h2>Занятие</h2>
                    <button type="button" className="sp-button" onClick={() => setSelectedId(null)}>
                      Закрыть
                    </button>
                  </div>
                  <p className="se-lesson__raw">{selected.raw}</p>
                  {permissions.can_move && (
                    <form className="se-move" onSubmit={(event) => {
                      event.preventDefault();
                      move(selected.id, target.date, target.period);
                    }}>
                      <label className="sp-field">
                        <span>День</span>
                        <select value={target.date} onChange={(event) => setTarget({ ...target, date: event.target.value })}>
                          {data.schedule.days.map((item) => (
                            <option key={item.date} value={item.date}>
                              {base ? item.name : item.name + ", " + formatDate(item.date)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label className="sp-field">
                        <span>Пара</span>
                        <select value={target.period} onChange={(event) => setTarget({ ...target, period: Number(event.target.value) })}>
                          {data.schedule.times.map((item) => <option key={item.period}>{item.period}</option>)}
                        </select>
                      </label>
                      <button
                        type="submit" className="sp-button"
                        disabled={pending || (selected.date === target.date && selected.period === target.period)}
                      >
                        Перенести
                      </button>
                    </form>
                  )}
                  <h3>Комментарии</h3>
                  {comments.length === 0 && <p>Комментариев пока нет.</p>}
                  <ul className="se-comments">
                    {comments.map((item) => (
                      <li key={item.id}>
                        <strong>{item.author}</strong>
                        <time dateTime={item.created_at}>{commentTime.format(new Date(item.created_at))}</time>
                        <p>{item.text}</p>
                      </li>
                    ))}
                  </ul>
                  {permissions.can_comment && (
                    <form className="se-comment-form" onSubmit={comment}>
                      <label htmlFor="editor-comment">Комментарий к занятию</label>
                      <textarea
                        key={selected.id} autoFocus={!permissions.can_move}
                        id="editor-comment" value={commentText} maxLength={2000} rows={3} disabled={pending}
                        onChange={(event) => setCommentText(event.target.value)}
                      />
                      <button type="submit" className="sp-button" disabled={pending || !commentText.trim()}>
                        Добавить комментарий
                      </button>
                    </form>
                  )}
                </aside>
              )}
            </div>
          </>
        )}
      </div>
    </main>
  );
}
