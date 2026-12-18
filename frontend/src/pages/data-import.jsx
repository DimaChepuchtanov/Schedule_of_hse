import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router";
import PageLayout from "../shared/layouts/PageLayout.jsx";

const TYPES = {
  directions: {
    title: "Направления",
    tabs: {
      groups: ["Направление", "Курс", "Код группы", "Код подгруппы", "Численность"],
      study_plan: ["Предмет", "Направление", "Курс", "Вид занятия", "Для кого", "Часы", "Требования к аудитории"],
    },
  },
  workload: {
    title: "Нагрузка",
    tabs: {
      workload: ["Предмет", "Код преподавателя", "Преподаватель", "Лекции, часы", "Семинары, часы", "Ограничения", "Направление", "Курс"],
    },
  },
};

const REQUIRED = {
  groups: ["Направление", "Курс", "Код группы", "Численность"],
  study_plan: ["Предмет", "Направление", "Курс", "Вид занятия", "Для кого", "Часы"],
  workload: ["Предмет", "Код преподавателя", "Преподаватель", "Лекции, часы", "Семинары, часы", "Направление", "Курс"],
};
const HINTS = {
  "Направление": "Пример значения: «МБИ».",
  "Курс": "Целое число от 1 до 5.",
  "Код группы": "Пример значения: «МБИ-01».",
  "Код подгруппы": "Код подгруппы, если занятие идёт по подгруппам.",
  "Численность": "Целое число больше нуля, без букв.",
  "Предмет": "Название дисциплины.",
  "Вид занятия": "Пример значения: «Лекция» или «Семинар».",
  "Для кого": "Пример значения: «Каждая группа» или код группы.",
  "Часы": "Целое число академических часов, без букв. Ноль допустим.",
  "Требования к аудитории": "Пример значения: «Компьютерный класс» или «Онлайн».",
  "Код преподавателя": "Пример значения: «teacher-001».",
  "Преподаватель": "Фамилия, имя и отчество, без цифр.",
  "Лекции, часы": "Целое число часов лекций, без букв. Ноль допустим.",
  "Семинары, часы": "Целое число часов семинаров, без букв. Ноль допустим.",
  "Ограничения": "Пример значения: «Только понедельник» или «Компьютерный класс».",
};

function fieldHint(column, required) {
  const status = required.includes(column) ? "Обязательное поле." : "Необязательное поле.";
  return `${status} ${HINTS[column]}`;
}

const emptyPreview = { groups: [], study_plan: [], workload: [] };
const initialRows = Object.fromEntries(
  Object.entries(TYPES).flatMap(([type, definition]) =>
    Object.entries(definition.tabs).map(([key, columns]) => [
      key,
      [Object.fromEntries(columns.map((column) => [column, ""]))],
    ]),
  ),
);

function buildImportForm(source, fileType, file, rows, action) {
  const formData = new FormData();
  formData.set("source", source);
  formData.set("data_type", fileType);
  formData.set("action", action);
  if (source === "xlsx") {
    if (file) formData.set("file", file);
  } else {
    formData.set("rows", JSON.stringify(rows));
  }
  return formData;
}

async function validateImport(formData) {
  const csrf = await fetch("/api/csrf/", { credentials: "include", cache: "no-store" });
  if (!csrf.ok) throw new Error("Не удалось подготовить проверку.");
  const { csrfToken } = await csrf.json();
  const response = await fetch("/api/data-import/", {
    method: "POST",
    body: formData,
    credentials: "include",
    headers: { "X-CSRFToken": csrfToken },
  });
  const data = await response.json();
  if (!response.ok && !data.errors) throw new Error("Не удалось проверить данные.");
  return data;
}

