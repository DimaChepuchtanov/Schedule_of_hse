import { useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { ArrowRight, BookOpen, CalendarDays, History, House, LogOut, Users } from "lucide-react";
import { authApi } from "../features/auth/api.js";
import DirectoriesSection from "../features/reference/DirectoriesSection.jsx";
import { initials } from "../features/users/model.js";
import { PortalBrand, TimetableArt } from "../features/portal/PortalArt.jsx";
import ScheduleHistory from "../features/schedule/components/ScheduleHistory.jsx";

const sections = [
  { key: "overview", title: "Обзор", icon: House, to: "/menu/" },
  { key: "directories", title: "Справочники", icon: BookOpen, to: "/menu/?section=directories",
    description: "Вуз, корпуса, аудитории, пары и учебные модули пермского кампуса НИУ ВШЭ." },
  { key: "generate", title: "Генерация расписания", icon: CalendarDays, to: "/menu/?section=generate",
    description: "OR-Tools собирает неделю из данных в базе, выбранная модель правит ограничения." },
  { key: "history", title: "История расписаний", icon: History, to: "/menu/?section=history" },
];

async function csrfHeaders() {
  const csrf = await fetch("/api/csrf/", { credentials: "include", cache: "no-store" });
  if (!csrf.ok) throw new Error("Не удалось получить CSRF-токен.");
  const { csrfToken } = await csrf.json();
  return { "X-CSRFToken": csrfToken, "Content-Type": "application/json" };
}

function GenerateSection() {
  const [models, setModels] = useState([]);
  const [model, setModel] = useState("");
  const [snapshot, setSnapshot] = useState(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/generation/settings/", { credentials: "include", signal: controller.signal })
      .then((response) => response.json().then((data) => ({ ok: response.ok, data })))
      .then(({ ok, data }) => {
        if (!ok) throw new Error(data.detail || "Не удалось загрузить настройки генерации.");
        setModels(data.models || []);
        setModel(data.model || "");
        setSnapshot(data.import || null);
      })
      .catch((failure) => {
        if (failure.name !== "AbortError") setError(failure.message);
      });
    return () => controller.abort();
  }, []);

  async function saveModel(next) {
    setModel(next);
    setError("");
    const headers = await csrfHeaders();
    const response = await fetch("/api/generation/settings/update/", {
      method: "POST",
      credentials: "include",
      headers,
      body: JSON.stringify({ model: next }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(data.detail || "Не удалось сохранить модель.");
    setModels(data.models || models);
  }

  async function run() {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      if (model) await saveModel(model);
      const headers = await csrfHeaders();
      const response = await fetch("/api/generation/run/", {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify({ model }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Не удалось запустить генерацию.");
      setMessage(data.message || "Генерация запущена.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return <>
    <p>Сначала загрузите группы, учебный план и нагрузку. Затем выберите модель правок и запустите неделю.</p>
    <p>
      <Link className="portal-primary" to="/data-import/">Импорт исходных данных <ArrowRight /></Link>
    </p>
    {snapshot && <p>В базе: групп {snapshot.groups}, строк плана {snapshot.study_plan}, нагрузки {snapshot.workload}.</p>}
    <label htmlFor="generation-model">Модель для ограничений</label>
    <select id="generation-model" value={model} onChange={(event) => saveModel(event.target.value).catch((failure) => setError(failure.message))}>
      {models.map((item) => (
        <option key={item.key} value={item.key} disabled={!item.available}>
          {item.label}{item.available ? "" : " (нет ключа)"}
        </option>
      ))}
    </select>
    <p>
      <button className="portal-primary" type="button" onClick={run} disabled={busy}>
        {busy ? "Запускаем…" : "Сгенерировать неделю"}
      </button>
    </p>
    {message && <p role="status">{message}</p>}
    {error && <p role="alert">{error}</p>}
  </>;
}

function Overview({ canEdit }) {
  return <>
    <h1>Рабочий кабинет</h1>
    <section className="portal-feature">
      <div><h2>Подготовка расписания</h2>
        <p>Загрузите учебный план и нагрузку преподавателей.</p>
        <Link className="portal-primary" to="/menu/?section=generate">Перейти к генерации <ArrowRight /></Link>
      </div>
      <TimetableArt compact />
    </section>
    <ScheduleHistory compact canEdit={canEdit} />
  </>;
}

export default function MenuPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [session, setSession] = useState(null);
  const [error, setError] = useState("");
  const [leaving, setLeaving] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    authApi.session({ signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setSession(result); })
      .catch(failure => { if (!controller.signal.aborted) setError(failure.message); });
    return () => controller.abort();
  }, [attempt]);

  async function logout() {
    setLeaving(true);
    setError("");
    try {
      await authApi.logout();
      navigate("/", { replace: true });
    } catch (failure) {
      setError(failure.message);
      setLeaving(false);
    }
  }

  if (!session) return <main className="portal portal-public-schedule">
    {error ? <><p role="alert">{error}</p><button onClick={() => {setError(""); setAttempt(n => n+1);}}>Повторить</button></>
      : <p role="status">Проверяем вход…</p>}
  </main>;
  if (!session.authenticated) return <Navigate to="/auth/" replace />;

  const { user } = session;
  const name = user.display_name || user.login;
  const key = params.get("section") || "overview";
  const section = sections.find(item => item.key === key);

  return <div className="portal portal-workspace">
    <aside className="portal-sidebar">
      <PortalBrand />
      <div className="portal-account">
        <span className="portal-avatar">{initials(user.login, user.display_name || "")}</span>
        <div><strong>{name}</strong><Link to="/menu/?section=profile">Профиль</Link></div>
      </div>
      <nav aria-label="Разделы кабинета">
        {sections.map(({ key: id, title, icon: Icon, to }) =>
          <Link key={to} to={to} aria-current={id === key ? "page" : undefined}><Icon size={20} />{title}</Link>)}
        {user.is_superuser && <Link to="/admin/"><Users size={20} />Управление пользователями</Link>}
      </nav>
      <button className="portal-logout" onClick={logout} disabled={leaving}><LogOut size={20} />{leaving ? "Выходим…" : "Выйти"}</button>
      {error && <p role="alert">{error}</p>}
    </aside>
    <main className="portal-content">
      {key === "overview" ? <Overview canEdit={user.is_superuser} /> : key === "profile" ? <>
        <h1>Профиль</h1><dl><dt>Имя сотрудника</dt><dd>{name}</dd><dt>Электронная почта</dt><dd>{user.login}</dd></dl>
      </> : section ? <>
        <h1>{section.title}</h1>
        {section.description && <p>{section.description}</p>}
        {key === "directories" && <DirectoriesSection />}
        {key === "generate" && <GenerateSection />}
        {key === "history" && <ScheduleHistory canEdit={user.is_superuser} />}
      </> : <Navigate to="/menu/" replace />}
    </main>
  </div>;
}
