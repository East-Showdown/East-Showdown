"use strict";

const byId = id => document.getElementById(id);
const pair = [byId("left"), byId("right")];
const maps = [byId("aMap"), byId("bMap")];
const themes = {
  movement: [255, 165, 68],
  dig: [69, 227, 199],
};
const fields = {units: 0, dug: 1, recorded: 2, digSum: 3, moves: 4, observed: 5};
const empty = [0, 0, 0, 0, 0, 0];
const cities = [5220, 2604, 10681, 18153, 18719, 2217, 4291, 6609, 11555, 11649, 18325, 2946];
const number = new Intl.NumberFormat("ru", {maximumFractionDigits: 2});
let data, image, camera, gesture, savedProvince = "", loading = false, playback;
const finishing = new Set();

async function fetchJSON(path) {
  const response = await fetch(path);
  const payload = await response.json();
  if (!response.ok) throw Error(payload.error);
  return payload;
}
function currentIndex() {
  return Number(byId("tick").value);
}
function current() {
  return data.runs.map(run => run.timeline[currentIndex()][byId("country").value]);
}
function selectedTracks() {
  return data.runs.map(run => run.tracks[byId("country").value]);
}
function updateDivisions(preferred = byId("division").value) {
  const [left, right] = selectedTracks();
  const ids = Array.from(new Set([...Object.keys(left), ...Object.keys(right)])).sort((a, b) =>
    a.localeCompare(b, "ru", {numeric: true}));
  const select = byId("division");
  select.replaceChildren(new Option("Выбрать дивизию", ""));
  for (const id of ids) {
    const name = left[id]?.name || right[id]?.name;
    select.add(new Option(name ? `${name} · ${id}` : id, id));
  }
  if (ids.includes(preferred)) select.value = preferred;
}
function value(entry) {
  const [top, bottom] = byId("metric").value === "movement"
    ? [fields.moves, fields.observed] : [fields.dug, fields.units];
  return entry[bottom] ? entry[top] / entry[bottom] : null;
}
function formattedDate(date) {
  const [y, m, d, h] = date.split(".");
  return `${d.padStart(2, "0")}.${m.padStart(2, "0")}.${y} · ${h.padStart(2, "0")}:00`;
}
function provinceName(id) {
  const name = data.map.names?.[id];
  return name ? `${name} · №${id}` : `Провинция №${id}`;
}

