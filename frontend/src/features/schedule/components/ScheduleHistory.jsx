import { useEffect, useState } from "react";
import { Link } from "react-router";
import { loadScheduleHistory } from "../api.js";
import "./scheduleHistory.css";

const kindLabels = {
  BASE: "Базовое",
  WEEKLY: "Недельное",
};

const statusLabels = {
  draft: "Черновик",
  published: "Опубликовано",
  withdrawn: "Снято с публикации",
};

const createdAtFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short",
  timeStyle: "short",
  timeZone: "Asia/Yekaterinburg",
});

const weekStartFormat = new Intl.DateTimeFormat("ru-RU", {
  dateStyle: "short",
  timeZone: "Asia/Yekaterinburg",
});

function moduleLabel({ module_number: number, academic_year: year }) {
  if (number == null || year == null) return "Без модуля";
  return `Модуль ${number} · ${year}/${year + 1}`;
}

export default function ScheduleHistory({ compact = false, canEdit = false }) {
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  const pageSize = compact ? 3 : 20;

  useEffect(() => {
    const controller = new AbortController();
    setData(null);
    setError(null);
    loadScheduleHistory({ page, pageSize, kind, status }, { signal: controller.signal })
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure);
      });
    return () => controller.abort();
  }, [page, pageSize, kind, status, attempt]);

  return (
    <section className={compact ? "schedule-history schedule-history--compact" : "schedule-history"}>
      {compact ? (
        <div className="schedule-history__bar">
          <h2>Последние версии расписания</h2>
          <Link to="/menu/?section=history">Вся история</Link>
        </div>
      ) : (
        <div className="schedule-history__filters">
          <label>
            Тип
            <select value={kind} onChange={(event) => {
              setKind(event.target.value);
              setPage(1);
            }}>
              <option value="">Все типы</option>
              {Object.entries(kindLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
          <label>
            Статус
            <select value={status} onChange={(event) => {
              setStatus(event.target.value);
              setPage(1);
            }}>
              <option value="">Все статусы</option>
              {Object.entries(statusLabels).map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
        </div>
      )}

      {error && (
        <div role="alert">
          <p>{error.message}</p>
          {error.status === 401
            ? <Link to="/auth/">Войти</Link>
            : <button type="button" onClick={() => setAttempt((value) => value + 1)}>Повторить</button>}
        </div>
      )}
      {!data && !error && <p role="status">Загрузка истории…</p>}
      {data?.results.length === 0 && (
        <p>{kind || status ? "По выбранным фильтрам версий нет." : "Сохранённых версий пока нет."}</p>
      )}
      {data?.results.length > 0 && (
        <div className="schedule-history__table">
          <table aria-label="Версии расписания">
            <thead>
              <tr>
                <th scope="col">Период</th>
                <th scope="col">Тип</th>
                <th scope="col">Версия</th>
                <th scope="col">Статус</th>
                <th scope="col">Создано</th>
                <th scope="col">Действие</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map((version) => (
                <tr key={version.uuid}>
                  <td>
                    {moduleLabel(version)}
                    {version.week_start && (
                      <small>Неделя с {weekStartFormat.format(new Date(version.week_start))}</small>
                    )}
                  </td>
                  <td>{kindLabels[version.kind]}</td>
                  <td>{version.revision}</td>
                  <td>{statusLabels[version.status]}</td>
                  <td>
                    <time dateTime={version.created_at}>
                      {createdAtFormat.format(new Date(version.created_at))}
                    </time>
                  </td>
                  <td>
                    <Link to={"/schedule-edit/" + version.uuid + "/"}>
                      {canEdit && version.module_id && version.status !== "withdrawn"
                        ? "Редактировать"
                        : version.status === "draft" ? "Комментировать" : "Открыть"}
                    </Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {!compact && data?.pages > 1 && (
        <nav className="schedule-history__bar" aria-label="Страницы истории">
          <button type="button" disabled={data.page <= 1} onClick={() => setPage(data.page - 1)}>
            Назад
          </button>
          <span>Страница {data.page} из {data.pages}</span>
          <button type="button" disabled={data.page >= data.pages} onClick={() => setPage(data.page + 1)}>
            Вперёд
          </button>
        </nav>
      )}
    </section>
  );
}
