import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { CheckCircle, CircleAlert, X } from "lucide-react";
import "./generation-notifications.css";

const GenerationNotificationsContext = createContext(null);
const STORAGE_KEY = "schedule-hse.generation.pending";
const WATCH_TIME_MS = 60 * 60 * 1000;

function readPendingJobs() {
  try {
    const jobs = JSON.parse(sessionStorage.getItem(STORAGE_KEY) || "[]");
    return jobs.filter((job) => typeof job?.taskId === "string"
      && typeof job.ticket === "string" && job.expiresAt > Date.now());
  } catch {
    return [];
  }
}

function WatchGeneration({ job, onFinish }) {
  useEffect(() => {
    let socket;
    let connectTimer;
    let retryDelay = 1000;
    let done = false;

    function finish(status) {
      if (done) return;
      done = true;
      onFinish(job.taskId, status);
    }

    function connect() {
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const connection = new WebSocket(`${protocol}//${window.location.host}/ws/generation/`);
      socket = connection;
      connection.addEventListener("open", () => {
        if (!done) connection.send(job.ticket);
      });
      connection.addEventListener("message", (event) => {
        try {
          const { status } = JSON.parse(event.data);
          if (status === "succeeded" || status === "failed") finish(status);
        } catch {
          // A malformed frame is not a completion event.
        }
      });
      connection.addEventListener("close", ({ code }) => {
        if (done) return;
        if (code === 4401 || code === 4403 || code === 4408) {
          finish(null);
          return;
        }
        connectTimer = window.setTimeout(connect, retryDelay);
        retryDelay = Math.min(retryDelay * 2, 15_000);
      });
    }

    connectTimer = window.setTimeout(connect, 0);
    const expiryTimer = window.setTimeout(() => finish(null), job.expiresAt - Date.now());
    return () => {
      done = true;
      window.clearTimeout(connectTimer);
      window.clearTimeout(expiryTimer);
      if (socket && socket.readyState < WebSocket.CLOSING) socket.close();
    };
  }, [job, onFinish]);

  return null;
}

function GenerationToast({ notice, dismiss }) {
  const failed = notice.status === "failed";
  const Icon = failed ? CircleAlert : CheckCircle;

  useEffect(() => {
    if (failed) return;
    const timer = window.setTimeout(() => dismiss(notice.taskId), 9000);
    return () => window.clearTimeout(timer);
  }, [dismiss, failed, notice.taskId]);

  return (
    <div className={`generation-toast${failed ? " generation-toast--failure" : ""}`}
      role={failed ? "alert" : "status"}>
      <Icon size={21} aria-hidden="true" />
      <div>
        <strong>{failed ? "Генерация завершилась ошибкой" : "Расписание сформировано"}</strong>
        {!failed && <a href="/menu/?section=history">Открыть историю расписаний</a>}
      </div>
      <button type="button" aria-label="Закрыть уведомление" onClick={() => dismiss(notice.taskId)}>
        <X size={18} aria-hidden="true" />
      </button>
    </div>
  );
}

export function useGenerationNotifications() {
  return useContext(GenerationNotificationsContext);
}

export default function GenerationNotifications({ children }) {
  const [jobs, setJobs] = useState(readPendingJobs);
  const [notices, setNotices] = useState([]);

  useEffect(() => {
    try {
      sessionStorage.setItem(STORAGE_KEY, JSON.stringify(jobs));
    } catch {
      // The active connection also works when session storage is disabled.
    }
  }, [jobs]);

  const track = useCallback((taskId, ticket) => {
    if (!taskId || !ticket) return;
    setJobs((current) => current.some((job) => job.taskId === taskId)
      ? current
      : [...current, { taskId, ticket, expiresAt: Date.now() + WATCH_TIME_MS }]);
  }, []);

  const onFinish = useCallback((taskId, status) => {
    setJobs((current) => current.filter((job) => job.taskId !== taskId));
    if (status) setNotices((current) => [...current, { taskId, status }]);
  }, []);

  const dismiss = useCallback((taskId) => {
    setNotices((current) => current.filter((notice) => notice.taskId !== taskId));
  }, []);

  return (
    <GenerationNotificationsContext.Provider value={track}>
      {children}
      {jobs.map((job) => <WatchGeneration key={job.taskId} job={job} onFinish={onFinish} />)}
      {notices.length > 0 && (
        <div className="generation-toasts">
          {notices.map((notice) => (
            <GenerationToast key={notice.taskId} notice={notice} dismiss={dismiss} />
          ))}
        </div>
      )}
    </GenerationNotificationsContext.Provider>
  );
}