function visibleProvinces() {
  return Array.from(new Set(current().flatMap(side => Object.keys(side))))
    .filter(id => data.map.loc[id]).sort((a, b) => a - b);
}
function fit() {
  const provinces = visibleProvinces();
  const map = data.map;
  if (!provinces.length) {
    camera = {x: map.w / 2, y: map.h / 2, span: map.w};
    paint();
    return;
  }
  const points = provinces.map(id => map.loc[id]);
  const x = points.map(p => p[0]).sort((a, b) => a - b);
  const y = points.map(p => p[1]).sort((a, b) => a - b);
  const trim = Math.floor(points.length * 0.035);
  const bounds = xs => [xs[trim], xs[xs.length - trim - 1]];
  const [x0, x1] = bounds(x), [y0, y1] = bounds(y);
  const aspect = maps[0].clientWidth / maps[0].clientHeight;
  camera = {x: (x0 + x1) / 2, y: (y0 + y1) / 2, span: Math.max(130, x1 - x0, (y1 - y0) * aspect) * 1.25};
  paint();
}
function transform(canvas) {
  const w = canvas.clientWidth, h = canvas.clientHeight;
  const scale = w / camera.span;
  return {w, h, scale, dx: w / 2 - camera.x * scale, dy: h / 2 - camera.y * scale};
}
function paintRoutes(ctx, tracks, project) {
  const index = currentIndex();
  const selected = byId("division").value;
  function arrow(from, to, accent) {
    if (from == null || to == null || from === to) return;
    const a = project(from), b = project(to);
    if (!a || !b) return;
    const angle = Math.atan2(b[1] - a[1], b[0] - a[0]);
    const tip = Math.min(accent ? 8 : 5, Math.hypot(b[0] - a[0], b[1] - a[1]) * 0.45);
    ctx.strokeStyle = accent ? "#fff0b5" : "rgba(255,224,157,.32)";
    ctx.lineWidth = accent ? 2.5 : 1.05;
    ctx.beginPath();
    ctx.moveTo(...a);
    ctx.lineTo(...b);
    ctx.lineTo(b[0] - tip * Math.cos(angle - 0.55), b[1] - tip * Math.sin(angle - 0.55));
    ctx.moveTo(...b);
    ctx.lineTo(b[0] - tip * Math.cos(angle + 0.55), b[1] - tip * Math.sin(angle + 0.55));
    ctx.stroke();
  }
  if (index && byId("moves").checked) {
    const seen = new Set();
    for (const track of Object.values(tracks)) {
      const from = track.at[index - 1], to = track.at[index];
      const route = from + "/" + to;
      if (!seen.has(route)) arrow(from, to, false);
      seen.add(route);
    }
  }
  const division = tracks[selected];
  const track = division?.at;
  if (!track) return;
  for (let i = 1; i <= index; i++) arrow(track[i - 1], track[i], true);
  const point = project(track[index]);
  if (point) {
    const planned = project(division.next?.[index]);
    if (planned) {
      ctx.beginPath();
      ctx.moveTo(...point);
      ctx.lineTo(...planned);
      ctx.strokeStyle = "#b6ebff";
      ctx.lineWidth = 1.7;
      ctx.setLineDash([5, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    ctx.strokeStyle = "#fff0b5";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(...point, 9, 0, 2 * Math.PI);
    ctx.stroke();
  }
}
function paint() {
  if (!camera || byId("comparison").hidden) return;
  const theme = themes[byId("metric").value].join(",");
  const rows = current();
  const tracks = selectedTracks();
  maps.forEach((canvas, side) => {
    const {w, h, scale, dx, dy} = transform(canvas);
    const pixelRatio = window.devicePixelRatio || 1;
    canvas.width = Math.round(w * pixelRatio);
    canvas.height = Math.round(h * pixelRatio);
    const ctx = canvas.getContext("2d");
    ctx.scale(pixelRatio, pixelRatio);
    ctx.drawImage(image, dx, dy, data.map.w * scale, data.map.h * scale);
    ctx.fillStyle = "rgba(14,27,32,.47)";
    ctx.fillRect(0, 0, w, h);

    const selected = data.map.loc[savedProvince];
    for (const [id, entry] of Object.entries(rows[side])) {
      const fraction = value(entry);
      const point = data.map.loc[id];
      if (fraction === null || !point) continue;
      const x = point[0] * scale + dx, y = point[1] * scale + dy;
      if (x < -15 || x > w + 15 || y < -15 || y > h + 15) continue;
      ctx.beginPath();
      ctx.arc(x, y, Math.min(10, 3 + 6 * fraction + Math.min(2, scale)), 0, 2 * Math.PI);
      ctx.fillStyle = fraction ? `rgba(${theme},${0.29 + 0.71 * fraction})` : "#3e535d";
      ctx.fill();
      ctx.strokeStyle = "#17232c";
      ctx.lineWidth = 1;
      ctx.stroke();
    }
    if (scale >= 0.25) {
      ctx.font = "600 12px system-ui";
      ctx.lineWidth = 3;
      ctx.strokeStyle = "#1c2c35";
      ctx.fillStyle = "#ecf1e4";
      for (const id of cities) {
        const point = data.map.loc[id], name = data.map.names?.[id];
        if (!point || !name) continue;
        const x = point[0] * scale + dx + 8, y = point[1] * scale + dy - 8;
        ctx.strokeText(name, x, y);
        ctx.fillText(name, x, y);
      }
    }
    paintRoutes(ctx, tracks[side], id => {
      const point = data.map.loc[id];
      return point && [point[0] * scale + dx, point[1] * scale + dy];
    });
    if (selected) {
      ctx.beginPath();
      ctx.arc(selected[0] * scale + dx, selected[1] * scale + dy, 13, 0, 2 * Math.PI);
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#fff6d7";
      ctx.stroke();
    }
  });
}
function setProvince(id) {
  savedProvince = id;
  byId("province").value = savedProvince;
  byId("details").hidden = !id;
  byId("hint").hidden = !!id;
  byId("provinceTitle").textContent = id ? provinceName(id) : "Провинция";
  if (id) {
    const [a, b] = current().map(side => side[id] || empty);
    const ratio = (top, bottom) => bottom ? `${top} из ${bottom} · ${number.format(top / bottom * 100)}%` : "—";
    const values = [
      ["Уходы из провинции / сравнения", e => ratio(e[fields.moves], e[fields.observed])],
      ["Дивизий на выбранную дату", e => e[fields.units]],
      ["С окопанностью выше нуля", e => ratio(e[fields.dug], e[fields.units])],
      ["Средняя записанная окопанность", e => e[fields.recorded] ? number.format(e[fields.digSum] / e[fields.recorded]) : "—"],
      ["Дивизий без поля окопанности", e => e[fields.units] - e[fields.recorded]],
    ];
    byId("figures").replaceChildren();
    for (const [title, get] of values) {
      const row = byId("figures").insertRow();
      for (const output of [title, get(a), get(b)]) row.insertCell().textContent = output;
    }
  }
  paint();
}
function updateFrame() {
  const i = currentIndex();
  const timestamp = formattedDate(data.dates[i]);
  byId("date").textContent = timestamp;
  byId("tick").setAttribute("aria-valuetext", timestamp);
  byId("prev").disabled = i === 0;
  byId("next").disabled = i === data.dates.length - 1;
  byId("play").disabled = data.dates.length < 2;
  const moving = byId("metric").value === "movement";
  byId("legendTitle").textContent = moving ? "Доля уходов из провинции" : "Доля дивизий с записанной окопанностью выше нуля";
  byId("legendText").textContent = moving
    ? (i ? `С ${formattedDate(data.dates[0])} по выбранный кадр. Считаются смены провинции между общими кадрами для дивизий, видимых на обеих отметках.`
      : "Для движения нужны две общие отметки. На первом кадре доступна окопанность.")
    : "Окопанность на выбранную дату. Нажмите на провинцию, чтобы увидеть числа по обоим прогонам.";
  if (byId("division").value) {
    byId("legendText").textContent += " Голубой пунктир ведёт к следующей провинции из сохранённого маршрута.";
  }
  const color = themes[byId("metric").value].join(",");
  byId("ramp").style.background = `linear-gradient(90deg, #3e535d, rgb(${color}))`;
  const provinces = visibleProvinces();
  byId("province").replaceChildren(new Option("—", ""));
  for (const id of provinces) byId("province").add(new Option(provinceName(id), id));
  setProvince(provinces.includes(savedProvince) ? savedProvince : "");
}
function zoom(canvas, multiplier, x = canvas.clientWidth / 2, y = canvas.clientHeight / 2) {
  if (!camera) return;
  const t = transform(canvas);
  const next = Math.max(45, Math.min(data.map.w * 1.5, camera.span * multiplier));
  const nextScale = t.w / next;
  camera.x += (x - t.w / 2) * (1 / t.scale - 1 / nextScale);
  camera.y += (y - t.h / 2) * (1 / t.scale - 1 / nextScale);
  camera.span = next;
  paint();
}
maps.forEach((canvas, side) => {
  canvas.addEventListener("wheel", event => {
    event.preventDefault();
    zoom(canvas, event.deltaY > 0 ? 1.2 : 1 / 1.2, event.offsetX, event.offsetY);
  }, {passive: false});
  canvas.onpointerdown = event => {
    if (!camera || event.button !== 0) return;
    gesture = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: false};
    canvas.setPointerCapture(event.pointerId);
  };
  canvas.onpointermove = event => {
    if (!gesture || gesture.id !== event.pointerId) return;
    const dx = event.clientX - gesture.x, dy = event.clientY - gesture.y;
    if (!gesture.moved && Math.hypot(dx, dy) < 4) return;
    const {scale} = transform(canvas);
    camera.x -= dx / scale;
    camera.y -= dy / scale;
    gesture = {id: event.pointerId, x: event.clientX, y: event.clientY, moved: true};
    paint();
  };
  canvas.onpointerup = event => {
    if (!gesture || gesture.id !== event.pointerId) return;
    if (!gesture.moved) {
      const box = canvas.getBoundingClientRect(), t = transform(canvas);
      let closest = "", threshold = 16;
      for (const [id, entry] of Object.entries(current()[side])) {
        const p = data.map.loc[id];
        if (!p || value(entry) === null) continue;
        const distance = Math.hypot(p[0] * t.scale + t.dx - (event.clientX - box.left),
                                    p[1] * t.scale + t.dy - (event.clientY - box.top));
        if (distance < threshold) {
          closest = id;
          threshold = distance;
        }
      }
      if (closest) setProvince(closest);
    }
    gesture = null;
  };
  canvas.onpointercancel = () => {gesture = null;};
});

function stopPlayback() {
  clearInterval(playback);
  playback = undefined;
  byId("play").textContent = "▶ Воспроизвести";
}
byId("tick").oninput = () => {byId("follow").checked = false; updateFrame();};
byId("country").onchange = () => {updateDivisions(); updateFrame(); fit();};
byId("metric").onchange = updateFrame;
byId("province").onchange = event => setProvince(event.target.value);
byId("moves").onchange = paint;
byId("division").onchange = updateFrame;
byId("follow").onchange = () => {
  if (byId("follow").checked) {
    stopPlayback();
    byId("tick").value = data.dates.length - 1;
    updateFrame();
  }
};
byId("fit").onclick = fit;
byId("in").onclick = () => zoom(maps[0], 0.8);
byId("out").onclick = () => zoom(maps[0], 1.25);
function step(delta) {
  byId("follow").checked = false;
  byId("tick").value = currentIndex() + delta;
  updateFrame();
}
byId("prev").onclick = () => step(-1);
byId("next").onclick = () => step(1);
byId("play").onclick = () => {
  if (playback) return stopPlayback();
  byId("follow").checked = false;
  if (currentIndex() === data.dates.length - 1) byId("tick").value = 0;
  updateFrame();
  byId("play").textContent = "Пауза";
  playback = setInterval(() => {
    if (currentIndex() === data.dates.length - 1) stopPlayback();
    else step(1);
  }, 850);
};
new ResizeObserver(paint).observe(byId("comparison"));

function showRuns() {
  for (const [i, id] of ["a", "b"].entries()) {
    const run = data.runs[i];
    byId(id + "Name").textContent = `${i ? "B" : "A"} · ${run.name}` +
      (run.repeat ? ` · повтор ${run.repeat}` : "") + (run.active ? " · идёт прогон" : "");
    if (run.partial) byId(id + "Name").textContent += " · частичная запись";
    const button = byId(id + "Finish");
    button.hidden = !run.active || !run.continuous;
    button.disabled = finishing.has(run.id);
    button.onclick = async () => {
      finishing.add(run.id);
      button.disabled = true;
      button.textContent = "Сохраняю…";
      try {
        const [series, key] = run.id.split("/");
        const response = await fetch("/api/series/finish", {method:"POST", headers:{"Content-Type":"application/json"},
          body:JSON.stringify({series,run:key})});
        if (!response.ok) throw Error((await response.json()).error);
      } catch (error) {
        finishing.delete(run.id);
        button.disabled = false;
        button.textContent = `Завершить прогон ${i ? "B" : "A"}`;
        byId("message").textContent = error.message;
      }
    };
    button.textContent = button.disabled ? "Сохраняю…" : `Завершить прогон ${i ? "B" : "A"}`;
  }
  const active = data.runs.find(run => run.active);
  const lastCommon = data.dates.at(-1);
  byId("message").textContent = active && lastCommon && active.date !== lastCommon
    ? `Текущий прогон дошёл до ${formattedDate(active.date)}. Последняя общая дата — ${formattedDate(lastCommon)}.`
    : "";
}

function showComparison(previousDate, resetControls = false) {
  if (!data.dates.length) {
    byId("comparison").hidden = true;
    byId("message").textContent = data.runs.some(run => run.active)
      ? "Пока нет общей даты. Сравнение откроется после появления совпадающего кадра."
      : "У этих прогонов нет кадров на одинаковую дату и час.";
    return;
  }
  const firstDisplay = byId("comparison").hidden;
  if (resetControls || firstDisplay) {
    byId("country").replaceChildren(...data.tags.map(tag => new Option(tag, tag)));
    byId("metric").value = data.dates.length > 1 ? "movement" : "dig";
  }
  byId("tick").max = data.dates.length - 1;
  const index = data.dates.indexOf(previousDate);
  byId("tick").value = byId("follow").checked || index < 0 ? data.dates.length - 1 : index;
  showRuns();
  updateDivisions(resetControls ? "" : byId("division").value);
  byId("comparison").hidden = false;
  updateFrame();
  if (firstDisplay) fit();
}

async function load() {
  const status = byId("message");
  byId("load").disabled = true;
  pair.forEach(select => {select.disabled = true;});
  status.textContent = "Сопоставляю карты и даты…";
  byId("comparison").hidden = true;
  camera = null;
  data = null;
  loading = true;
  stopPlayback();
  try {
    const params = new URLSearchParams({left: pair[0].value, right: pair[1].value});
    const response = await fetchJSON("/api/compare?" + params);
    const mapImage = new Image();
    mapImage.src = "data:image/png;base64," + response.map.image;
    await mapImage.decode();
    data = response;
    image = mapImage;
    savedProvince = "";
    showComparison(null, true);
    history.replaceState(null, "", "/compare?" + params);
  } catch (error) {
    status.textContent = error.message;
  } finally {
    loading = false;
    pair.forEach(select => {select.disabled = false;});
    byId("load").disabled = false;
  }
}
async function refreshLive() {
  if (loading || !data?.runs.some(run => run.active)) return;
  loading = true;
  const pairKey = data.runs.map(run => run.id).join(",");
  try {
    const runs = await fetchJSON("/api/compare/runs");
    const changed = data.runs.some(run => {
      const latest = runs.find(entry => entry.id === run.id);
      return latest && (latest.count !== run.count || latest.active !== run.active);
    });
    if (!changed) return;
    const [left, right] = data.runs.map(run => run.id);
    const response = await fetchJSON("/api/compare?" + new URLSearchParams({left,right,map:"0"}));
    if (pairKey !== data?.runs.map(run => run.id).join(",")) return;
    const oldDate = data.dates[currentIndex()];
    data = {...response, map: data.map};
    showComparison(oldDate);
  } catch (error) {
    byId("message").textContent = error.message;
  } finally {
    loading = false;
  }
}
setInterval(refreshLive, 5000);
byId("form").onsubmit = event => {event.preventDefault(); load();};
(async () => {
  const runs = await fetchJSON("/api/compare/runs");
  if (runs.length < 2) {
    byId("message").textContent = "Для сравнения нужны два завершённых прогона.";
    return;
  }
  const groups = new Map();
  for (const run of runs) {
    if (!groups.has(run.series)) groups.set(run.series, []);
    groups.get(run.series).push(run);
  }
  for (const select of pair) {
    for (const [series, group] of groups) {
      const options = document.createElement("optgroup");
      options.label = /^\d{14}[0-9a-f]{6}$/.test(series)
        ? `Серия от ${series.slice(6, 8)}.${series.slice(4, 6)}.${series.slice(0, 4)} · ${series.slice(8, 10)}:${series.slice(10, 12)}`
        : series;
      for (const run of group) {
        const repeat = run.repeat ? ` · повтор ${run.repeat}` : "";
        const active = run.active ? " · идёт прогон" : "";
        const cadence = ({hourly:" · почасовой",monthly:" · ежемесячный",forward:" · перемотка"})[run.cadence] || "";
        options.append(new Option(`${run.name}${repeat} · ${formattedDate(run.date).split(" · ")[0]} · кадров ${run.count}${cadence}${active}`, run.id));
      }
      select.append(options);
    }
  }
  const query = new URLSearchParams(location.search);
  const group = groups.get(query.get("series")) || Array.from(groups.values())
    .find(g => g.filter(run => run.count > 1).length > 1)?.filter(run => run.count > 1) || runs;
  const requestedLeft = query.get("left"), requestedRight = query.get("right");
  pair[0].value = runs.some(run => run.id === requestedLeft) ? requestedLeft : group[0].id;
  const alternatives = [...group, ...runs].filter(run => run.id !== pair[0].value);
  const first = runs.find(run => run.id === pair[0].value);
  const fallback = alternatives.find(run => run.cadence === first.cadence) || alternatives[0];
  pair[1].value = runs.some(run => run.id === requestedRight) ? requestedRight : fallback.id;
  await load();
})().catch(error => {byId("message").textContent = error.message;});
