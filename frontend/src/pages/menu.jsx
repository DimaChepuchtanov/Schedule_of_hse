import { useEffect, useState } from "react";
import { Link, Navigate, useNavigate, useSearchParams } from "react-router";
import { ArrowRight, BookOpen, CalendarDays, History, House, LogOut, Menu, Users } from "lucide-react";
import { authApi } from "../features/auth/api.js";
import GenerationSection from "../features/generation/GenerationSection.jsx";
import DirectoriesSection from "../features/reference/DirectoriesSection.jsx";
import { initials } from "../features/users/model.js";
import { PortalBrand, TimetableArt } from "../features/portal/PortalArt.jsx";
import ScheduleHistory from "../features/schedule/components/ScheduleHistory.jsx";

const sections = [
  { key: "overview", title: "Обзор", icon: House, to: "/menu/" },
  { key: "directories", title: "Справочники", icon: BookOpen, to: "/menu/?section=directories",
    description: "Вуз, корпуса, аудитории, пары и учебные модули пермского кампуса НИУ ВШЭ." },
  {
    key: "generate",
    title: "Генерация расписания",
    icon: CalendarDays,
    to: "/menu/?section=generate",
    description: "Проверьте исходные данные и выберите тип расписания.",
    adminOnly: true,
  },
  { key: "history", title: "История расписаний", icon: History, to: "/menu/?section=history" },
];

function Overview({ isAdmin }) {
  return <>
    <h1>Рабочий кабинет</h1>
    {isAdmin && (
      <section className="portal-feature">
        <div>
          <h2>Подготовка расписания</h2>
          <p>Загрузите учебный план и нагрузку преподавателей.</p>
          <Link className="portal-primary" to="/menu/?section=generate">Перейти к генерации <ArrowRight /></Link>
        </div>
        <TimetableArt compact />
      </section>
    )}
    <ScheduleHistory compact canEdit={isAdmin} />
  </>;
}

export default function MenuPage() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [session, setSession] = useState(null);
  const [error, setError] = useState("");
  const [leaving, setLeaving] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [navigationOpen, setNavigationOpen] = useState(false);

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
  const isAdmin = user.is_superuser;
  const name = user.display_name || user.login;
  const key = params.get("section") || "overview";
  const availableSections = sections.filter(({ adminOnly }) => !adminOnly || isAdmin);
  const section = availableSections.find(item => item.key === key);
  const showGeneration = section?.key === "generate";
  const closeNavigation = showGeneration ? () => setNavigationOpen(false) : undefined;
  const account = (
    <div className="portal-account" id="portal-account">
      <span className="portal-avatar">{initials(user.login, user.display_name || "")}</span>
      <div><strong>{name}</strong><Link to="/menu/?section=profile" onClick={closeNavigation}>Профиль</Link></div>
    </div>
  );

  return <div className={showGeneration ? "portal portal-workspace portal--generation" : "portal portal-workspace"}>
    <aside className="portal-sidebar" data-navigation-open={showGeneration ? navigationOpen : undefined}>
      <PortalBrand />
      {showGeneration ? (
        <button className="generation-menu-toggle" type="button" aria-label="Разделы кабинета"
          aria-expanded={navigationOpen} aria-controls="portal-sections portal-account portal-logout"
          onClick={() => setNavigationOpen(open => !open)}>
          <Menu size={21} aria-hidden="true" />
        </button>
      ) : account}
      <nav id="portal-sections" aria-label="Разделы кабинета">
        {availableSections.map(({ key: id, title, icon: Icon, to }) =>
          <Link key={to} to={to} onClick={closeNavigation} aria-current={id === key ? "page" : undefined}>
            <Icon size={20} />{title}
          </Link>)}
        {isAdmin && <Link to="/admin/"><Users size={20} />Управление пользователями</Link>}
      </nav>
      {showGeneration && account}
      <button className="portal-logout" id="portal-logout" onClick={logout} disabled={leaving}>
        <LogOut size={20} />{leaving ? "Выходим…" : "Выйти"}
      </button>
      {error && <p role="alert">{error}</p>}
    </aside>
    <main className="portal-content">
      {key === "overview" ? <Overview isAdmin={isAdmin} /> : key === "profile" ? <>
        <h1>Профиль</h1><dl><dt>Имя сотрудника</dt><dd>{name}</dd><dt>Электронная почта</dt><dd>{user.login}</dd></dl>
      </> : section ? <>
        <h1>{section.title}</h1>
        {section.description && <p>{section.description}</p>}
        {key === "directories" && <DirectoriesSection />}
        {showGeneration && <GenerationSection />}
        {key === "history" && <ScheduleHistory canEdit={isAdmin} />}
      </> : <Navigate to="/menu/" replace />}
    </main>
  </div>;
}
