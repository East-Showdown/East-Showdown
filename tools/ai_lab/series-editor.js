"use strict";
const byId = id => document.getElementById(id);
const form = byId("form");
const fields = form.elements;
const variants = byId("variants");
const counts = ["repeats", "timeout_seconds"];
const dates = ["after", "end"];
const draftKey = "hoi4-series-editor-v1";
let allowedKeys, starts, seedName, defaults, submitting = false;

function dateInput(value) {
  return value.split(".").map((part, i) => part.padStart(i ? 2 : 4, "0")).join("-");
}
function addDefine(card, key = "", value = "") {
  const row = byId("defineTemplate").content.firstElementChild.cloneNode(true);
  row.querySelector(".key").value = key;
  row.querySelector(".value").value = value;
  card.querySelector(".defines").append(row);
  return row;
}
function newName(base) {
  const names = new Set(Array.from(variants.querySelectorAll(".variantName"), input => input.value));
  let name = base;
  for (let i = 2; names.has(name); i++) name = base + " " + i;
  return name;
}
function addVariant(data = {}) {
  const card = byId("variantTemplate").content.firstElementChild.cloneNode(true);
  card.querySelector(".variantName").value = data.name ?? newName("Вариант");
  for (const input of card.querySelectorAll("[data-key]")) input.value = data.front_control?.[input.dataset.key] ?? "";
  for (const [key, value] of Object.entries(data.defines ?? {})) addDefine(card, key, value);
  variants.append(card);
  return card;
}
function readVariant(card, validate) {
  const name = card.querySelector(".variantName").value.trim();
  const defines = Object.create(null), front_control = {};
  for (const row of card.querySelectorAll(".define")) {
    const key = row.querySelector(".key").value.trim(), input = row.querySelector(".value");
    if (validate && (!allowedKeys.has(key) || key in defines)) {
      throw Error(key in defines ? "Настройка указана дважды в одном варианте." : "Выберите числовую настройку из списка NDefines.");
    }
    defines[key] = input.value === "" ? "" : Number(input.value);
  }
  for (const input of card.querySelectorAll("[data-key]")) {
    if (input.value !== "") front_control[input.dataset.key] = input.type === "number" ? Number(input.value) : input.value;
  }
  return {name, defines, front_control};
}
function configuration(validate) {
  const result = {};
  for (const key of counts) result[key] = Number(fields[key].value);
  for (const key of dates) result[key] = fields[key].value.split("-").map(Number).join(".");
  if (fields.duration.value === "manual") result.end = null;
  for (const key of ["country","target"]) result[key] = fields[key].value.toUpperCase();
  result.bookmark = fields.bookmark.value;
  result.cadence = fields.cadence.value;
  result.variants = Array.from(variants.children, c => readVariant(c, validate));
  return result;
}
function update() {
  const total = Number(fields.repeats.value) * variants.childElementCount;
  fields.repeats.max = Math.floor(10000 / variants.childElementCount);
  fields.end.disabled = fields.duration.value === "manual";
  fields.end.closest("label").hidden = fields.end.disabled;
  const monthly = fields.cadence.value === "monthly";
  const forward = fields.cadence.value === "forward";
  fields.cadence.setCustomValidity(forward && fields.end.disabled ? "Для перемотки задайте дату окончания." : "");
  fields.end.setCustomValidity(monthly && !fields.end.disabled && fields.end.value && !fields.end.value.endsWith("-01")
    ? "Выберите первое число месяца." : "");
  byId("total").textContent = "Всего прогонов: " + total;
  if (fields.bookmark.value) {
    byId("seed").textContent = total > 1 ?
      "Игра создаст общий исходный сейв на первом суточном автосохранении." :
      "Новая партия.";
  } else {
    byId("seed").textContent = "Исходный сейв · " + seedName;
  }
  if (monthly) byId("seed").textContent += " Кадры записываются первого числа. Для полного 2022 года выберите 1 января 2023 года и тайм-аут с запасом, например 1800 секунд.";
  if (forward) byId("seed").textContent += " Игра пропустит запись промежуточных кадров, но сохранит последние дни. Для перемотки нужна дата окончания. Для годовой проверки увеличьте тайм-аут, например до 1800 секунд.";
  for (const b of variants.querySelectorAll('[data-act="remove"]')) b.disabled = variants.childElementCount === 1;
  byId("error").textContent = "";
  // Persist completed fields; a partially typed define row stays in the current form.
  try { if (form.checkValidity()) sessionStorage.setItem(draftKey, JSON.stringify(configuration(true))); } catch {}
}
function fill(data) {
  variants.replaceChildren();
  for (const key of ["country","target",...counts]) fields[key].value = data[key];
  fields.duration.value = data.end === null ? "manual" : "date";
  fields.cadence.value = data.cadence ?? "daily";
  for (const key of dates) fields[key].value = dateInput(data[key] ?? defaults[key]);
  fields.bookmark.value = data.bookmark;
  data.variants.forEach(addVariant);
}
variants.onclick = event => {
  const button = event.target.closest("[data-act]");
  if (!button) return;
  const card = button.closest("article");
  switch (button.dataset.act) {
    case "copy": {
      const data = readVariant(card, false);
      data.name = newName(data.name + " · копия");
      card.after(addVariant(data)); break;
    }
    case "remove": card.remove(); break;
    case "define": addDefine(card).querySelector("input").focus(); break;
    case "drop": button.closest(".define").remove(); break;
  }
  update();
};
byId("addVariant").onclick = () => {addVariant().querySelector("input").focus();update();};
form.oninput = update;
function alignMonth() {
  if (fields.cadence.value !== "monthly" || !fields.end.value || fields.end.value.endsWith("-01")) return;
  const date = new Date(fields.end.value);
  date.setUTCMonth(date.getUTCMonth() + 1, 1);
  fields.end.value = date.toISOString().slice(0, 10);
}
fields.cadence.onchange = () => { alignMonth(); update(); };
fields.bookmark.onchange = () => {
  const start = starts[fields.bookmark.value];
  if (start) {
    fields.after.value = dateInput(start);
    const end = new Date(fields.after.value);
    end.setUTCDate(end.getUTCDate() + 4);
    fields.end.value = end.toISOString().slice(0, 10);
  } else {
    for (const key of dates) fields[key].value = dateInput(defaults[key]);
  }
  alignMonth();
  update();
};
form.onsubmit = async event => {
  event.preventDefault();
  if (submitting) return;
  try {
    const body = JSON.stringify(configuration(true));
    submitting = true; byId("start").disabled = true;
    byId("start").textContent = "Запуск…";
    const response = await fetch("/api/series/start",{method:"POST",headers:{"Content-Type":"application/json"},body});
    const data = await response.json();
    if (!response.ok) throw Error(data.error);
    location.assign(data.url);
  } catch (error) {
    submitting = false; byId("start").disabled = false;
    byId("start").textContent = "Запустить серию"; byId("error").textContent = error.message;
  }
};
window.addEventListener("pageshow", () => {
  submitting = false; byId("start").disabled = false; byId("start").textContent = "Запустить серию";
});
(async () => {
  const response = await fetch("/api/series/options");
  const data = await response.json();
  if (!response.ok) throw Error(data.error);
  allowedKeys = new Set(data.defines);
  const options = document.createDocumentFragment();
  for (const key of data.defines) options.append(new Option(key, key));
  byId("keys").append(options);
  starts = data.bookmarks;
  seedName = data.seed;
  defaults = data.settings;
  for (const [id, date] of Object.entries(starts)) {
    const formatted = dateInput(date).split("-").reverse().join(".");
    fields.bookmark.add(new Option("Новая партия · " + formatted, id));
  }
  if (seedName) fields.bookmark.add(new Option("Продолжить из готового сейва", ""));
  fill(data.settings);
  try {
    const draft = JSON.parse(sessionStorage.getItem(draftKey));
    if (draft?.variants?.length) {
      const bookmark = draft.bookmark;
      fill({...draft, bookmark: (bookmark in starts || bookmark === "" && seedName) ?
        bookmark : data.settings.bookmark});
    }
  } catch { fill(data.settings); }
  if (new URLSearchParams(location.search).get("duration") === "manual") fields.duration.value = "manual";
  const cadence = new URLSearchParams(location.search).get("cadence");
  if (["hourly","daily","monthly","forward"].includes(cadence)) {
    fields.cadence.value = cadence;
    alignMonth();
  }
  for (const id of data.recent) {
    const a = document.createElement("a"), li = document.createElement("li");
    a.href = "/runs/" + id + "/index.html";
    a.textContent = id.slice(6,8)+"."+id.slice(4,6)+"."+id.slice(0,4)+" · "+id.slice(8,10)+":"+id.slice(10,12)+":"+id.slice(12,14);
    li.append(a); byId("recent").append(li);
  }
  byId("history").hidden = !data.recent.length;
  byId("inputs").disabled = false; update();
})().catch(error => byId("error").textContent = error.message);