function EditableTable({ columns, required, rows, onChange }) {
  function update(index, column, value) {
    onChange(rows.map((row, rowIndex) => rowIndex === index ? { ...row, [column]: value } : row));
  }
  return (
    <div className="manual-table-wrap">
      <table className="manual-table">
        <thead>
          <tr>
            {columns.map((column) => {
              const hint = fieldHint(column, required);
              return (
                <th key={column} className={required.includes(column) ? "is-required" : "is-optional"} title={hint}>
                  <span className="manual-table__name">{column}{required.includes(column) ? " *" : ""}</span>
                  <span className="manual-table__hint">{hint}</span>
                </th>
              );
            })}
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => (
                <td key={column}>
                  <input value={row[column]} onChange={(event) => update(index, column, event.target.value)} />
                </td>
              ))}
              <td><button type="button" className="manual-table__remove" onClick={() => onChange(rows.filter((_, rowIndex) => rowIndex !== index))}>Удалить</button></td>
            </tr>
          ))}
        </tbody>
      </table>
      <button type="button" className="manual-table__add" onClick={() => onChange([...rows, Object.fromEntries(columns.map((column) => [column, ""]))])}>+ Добавить строку</button>
    </div>
  );
}

function PreviewTable({ title, columns, rows }) {
  if (!rows.length) return null;
  return (
    <section className="import-preview__section">
      <h2>{title} <span>({rows.length})</span></h2>
      <div className="import-preview__table-wrap">
        <table><thead><tr>{columns.map((column) => <th key={column}>{column}</th>)}</tr></thead>
          <tbody>{rows.map((row, index) => <tr key={index}>{columns.map((column) => <td key={column}>{row[column]}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </section>
  );
}

export default function DataImportPage() {
  const [params] = useSearchParams();
  const fromGeneration = params.get("from") === "generation";
  const [authenticated, setAuthenticated] = useState(null);
  const [source, setSource] = useState("xlsx");
  const [fileType, setFileType] = useState("directions");
  const [manualTab, setManualTab] = useState("groups");
  const [file, setFile] = useState(null);
  const [rows, setRows] = useState(initialRows);
  const [preview, setPreview] = useState(emptyPreview);
  const [errors, setErrors] = useState([]);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState("");
  const [checked, setChecked] = useState(false);

  const definition = TYPES[fileType];
  const manualTabs = Object.entries(definition.tabs);

  useEffect(() => {
    let active = true;
    fetch("/api/me/", { credentials: "include", cache: "no-store" })
      .then((response) => {
        if (!response.ok) throw new Error("Не удалось проверить авторизацию.");
        return response.json();
      })
      .then((data) => {
        if (active) setAuthenticated(data.authenticated === true);
      })
      .catch(() => {
        if (active) setAuthenticated(false);
      });
    return () => { active = false; };
  }, []);

  async function runImport(action) {
    setBusy(action);
    setErrors([]);
    setMessage("");
    try {
      const data = await validateImport(buildImportForm(source, fileType, file, rows, action));
      const nextErrors = data.errors || [];
      setPreview(data.payload || emptyPreview);
      setErrors(nextErrors);
      setMessage(data.message || "");
      setChecked(action === "check" && data.valid === true && nextErrors.length === 0);
      if (action === "save" && data.valid === true && nextErrors.length === 0) {
        setChecked(false);
      }
    } catch (error) {
      setErrors([error.message]);
      setPreview(emptyPreview);
      setChecked(false);
    } finally {
      setBusy("");
    }
  }

  function changeSource(value) {
    setSource(value);
    setErrors([]);
    setMessage("");
    setPreview(emptyPreview);
    setChecked(false);
  }

  return (
    <PageLayout title="Выгрузка исходных данных" description="Загрузите данные и проверьте их перед добавлением в систему.">
      {authenticated === true && fromGeneration && (
        <p><Link to="/menu/?section=generate">← К генерации расписания</Link></p>
      )}
      {authenticated === null && <p className="import-result">Проверяем авторизацию...</p>}
      {authenticated === false && (
        <div className="import-result import-result--error">
          <h2>Доступ ограничен</h2>
          <p>Для импорта исходных данных необходимо авторизоваться.</p>
          <a className="page-button" href="/auth/">Перейти к авторизации</a>
        </div>
      )}
      {authenticated === true && (
      <form className="data-import" onSubmit={(event) => { event.preventDefault(); runImport("check"); }}>
        <div className="data-import__tabs">
          <button type="button" className={source === "xlsx" ? "is-active" : ""} onClick={() => changeSource("xlsx")}>Excel-файл</button>
          <button type="button" className={source === "manual" ? "is-active" : ""} onClick={() => changeSource("manual")}>Ручной ввод</button>
        </div>
        {source === "xlsx" ? (
          <div className="data-import__file">
            <label htmlFor="file-type">Тип файла</label>
            <select id="file-type" value={fileType} onChange={(event) => { setFileType(event.target.value); setManualTab(Object.keys(TYPES[event.target.value].tabs)[0]); setChecked(false); setPreview(emptyPreview); setMessage(""); }}>
              {Object.entries(TYPES).map(([key, value]) => <option key={key} value={key}>{value.title}</option>)}
            </select>
            <label htmlFor="import-file">Файл .xlsx</label>
            <input id="import-file" type="file" accept=".xlsx" onChange={(event) => { setFile(event.target.files[0] || null); setChecked(false); setPreview(emptyPreview); setMessage(""); }} />
            <p>{fileType === "directions" ? "Листы: «Группы» и «Учебный план»." : "Лист: «Нагрузка»."} Заголовки проверяются строго. Пример скачивается как «{definition.title}.xlsx»: обязательные столбцы зелёные, необязательные жёлтые, у каждого есть примечание.</p>
            <a className="page-button" href={`/api/data-import/examples/${fileType}/`}>Скачать пример: {definition.title}</a>
          </div>
        ) : (
          <div className="data-import__manual">
            <label htmlFor="manual-file-type">Тип файла</label>
            <select id="manual-file-type" value={fileType} onChange={(event) => { setFileType(event.target.value); setManualTab(Object.keys(TYPES[event.target.value].tabs)[0]); setChecked(false); setPreview(emptyPreview); setMessage(""); }}>
              {Object.entries(TYPES).map(([key, value]) => <option key={key} value={key}>{value.title}</option>)}
            </select>
            <div className="data-import__tabs data-import__tabs--inner">
              {manualTabs.map(([key, columns]) => <button type="button" key={key} className={manualTab === key ? "is-active" : ""} onClick={() => setManualTab(key)}>{key === "groups" ? "Группы" : key === "study_plan" ? "Учебный план" : "Нагрузка"}</button>)}
            </div>
            <fieldset>
              <legend>{manualTabs.find(([key]) => key === manualTab)?.[0] === "groups" ? "Группы" : manualTab === "study_plan" ? "Учебный план" : "Нагрузка"}</legend>
              <EditableTable columns={definition.tabs[manualTab]} required={REQUIRED[manualTab]} rows={rows[manualTab]} onChange={(value) => { setRows({ ...rows, [manualTab]: value }); setChecked(false); }} />
            </fieldset>
          </div>
        )}
        <div className="data-import__actions">
          <button className="page-button page-button--secondary" type="submit" disabled={Boolean(busy)}>
            {busy === "check" ? "Проверяем..." : "Проверить"}
          </button>
          <button
            className="page-button"
            type="button"
            disabled={Boolean(busy) || !checked}
            onClick={() => runImport("save")}
          >
            {busy === "save" ? "Загружаем..." : "Загрузить в БД"}
          </button>
        </div>
      </form>
      )}
      {errors.length > 0 && <div className="import-result import-result--error"><h2>Проверка не пройдена</h2><ul>{errors.map((error) => <li key={error}>{error}</li>)}</ul></div>}
      {message && !errors.length && <p className="import-result import-result--success">{message}</p>}
      {!errors.length && (preview.groups.length || preview.study_plan.length || preview.workload.length) > 0 && (
        <div className="import-preview">
          <h2>Проверенные данные</h2>
          <PreviewTable title="Группы" columns={TYPES.directions.tabs.groups} rows={preview.groups} />
          <PreviewTable title="Учебный план" columns={TYPES.directions.tabs.study_plan} rows={preview.study_plan} />
          <PreviewTable title="Нагрузка" columns={TYPES.workload.tabs.workload} rows={preview.workload} />
        </div>
      )}
    </PageLayout>
  );
}
