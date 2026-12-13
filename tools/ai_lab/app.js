"use strict";

const byId = (id) => document.getElementById(id);
const sides = ["a", "b"];
const statusNames = {
  engine: "Проверено в коде",
  unknown: "Недостаточно данных",
};
const drafts = new Map();
let catalog;
let kind;
let panels;
let generation = 0;
let pending;

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text != null) node.textContent = text;
  return node;
}

function error(message = "") {
  byId("error").textContent = message;
  byId("error").hidden = !message;
}

async function api(path, payload) {
  const options = payload === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
  const response = await fetch(path, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Не удалось получить результат.");
  return result;
}

function fieldControl(field, side, value) {
  const row = element("div", "field");
  const id = `${side}-${field.id}`;
  const label = element("label", null, field.label);
  label.htmlFor = id;
  const help = element("span", "field-help", field.help);
  help.id = `${id}-help`;
  if (field.help) label.append(help);
  let control;
  if (field.type === "boolean" || field.type === "choice") {
    control = element("select");
    const options = field.type === "boolean" ? { true: "Да", false: "Нет" } : field.options;
    control.append(new Option("Неизвестно", ""));
    Object.entries(options).forEach(([key, name]) => control.append(new Option(name, key)));
  } else {
    control = element("input");
    control.type = "number";
    control.inputMode = field.type === "integer" ? "numeric" : "decimal";
    control.min = field.min;
    control.max = field.max;
    control.step = field.type === "integer" ? 1 : (field.step || "any");
    control.placeholder = "—";
  }
  control.id = id;
  control.value = value ?? "";
  if (field.help) control.setAttribute("aria-describedby", help.id);
  row.append(label, control);
  return { row, control, field };
}

function makePanel(side, spec, values) {
  const panel = element("article", "panel");
  panel.dataset.side = side;
  const title = element("h3");
  title.append(element("span", "panel-letter", side.toUpperCase()), side === "a" ? "Исходный вариант" : "Сравнение");
  const heading = element("header", "panel-title");
  heading.append(title);
  const form = element("form", "form");
  form.addEventListener("submit", (event) => event.preventDefault());
  form.addEventListener("input", scheduleEvaluation);
  const fields = new Map();
  for (const group of spec.groups) {
    const set = element("fieldset");
    set.append(element("legend", null, group.title));
    for (const field of group.fields) {
      const entry = fieldControl(field, side, values[field.id]);
      fields.set(field.id, entry);
      set.append(entry.row);
    }
    if (group.advanced) {
      const advanced = element("details", "advanced");
      advanced.append(element("summary", null, group.title), set);
      form.append(advanced);
    } else {
      form.append(set);
    }
  }
  const result = element("section", "result");
  result.setAttribute("aria-label", `Ход решения для варианта ${side.toUpperCase()}`);
  panel.append(heading, form, result);
  return { panel, result, fields };
}

function readValues(side, validate) {
  const values = {};
  for (const [id, { control, field }] of panels[side].fields) {
    const invalid = !control.validity.valid;
    control.setAttribute("aria-invalid", String(invalid));
    if (validate && invalid) throw new Error(`${side.toUpperCase()} · ${field.label}. Укажите число от ${field.min} до ${field.max}.`);
    const { value } = control;
    if (invalid || value === "") values[id] = null;
    else if (field.type === "boolean") values[id] = value === "true";
    else if (field.type === "choice") values[id] = value;
    else values[id] = control.valueAsNumber;
  }
  return values;
}

function snapshot(validate = true) {
  return {
    schema_version: catalog.schema_version,
    build_sha256: (catalog.scenarios[kind].build || catalog.build).sha256,
    kind,
    a: readValues("a", validate),
    b: readValues("b", validate),
  };
}

function activate(nextKind, imported) {
  if (panels) drafts.set(kind, snapshot(false));
  kind = nextKind;
  const spec = catalog.scenarios[kind];
  const build = spec.build || catalog.build;
  byId("build").textContent = `Сборка ${build.version} · ${build.sha256.slice(0, 12)}`;
  const pair = imported || drafts.get(kind) || spec.example;
  panels = Object.fromEntries(sides.map((side) => [side, makePanel(side, spec, pair[side])]));
  byId("panels").replaceChildren(...sides.map((side) => panels[side].panel));
  byId("scenario-title").textContent = spec.title;
  byId("scenario-help").textContent = spec.help;
  for (const button of byId("scenarios").children) button.setAttribute("aria-pressed", String(button.dataset.kind === kind));
  scheduleEvaluation();
}

function stepLink(rule) {
  const meta = catalog.rules[rule];
  const link = element("a", null, rule);
  link.href = `/docs/${meta.document}#${rule.toLowerCase()}`;
  link.target = "_blank";
  link.rel = "noopener";
  link.setAttribute("aria-label", `${rule} — ${meta.title}, открыть в справочнике`);
  return link;
}

function statusLabel(status) {
  const label = element("span", "status", statusNames[status]);
  label.dataset.status = status;
  return label;
}

function render(side, results) {
  const data = results[side];
  const other = results[side === "a" ? "b" : "a"];
  const otherSteps = new Map(other.steps.map((step) => [step.rule, step]));
  const summary = element("header", "result-title");
  summary.setAttribute("aria-live", "polite");
  summary.append(statusLabel(data.status), element("h4", null, data.title));
  for (const metric of data.metrics || []) {
    const row = element("div", "metric");
    const meter = element("meter");
    meter.max = Math.max(1, metric.scale, metric.value);
    meter.value = metric.value;
    meter.setAttribute("aria-label", metric.label);
    row.append(element("span", null, metric.label), meter, element("span", null, metric.value));
    summary.append(row);
  }
  const trace = element("ol", "trace");
  for (const step of data.steps) {
    const row = element("li", "step");
    const counterpart = otherSteps.get(step.rule);
    row.dataset.different = String(!counterpart || counterpart.outcome !== step.outcome || counterpart.detail !== step.detail);
    const top = element("div", "step-top");
    const title = step.outcome === data.title ? catalog.rules[step.rule].title : step.outcome;
    top.append(element("h4", null, title), stepLink(step.rule));
    row.append(top, statusLabel(step.status), element("p", "step-detail", step.detail));
    trace.append(row);
  }
  panels[side].result.replaceChildren(summary, trace);
}

function scheduleEvaluation() {
  const id = ++generation;
  clearTimeout(pending);
  pending = setTimeout(async () => {
    try {
      const values = snapshot();
      for (const side of sides) {
        for (const [field, { row }] of panels[side].fields) {
          row.dataset.different = String(values.a[field] !== values.b[field]);
        }
      }
      const result = await api("/api/evaluate", values);
      if (id !== generation) return;
      error();
      sides.forEach((side) => render(side, result));
    } catch (err) {
      if (id !== generation) return;
      error(err.message);
      sides.forEach((side) => panels[side].result.replaceChildren());
    }
  }, 100);
}

async function start() {
  try {
    catalog = await api("/api/catalog");
    for (const [key, spec] of Object.entries(catalog.scenarios)) {
      const button = element("button", null, spec.name);
      button.type = "button";
      button.dataset.kind = key;
      button.addEventListener("click", () => { if (key !== kind) activate(key); });
      byId("scenarios").append(button);
    }
    const requested = new URLSearchParams(location.search).get("scenario");
    activate(Object.hasOwn(catalog.scenarios, requested) ? requested : Object.keys(catalog.scenarios)[0]);
    byId("actions").hidden = false;
  } catch (err) {
    byId("scenario-title").textContent = "Сценарии недоступны";
    error(err.message);
  }
}

byId("copy").addEventListener("click", () => {
  for (const [id, { control }] of panels.a.fields) panels.b.fields.get(id).control.value = control.value;
  scheduleEvaluation();
});
byId("download").addEventListener("click", () => {
  try {
    const blob = new Blob([JSON.stringify(snapshot(), null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = element("a");
    link.href = url;
    link.download = `hoi4-ai-${kind}.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (err) {
    error(err.message);
  }
});
byId("open").addEventListener("click", () => byId("import").click());
byId("import").addEventListener("change", async (event) => {
  const control = event.currentTarget;
  const file = control.files[0];
  control.value = "";
  if (!file) return;
  try {
    if (file.size > 65536) throw new Error("Размер JSON превышает 64 КБ.");
    const values = JSON.parse(await file.text());
    await api("/api/evaluate", values);
    activate(values.kind, values);
  } catch (err) {
    error(err instanceof SyntaxError ? "Не удалось прочитать JSON сценария." : err.message);
  }
});

start();
