import { useEffect, useState } from "react";
import { Link } from "react-router";
import { ArrowRight, CalendarDays, Check, ChevronDown, CircleAlert, FileText, Upload } from "lucide-react";
import "./generation.css";
import { useGenerationNotifications } from "./GenerationNotifications.jsx";

const HISTORY_URL = "/menu/?section=history";
const weekFormat = new Intl.DateTimeFormat("ru-RU", {
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});
const countFormat = new Intl.PluralRules("ru-RU");

function countLabel(count, one, few, many) {
  const nouns = { one, few, many };
  return `${count} ${nouns[countFormat.select(count)] ?? many}`;
}

function weekLabel(value) {
  const start = new Date(value + "T00:00:00Z");
  const end = new Date(start);
  end.setUTCDate(end.getUTCDate() + 6);
  return weekFormat.formatRange(start, end);
}

async function readJson(response, fallback) {
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || typeof data !== "object") {
    const error = new Error(data?.detail || fallback);
    error.baseScheduleStatus = data?.base_schedule_status;
    throw error;
  }
  return data;
}

async function postGeneration(path, body, fallback) {
  const csrf = await fetch("/api/csrf/", { credentials: "same-origin", cache: "no-store" });
  const { csrfToken } = await readJson(csrf, "Не удалось подготовить запрос.");
  if (!csrfToken) throw new Error("Не удалось подготовить запрос.");

  const response = await fetch(`/api/generation/${path}/`, {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": csrfToken, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return readJson(response, fallback);
}

export default function GenerationSection() {
  const trackGeneration = useGenerationNotifications();
  const [settings, setSettings] = useState(null);
  const [kind, setKind] = useState("BASE");
  const [week, setWeek] = useState("");
  const [model, setModel] = useState("");
  const [pending, setPending] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/generation/settings/", {
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
    })
      .then((response) => readJson(response, "Не удалось загрузить параметры генерации."))
      .then((data) => {
        if (controller.signal.aborted) return;
        const selected = data.models.find((item) => item.key === data.model && item.available);
        setSettings(data);
        setKind(data.base_schedule_status === "published" ? "WEEKLY" : "BASE");
        setWeek(data.period?.weeks[0] || "");
        setModel(selected?.key || data.models.find((item) => item.available)?.key || "");
      })
      .catch((failure) => {
        if (!controller.signal.aborted) setError(failure.message);
      });
    return () => controller.abort();
  }, [attempt]);

  async function saveModel(next) {
    setPending("model");
    setError("");
    try {
      const data = await postGeneration("settings/update", { model: next }, "Не удалось сохранить модель.");
      setModel(data.model);
      setSettings((current) => ({ ...current, models: data.models }));
    } catch (failure) {
      setError(failure.message);
    } finally {
      setPending("");
    }
  }

  if (!settings) {
    return error ? (
      <div role="alert" className="generation-notice generation-notice--error">
        <p>{error}</p>
        <button type="button" className="generation-action" onClick={() => {
          setError("");
          setAttempt((value) => value + 1);
        }}>Повторить</button>
      </div>
    ) : <p role="status">Проверяем исходные данные…</p>;
  }

  const { period, base_schedule_status: baseStatus, import: snapshot } = settings;
  const { groups, study_plan: studyPlan, workload } = snapshot;
  const inputs = [
    {
      label: "Группы и учебный план",
      details: `${countLabel(groups, "группа", "группы", "групп")}, ${countLabel(studyPlan, "строка", "строки", "строк")} плана`,
      ready: groups > 0 && studyPlan > 0,
    },
    {
      label: "Нагрузка преподавателей",
      details: `${countLabel(workload, "строка", "строки", "строк")} нагрузки`,
      ready: workload > 0,
    },
  ];
  const hasInputs = inputs.every(({ ready }) => ready);
  const weeklyAvailable = baseStatus === "published";
  const weekly = kind === "WEEKLY";
  const canRun = hasInputs && Boolean(period) && Boolean(model) && !pending
    && (!weekly || (weeklyAvailable && Boolean(week)));

  async function run(event) {
    event.preventDefault();
    if (!canRun) return;
    setPending("run");
    setError("");
    setMessage("");
    try {
      const data = await postGeneration("run", {
        kind,
        model,
        module_number: period.module_number,
        academic_year: period.academic_year,
        ...(weekly && { week_start: week }),
      }, "Не удалось запустить генерацию.");
      trackGeneration(data.task_id, data.notification_ticket);
      setMessage(data.message);
    } catch (failure) {
      if (failure.baseScheduleStatus) {
        setSettings((current) => ({ ...current, base_schedule_status: failure.baseScheduleStatus }));
        setKind("BASE");
      }
      setError(failure.message);
    } finally {
      setPending("");
    }
  }

  return (
    <div className="generation">
      <div className="generation-grid">
        <section className="generation-card generation-sources" aria-labelledby="generation-inputs">
          <div className="generation-card-head">
            <h2 id="generation-inputs">Исходные данные</h2>
            <span className={hasInputs ? "generation-ready" : "generation-warning"}>
              {hasInputs ? <Check size={16} aria-hidden="true" /> : <CircleAlert size={16} aria-hidden="true" />}
              {hasInputs ? "Данные загружены" : "Требуется импорт"}
            </span>
          </div>
          <ul className="generation-inputs">
            {inputs.map(({ label, details, ready }) => {
              const StatusIcon = ready ? Check : CircleAlert;
              return (
                <li key={label}>
                  <span className="generation-source-icon"><FileText size={17} aria-hidden="true" /></span>
                  <span className="generation-source-description"><strong>{label}</strong><small>{details}</small></span>
                  <span className={ready ? "generation-ready" : "generation-warning"}
                    role="img" aria-label={ready ? "Загружено" : "Ожидает загрузки"}>
                    <StatusIcon size={17} aria-hidden="true" />
                  </span>
                </li>
              );
            })}
          </ul>
          <Link className="generation-action" to="/data-import/?from=generation">
            <Upload size={18} aria-hidden="true" />{hasInputs ? "Обновить данные" : "Загрузить данные"}
          </Link>
        </section>

        <form className="generation-card generation-settings" onSubmit={run} aria-labelledby="generation-options">
          <h2 id="generation-options">Параметры расчёта</h2>
          {period ? (
            <p className="generation-period">
              <CalendarDays size={18} aria-hidden="true" />
              Модуль {period.module_number}, {period.academic_year}/{period.academic_year + 1}
            </p>
          ) : <p className="generation-warning">Добавьте учебный модуль в справочники.</p>}

          <fieldset className="generation-kinds" disabled={Boolean(pending)} aria-describedby="generation-base-status">
            <legend>Тип расписания</legend>
            <div className="generation-choices">
              <label>
                <input type="radio" name="schedule-kind" value="BASE" checked={!weekly}
                  onChange={() => { setKind("BASE"); setMessage(""); }} />
                Базовое
              </label>
              <label>
                <input type="radio" name="schedule-kind" value="WEEKLY" checked={weekly}
                  disabled={!weeklyAvailable} onChange={() => { setKind("WEEKLY"); setMessage(""); }} />
                Недельное
              </label>
            </div>
          </fieldset>
          <p id="generation-base-status" className="generation-hint">
            {weeklyAvailable ? "Базовое расписание модуля опубликовано." : baseStatus === "unpublished" ? (
              <>Опубликуйте базовое расписание модуля в <Link to={HISTORY_URL}>истории</Link>, чтобы открыть недельное.</>
            ) : "Создайте и опубликуйте базовое расписание модуля, чтобы открыть недельное."}
          </p>

          {weekly && (
            <label className="generation-field">
              Учебная неделя
              <span className="generation-select">
                <select value={week} onChange={(event) => setWeek(event.target.value)} disabled={Boolean(pending)}>
                  {period?.weeks.map((date) => <option key={date} value={date}>{weekLabel(date)}</option>)}
                </select>
                <ChevronDown size={16} aria-hidden="true" />
              </span>
            </label>
          )}

          <label className="generation-field">
            Режим расчёта
            <span className="generation-select">
              <select id="generation-model" value={model} disabled={Boolean(pending)}
                onChange={(event) => saveModel(event.target.value)}>
                {settings.models.map((item) => (
                  <option key={item.key} value={item.key} disabled={!item.available}>
                    {item.label}{item.available ? "" : " (нет ключа)"}
                  </option>
                ))}
              </select>
              <ChevronDown size={16} aria-hidden="true" />
            </span>
          </label>

          <div className="generation-run">
            <button type="submit" className="generation-action generation-submit" disabled={!canRun}
              aria-describedby="generation-run-note">
              {pending === "run" ? "Запускаем…" : weekly ? "Сгенерировать неделю" : "Сгенерировать базовое"}
              <ArrowRight size={18} aria-hidden="true" />
            </button>
            <p id="generation-run-note" className="generation-run-note">
              Черновик появится в <Link to={HISTORY_URL}>истории расписаний</Link>.
            </p>
          </div>
        </form>
      </div>

      {message && (
        <div className="generation-notice" role="status">
          <p>{message}</p><Link to={HISTORY_URL}>К истории расписаний</Link>
        </div>
      )}
      {error && <div className="generation-notice generation-notice--error" role="alert"><p>{error}</p></div>}
    </div>
  );
}
