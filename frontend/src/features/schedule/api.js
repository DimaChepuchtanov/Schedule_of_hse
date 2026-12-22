const API_PREFIX = (import.meta.env?.VITE_API_PREFIX || "/api").replace(/\/+$/, "");
const TIMEOUT_MS = 30000;

export class ScheduleApiError extends Error {
  constructor(message, status = 0, conflicts = [], overlapLessonIds = []) {
    super(message);
    this.name = "ScheduleApiError";
    this.status = status;
    this.conflicts = conflicts;
    this.overlapLessonIds = overlapLessonIds;
  }
}

async function requestJson(path, { signal, method = "GET", body, csrfToken } = {}) {
  if (signal?.aborted) {
    throw new DOMException("Request aborted", "AbortError");
  }

  const controller = new AbortController();
  const abort = () => controller.abort();
  let timedOut = false;
  signal?.addEventListener("abort", abort, { once: true });
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, TIMEOUT_MS);

  try {
    const response = await fetch(API_PREFIX + path, {
      method,
      signal: controller.signal,
      credentials: "same-origin",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
        ...(csrfToken ? { "X-CSRFToken": csrfToken } : {}),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const isJson = response.headers.get("content-type")?.includes("application/json");
    let data = null;
    if (isJson) {
      try {
        data = await response.json();
      } catch {
        throw new ScheduleApiError("Сервис вернул некорректные данные.", response.status);
      }
    }

    if (!response.ok) {
      const detail = typeof data?.detail === "string" ? data.detail : null;
      throw new ScheduleApiError(
        detail || (
          response.status === 404
            ? "Расписание недоступно. Обновите список публикаций."
            : "Не удалось загрузить расписание. Попробуйте ещё раз."
        ),
        response.status,
        Array.isArray(data?.conflicts) ? data.conflicts : [],
        Array.isArray(data?.overlap_lesson_ids) ? data.overlap_lesson_ids : [],
      );
    }
    if (!isJson || !data || typeof data !== "object") {
      throw new ScheduleApiError("Сервис вернул некорректные данные.", response.status);
    }
    return data;
  } catch (error) {
    if (timedOut) {
      throw new ScheduleApiError("Загрузка занимает слишком много времени. Попробуйте ещё раз.");
    }
    if (error?.name === "AbortError" || error instanceof ScheduleApiError) throw error;
    throw new ScheduleApiError("Нет соединения с сервером. Проверьте подключение и повторите запрос.");
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener("abort", abort);
  }
}

export async function loadScheduleVersions({ signal } = {}) {
  const data = await requestJson("/schedules/", { signal });
  if (!Array.isArray(data.results)) {
    throw new ScheduleApiError("Не удалось прочитать список опубликованных расписаний.");
  }
  return data.results;
}

export async function loadScheduleHistory({ page, pageSize, kind, status }, { signal } = {}) {
  const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
  if (kind) params.set("kind", kind);
  if (status) params.set("status", status);

  const data = await requestJson("/schedules/history/?" + params.toString(), { signal });
  if (!Array.isArray(data.results) || !Number.isInteger(data.page) || !Number.isInteger(data.pages)) {
    throw new ScheduleApiError("Не удалось прочитать историю расписаний.");
  }
  return data;
}

export function loadPublishedSchedule(version, { signal } = {}) {
  if (!version?.module_id || !["BASE", "WEEKLY"].includes(version.kind)) {
    throw new ScheduleApiError("Выберите опубликованное расписание.");
  }
  const params = new URLSearchParams({
    module_id: String(version.module_id),
    kind: version.kind,
  });
  if (version.kind === "WEEKLY") {
    if (!version.week_start) {
      throw new ScheduleApiError("У выбранного расписания не указана неделя.");
    }
    params.set("week_start", version.week_start);
  }
  return requestJson("/schedules/published/?" + params.toString(), { signal });
}

const versionPath = (uuid) => "/schedules/versions/" + encodeURIComponent(uuid) + "/";
const lessonPath = (uuid, lessonId) => versionPath(uuid) + "lessons/" + encodeURIComponent(lessonId) + "/";

async function editRequest(path, method, body) {
  if (!API_PREFIX.startsWith("/") || API_PREFIX.startsWith("//") || /[?#\\]/.test(API_PREFIX)) {
    throw new ScheduleApiError("Редактору нужен адрес API на том же сайте.");
  }
  const data = await requestJson("/csrf/");
  if (typeof data.csrfToken !== "string" || !data.csrfToken) {
    throw new ScheduleApiError("Не удалось подготовить запрос. Обновите страницу.");
  }
  return requestJson(path, { method, body, csrfToken: data.csrfToken });
}

export const scheduleEditorApi = {
  detail: (uuid, { signal } = {}) => requestJson(versionPath(uuid), { signal }),
  draft: (uuid) => editRequest(versionPath(uuid) + "draft/", "POST"),
  move: (uuid, lessonId, body) => editRequest(lessonPath(uuid, lessonId), "PATCH", body),
  comment: (uuid, lessonId, text) => editRequest(
    lessonPath(uuid, lessonId) + "comments/", "POST", { text },
  ),
  publish: (uuid, checksum) => editRequest(versionPath(uuid) + "publish/", "POST", { checksum }),
};
