// Sage: demo screen. Talks only to the endpoints in docs/API.md.
const $ = (s, root = document) => root.querySelector(s);
const CAL_NAMES = {}; // filled from /api/sources, the single source-color mapping
let SOURCES = {};
const CAT_NAMES = { reply_needed: "Reply needed", scheduling: "Scheduling", fyi: "For your information" };
const calColor = (c) => getComputedStyle(document.documentElement).getPropertyValue(`--cal-${c}`).trim() || "#888";

let today = null, current = null, aiOn = false, userName = "";
let calView = "day", calRequest = 0, dataRange = null;
const chatHistory = [];

async function api(path, opts = {}) {
  const r = await fetch(path, {
    method: opts.method || (opts.body ? "POST" : "GET"),
    headers: opts.body !== undefined ? { "Content-Type": "application/json" } : {},
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.message || data.detail || `Something went wrong (${r.status}).`);
  return data;
}
const post = (path, body = {}) => api(path, { method: "POST", body });

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const tz = { timeZone: "America/New_York" };
const timeOf = (iso) => new Date(iso).toLocaleTimeString("en-US", { hour: "numeric", minute: "2-digit", ...tz });
const dateLabel = (d) => new Date(d + "T12:00:00").toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric" });
const whenLabel = (iso) => new Date(iso).toLocaleString("en-US", { weekday: "short", month: "short", day: "numeric", hour: "numeric", minute: "2-digit", ...tz });
const shortDate = (iso) => new Date(iso).toLocaleDateString("en-US", { month: "short", day: "numeric", ...tz });
const addDays = (d, n) => { const x = new Date(d + "T12:00:00"); x.setDate(x.getDate() + n); return x.toISOString().slice(0, 10); };
const tags = (cals) => cals.map((c) => `<span class="tag" style="background:${calColor(c)}">${esc(CAL_NAMES[c] || c)}</span>`).join("");
const mins = (m) => (m >= 60 ? `${Math.floor(m / 60)} hr${m % 60 ? ` ${m % 60} min` : ""}` : `${m} min`);
const urgentTag = (t) => (t && t.urgent ? '<span class="urgent">Urgent</span>' : "");

async function busy(btn, label, fn) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = label;
  try { return await fn(); } finally { btn.disabled = false; btn.textContent = old; }
}
function showError(container, err) {
  const d = document.createElement("div"); d.className = "card err"; d.textContent = err.message;
  container.prepend(d); setTimeout(() => d.remove(), 8000);
}

// ------------------------------------------------------------------ tabs
function show(tab) {
  document.querySelectorAll(".tab").forEach((s) => (s.hidden = s.id !== `tab-${tab}`));
  document.querySelectorAll(".tabs button").forEach((b) =>
    b.setAttribute("aria-selected", String(b.dataset.tab === tab || (tab === "email" && b.dataset.tab === "inbox"))));
  window.scrollTo(0, 0);
  if (tab === "today") { loadBriefing(); loadPending(); }
  if (tab === "followups") loadFollowups();
  if (tab === "inbox") loadInbox();
}
document.querySelectorAll(".tabs button").forEach((b, index, buttons) => {
  b.addEventListener("click", () => show(b.dataset.tab));
  b.addEventListener("keydown", (ev) => {
    const delta = ev.key === "ArrowRight" ? 1 : ev.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    ev.preventDefault();
    const next = buttons[(index + delta + buttons.length) % buttons.length];
    next.focus(); show(next.dataset.tab);
  });
});
// Keep the chat composer above the phone keyboard; hide bottom tabs while typing.
function syncKeyboardLayout() {
  const viewport = window.visualViewport;
  const editing = document.activeElement?.matches("input:not([type=radio]), textarea");
  const occlusion = viewport ? Math.max(0, window.innerHeight - viewport.height - viewport.offsetTop) : 0;
  const keyboardOpen = !!editing && occlusion > 150;
  document.body.classList.toggle("keyboard-open", keyboardOpen);
  document.documentElement.style.setProperty("--keyboard-offset", keyboardOpen ? `${occlusion}px` : "0px");
}
window.visualViewport?.addEventListener("resize", syncKeyboardLayout);
window.visualViewport?.addEventListener("scroll", syncKeyboardLayout);
document.addEventListener("focusin", syncKeyboardLayout);
document.addEventListener("focusout", () => requestAnimationFrame(syncKeyboardLayout));

// ------------------------------------------------------------------ approval cards (shared)
function renderAction(a, container, onDone) {
  const card = document.createElement("div");
  card.className = "card approval";
  const p = a.payload;
  if (a.type === "send_email") {
    card.innerHTML = `<div class="label">Waiting for your OK · email</div>
      <h4>To ${esc(p.to)}</h4>
      <input class="subj" value="${esc(p.subject)}" aria-label="Subject">
      <textarea aria-label="Email text">${esc(p.body)}</textarea>
      <div class="btnrow"><button class="primary go">Approve &amp; send</button><button class="secondary no">Discard</button></div>`;
  } else if (a.type === "block_time") {
    const calOptions = (sel) => p.calendars.map((c) => `<option value="${esc(c)}" ${c === sel ? "selected" : ""}>${esc(CAL_NAMES[c] || c)}</option>`).join("");
    const row = (b) => `<fieldset class="block${b.check ? " check" : ""}">
        ${b.check ? '<p class="checknote">Check this one against your paper. If I read it wrong, fix it by hand.</p>' : ""}
        <label class="keep"><input type="checkbox" ${b.keep === false ? "" : "checked"}> Add</label>
        <input type="date" value="${esc(b.date || "")}" aria-label="Date">
        <input type="time" value="${esc(b.start || "")}" aria-label="Start time">
        <input type="time" value="${esc(b.end || "")}" aria-label="End time">
        <select aria-label="Calendar">${calOptions(b.calendar)}</select></fieldset>`;
    card.innerHTML = `<div class="label">Waiting for your OK · calendar</div>
      <h4>Busy times from your paper schedule</h4>
      <p class="muted">Each one goes on your calendar as Import from uploaded photo. Uncheck any you don't want.</p>
      <div class="blocks">${p.blocks.map(row).join("")}</div>
      <button type="button" class="secondary addblock">+ Add a time by hand</button>
      <div class="btnrow"><button class="primary go">Add to calendar</button><button class="secondary no">Discard</button></div>`;
    $(".addblock", card).addEventListener("click", () => {
      $(".blocks", card).insertAdjacentHTML("beforeend", row({ calendar: p.calendars[0] }));
      $(".blocks fieldset:last-child input[type=date]", card).focus();
    });
  } else {
    const opts = p.options.length
      ? p.options.map((o, i) => `<label class="opt"><input type="radio" name="opt-${a.id}" value="${i}" ${i === 0 ? "checked" : ""}>
          <span><strong>${whenLabel(o.start)}</strong> – ${timeOf(o.end)}<br><span class="muted">${esc(o.why)}</span></span></label>`).join("")
      : `<p class="muted">No free time found in that window. Try asking Sage for another day.</p>`;
    card.innerHTML = `<div class="label">Waiting for your OK · calendar</div>
      <h4>${esc(p.title)}</h4>
      <div class="muted">${mins(p.minutes || 30)} · ${tags([p.calendar])}${p.attendees && p.attendees.length ? " · with " + esc(p.attendees.join(", ")) : ""}</div>
      ${opts}
      <div class="btnrow">${p.options.length ? '<button class="primary go">Approve booking</button>' : ""}<button class="secondary no">Discard</button></div>`;
  }
  const go = $(".go", card), no = $(".no", card);
  if (go) go.addEventListener("click", () => busy(go, "Working…", async () => {
    try {
      let body = {};
      if (a.type === "send_email") {
        await api(`/api/actions/${a.id}`, { method: "PATCH", body: { subject: $(".subj", card).value, body: $("textarea", card).value } });
      } else if (a.type === "block_time") {
        const blocks = [...card.querySelectorAll("fieldset.block")].map((f) => {
          const [day, start, end] = f.querySelectorAll("input:not([type=checkbox])");
          return { date: day.value || null, start: start.value || null, end: end.value || null,
            calendar: $("select", f).value, keep: $(".keep input", f).checked };
        });
        await api(`/api/actions/${a.id}`, { method: "PATCH", body: { blocks } });
      } else {
        body = { choice: Number(($(`input[name="opt-${a.id}"]:checked`, card) || {}).value || 0) };
      }
      await post(`/api/actions/${a.id}/approve`, body);
      card.className = "card done";
      card.innerHTML = a.type === "send_email" ? "✓ Sent (simulated). Marked as replied."
        : a.type === "block_time" ? "✓ Added to your calendar as Import from uploaded photo." : "✓ Booked. It's on your calendar now.";
      onDone && onDone();
    } catch (e) { showError(card, e); }
  }));
  no.addEventListener("click", async () => {
    await post(`/api/actions/${a.id}/reject`);
    card.className = "card"; card.innerHTML = '<span class="muted">Discarded.</span>';
    onDone && onDone();
  });
  container.appendChild(card);
  return card;
}

async function loadPending() {
  const { actions } = await api("/api/actions");
  const box = $("#pending"); box.innerHTML = "";
  if (actions.length) {
    box.insertAdjacentHTML("beforeend", `<h2>Waiting for your OK (${actions.length})</h2>`);
    actions.forEach((a) => renderAction(a, box, () => { loadBriefing(); }));
  }
}

// ------------------------------------------------------------------ today
const titles = (events) => events.map((e) => esc(e.title)).join(" and ");

// The greeting's next-event line, built from the same live status the agenda uses.
function nowAndNext(b) {
  const now = b.in_progress.length
    ? `Now: ${titles(b.in_progress)}${b.in_progress.length === 1 ? ` until ${timeOf(b.in_progress[0].end)}` : ""}. ` : "";
  if (b.up_next.length) return `${now}Next: ${titles(b.up_next)} at ${timeOf(b.up_next[0].start)}.`;
  if (now) return `${now}Nothing else after that today.`;
  return b.counts.appointments ? "No more events today." : "";
}

async function loadBriefing() {
  const b = await api("/api/briefing");
  const line = nowAndNext(b);
  $("#briefing").innerHTML = `${esc(b.greeting)}${userName ? `, ${esc(userName)}` : ""}. ${esc(b.text).replace(/(\d+ [a-z ]+?)(?=[,.(])/g, "<b>$1</b>")}` +
    (line ? `<br><span class="muted">${line}</span>` : "") +
    (!b.emails_sorted && aiOn ? `<br><span class="muted">Your inbox hasn't been sorted yet. Open Inbox to sort it.</span>` : "");
  clockNow = b.now;
  scheduleLiveRefresh(b);
  return b;
}

// ------------------------------------------------------------------ live status
// The server owns the clock. It says when the next status change happens (an event
// starting or ending, or midnight), and the page re-checks then and on returning to the foreground.
let liveTimer = null;
function scheduleLiveRefresh(b) {
  clearTimeout(liveTimer);
  const wait = new Date(b.refresh_at) - new Date(b.now);
  liveTimer = setTimeout(refreshLive, Math.min(Math.max(wait, 0), 5 * 60 * 1000) + 500);
}
async function refreshLive() {
  let b;
  try { b = await loadBriefing(); } catch (err) { console.error(err); liveTimer = setTimeout(refreshLive, 60 * 1000); return; }
  const newToday = b.now.slice(0, 10);
  if (newToday !== today) {
    const followToday = current === today;
    today = newToday; stripStart = null;
    if (followToday) current = today;
    renderCalendar();
  } else if (calView === "day" && current === today) {
    loadDay(today, { live: true });
  }
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && today) { refreshLive(); tickClock(); } });
window.addEventListener("pageshow", (ev) => { if (ev.persisted && today) { refreshLive(); tickClock(); } });

const STATUS_PILLS = {
  up_next: '<span class="nextpill"><span class="pill-long">Up next</span><span class="pill-short">Next</span></span>',
  in_progress: '<span class="nextpill nowpill"><span class="pill-long">In progress</span><span class="pill-short">Now</span></span>',
};
function applyLiveStatus(v) {
  const byId = Object.fromEntries(v.events.map((e) => [e.id, e.status]));
  document.querySelectorAll("#timeline .event").forEach((el) => {
    const status = byId[el.dataset.id];
    el.classList.toggle("next", status === "up_next");
    el.classList.toggle("now", status === "in_progress");
    $(".status", el).innerHTML = STATUS_PILLS[status] || "";
  });
  $("#agendaNote").hidden = !(v.is_today && v.events.length && !v.up_next.length && !v.in_progress.length);
}

const srcLabels = (cals) => cals.map((c) => `<span class="src" style="--c:${calColor(c)}">${esc(CAL_NAMES[c] || c)}</span>`).join("");

async function loadDay(day, { live = false } = {}) {
  const request = live ? calRequest : ++calRequest;
  if (!live) { current = day; syncCalChrome(); }
  const v = await api(`/api/calendar/day?date=${day}`);
  if (request !== calRequest || current !== day || calView !== "day") return;
  clockNow = v.now || clockNow;
  if (live && [...document.querySelectorAll("#timeline .event")].map((el) => el.dataset.id).join() === v.events.map((e) => e.id).join()) {
    applyLiveStatus(v); drawNowLines();
    return;
  }
  dayData = { day, events: Object.fromEntries(v.events.map((e) => [e.id, e])), conflicts: v.conflicts };
  $("#conflicts").innerHTML = v.conflicts.map((c) =>
    `<div class="agenda-note warn"><span aria-hidden="true">⚠️</span><span><strong>Overlap:</strong> ${esc(c.a.title)} (${timeOf(c.a.start)}) and ${esc(c.b.title)} (${timeOf(c.b.start)}) overlap.</span></div>`).join("");
  $("#allDay").innerHTML = v.all_day.map((e) =>
    `<div class="allday-item" style="--c:${calColor(e.calendars[0])}"><span class="allday-label">All day</span><strong>${esc(e.title)}</strong>${srcLabels(e.calendars)}</div>`).join("");
  const free = v.free_slots.filter((f) => f.minutes >= 30);
  $("#agendaNote").hidden = true;
  if (!v.events.length && !v.all_day.length) {
    const outside = dataRange && (day < dataRange.start || day > dataRange.end);
    const open = free.length === 1 ? ` You're free from ${timeOf(free[0].start)} to ${timeOf(free[0].end)}.` : "";
    $("#timeline").innerHTML = `<div class="agenda-empty"><span class="empty-icon" aria-hidden="true">✿</span>
      <h3>Nothing scheduled</h3><p>${outside
        ? `This prototype's simulated calendars only have appointments from ${dateLabel(dataRange.start)} to ${dateLabel(dataRange.end)}, 2026, so there's nothing to show for ${dateLabel(day)}.`
        : `No appointments on any of your calendars for ${dateLabel(day)}.${open}`}</p></div>`;
    return;
  }
  renderDayGrid(day, v.events, free, v.conflicts);
  applyLiveStatus(v);
  drawNowLines();
}

// ------------------------------------------------------------------ day time grid
// One vertical scale (DAY_HOUR_PX per hour) for events, open time, and the current-time line.
const DAY_HOUR_PX = 80;
let dayData = { day: null, events: {}, conflicts: [] };
let clockNow = null, clockTimer = null;

const clockIcon = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>';
function timeRange(start, end) {
  const [s, sp] = timeOf(start).split(" "), [e, ep] = timeOf(end).split(" ");
  return sp === ep ? `${s}–${e} ${ep}` : `${s} ${sp}–${e} ${ep}`;
}
// Minutes from midnight of `day`, clipped to that day so overnight events still fit.
const minutesOn = (iso, day) => (etDay(iso) < day ? 0 : etDay(iso) > day ? 24 * 60 : etMinutes(iso));
const overlapsOf = (id) => dayData.conflicts.filter((c) => c.a.id === id || c.b.id === id).map((c) => (c.a.id === id ? c.b : c.a));

function hourRange(spans, nowMinutes) {
  const marks = nowMinutes == null ? [] : [nowMinutes];
  return [
    Math.min(8, ...spans.map((t) => Math.floor(t.start / 60)), ...marks.map((m) => Math.floor(m / 60))),
    Math.max(18, ...spans.map((t) => Math.ceil(t.end / 60)), ...marks.map((m) => Math.floor(m / 60) + 1)),
  ];
}

function renderDayGrid(day, events, free, conflicts) {
  const spans = events.map((e) => {
    const start = minutesOn(e.start, day);
    return { e, start, end: Math.max(minutesOn(e.end, day), start + 15) };
  });
  const nowMin = clockNow && etDay(clockNow) === day ? etMinutes(clockNow) : null;
  const [first, last] = hourRange(spans, nowMin);
  const y = (m) => (m - first * 60) * DAY_HOUR_PX / 60;
  const clashIds = new Set(conflicts.flatMap((c) => [c.a.id, c.b.id]));
  const hours = Array.from({ length: last - first + 1 }, (_, i) =>
    `<span class="dg-hour" style="top:${i * DAY_HOUR_PX}px">${hourLabel((first + i) % 24)}</span>`).join("");
  const openBlocks = free.map((f) => {
    const s = minutesOn(f.start, day), en = minutesOn(f.end, day);
    return `<div class="dg-free" style="top:${y(s)}px;height:${y(en) - y(s)}px"><span><b>Open</b> ${timeRange(f.start, f.end)} · ${mins(f.minutes)}</span></div>`;
  }).join("");
  layoutColumns(spans);
  // Let an event widen into neighbouring columns that are free for its whole time range.
  for (const t of spans) {
    t.span = 1;
    while (t.col + t.span < t.cols && !spans.some((o) => o.col === t.col + t.span && o.start < t.end && t.start < o.end)) t.span++;
  }
  const cards = spans.map((t) => {
    const { e } = t, minutes = t.end - t.start, clash = clashIds.has(e.id);
    const size = minutes < 40 ? " is-short" : minutes < 70 ? " is-medium" : "";
    const hidden = [e.location, e.attendees.length ? `with ${e.attendees.join(", ")}` : "",
      clash ? `overlaps ${overlapsOf(e.id).map((o) => o.title).join(", ")}` : "", "show details"].filter(Boolean).join(", ");
    return `<button type="button" class="event dg-event${size}${t.span < t.cols ? " is-split" : ""}${clash ? " has-conflict" : ""}" data-id="${esc(e.id)}"
      style="--c:${calColor(e.calendars[0])};top:${y(t.start) + 1}px;height:${y(t.end) - y(t.start) - 2}px;left:calc(${t.col * 100 / t.cols}% + 4px);width:calc(${t.span * 100 / t.cols}% - 6px)">
      <span class="event-top"><span class="title">${esc(e.title)}</span><span class="status" aria-live="polite"></span></span>
      <span class="event-time">${clockIcon}${timeRange(e.start, e.end)}</span>
      <span class="event-foot">${srcLabels(e.calendars)}</span>
      ${clash ? '<span class="conflict-flag" aria-hidden="true" title="Overlaps another event">⚠</span>' : ""}
      <span class="visually-hidden">, ${esc(hidden)}</span>
    </button>`;
  }).join("");
  $("#timeline").innerHTML = `<div class="daygrid" data-day="${day}" data-first="${first}" data-last="${last}" style="--hour:${DAY_HOUR_PX}px;--hours:${last - first}">
    <div class="dg-axis" aria-hidden="true">${hours}</div>
    <div class="dg-col">${openBlocks}${cards}</div>
  </div>`;
  $("#timeline").querySelectorAll(".dg-event").forEach((b) => b.addEventListener("click", () => openEventSheet(b.dataset.id)));
}

// ------------------------------------------------------------------ current-time line
// Uses the server clock (same as Up Next), re-read at least once a minute.
function drawNowLines() {
  document.querySelectorAll(".now-line, .now-label").forEach((n) => n.remove());
  if (!clockNow) return;
  const day = etDay(clockNow), minute = etMinutes(clockNow), label = timeOf(clockNow);
  const place = (grid, col, axis, hourPx) => {
    const first = Number(grid.dataset.first), last = Number(grid.dataset.last);
    if (minute < first * 60 || minute > last * 60) return false;
    const top = (minute - first * 60) * hourPx / 60;
    col.insertAdjacentHTML("beforeend", `<div class="now-line" style="top:${top}px" aria-hidden="true"></div>`);
    axis.insertAdjacentHTML("beforeend", `<span class="now-label" style="top:${top}px"><span class="visually-hidden">Current time </span>${label}</span>`);
    return true;
  };
  if (calView === "day" && current === day) {
    const grid = $("#timeline .daygrid");
    if (grid && !place(grid, $(".dg-col", grid), $(".dg-axis", grid), DAY_HOUR_PX)) loadDay(current);
  } else if (calView === "week") {
    const grid = $("#week .week"), col = grid && $(`.wk-col[data-col-date="${day}"]`, grid);
    if (col && !place(grid, col, $(".wk-hours", grid), HOUR_PX)) loadWeek(current);
  }
}

async function tickClock() {
  clearTimeout(clockTimer);
  try {
    const h = await api("/api/health");
    clockNow = h.now;
    if (h.now.slice(0, 10) !== today) refreshLive(); else drawNowLines();
  } catch (err) { console.error(err); }
  const t = clockNow ? new Date(clockNow) : new Date();
  clockTimer = setTimeout(tickClock, (60 - t.getSeconds()) * 1000 - t.getMilliseconds() + 250);
}

// ------------------------------------------------------------------ event details sheet
function openEventSheet(id) {
  const e = dayData.events[id];
  if (!e) return;
  const sheet = $("#eventSheet"), status = $(`#timeline .event[data-id="${CSS.escape(id)}"] .status`)?.innerHTML || "";
  const overlaps = overlapsOf(id);
  sheet.innerHTML = `<div class="sheet-head" style="--c:${calColor(e.calendars[0])}">
      <h3 id="sheetTitle">${esc(e.title)}</h3><button type="button" class="ghost sheet-close" aria-label="Close details">×</button></div>
    ${status ? `<div class="sheet-status">${status}</div>` : ""}
    <p class="sheet-time">${clockIcon}${esc(dateLabel(dayData.day))} · ${timeOf(e.start)} – ${timeOf(e.end)}</p>
    ${e.location ? `<p class="sheet-meta">${esc(e.location)}</p>` : ""}
    ${e.attendees.length ? `<p class="sheet-meta">With ${esc(e.attendees.join(", "))}</p>` : ""}
    <p class="sheet-meta">${srcLabels(e.calendars)}${e.calendars.length > 1 ? " · on more than one calendar" : ""}</p>
    ${overlaps.length ? `<p class="sheet-conflict"><span aria-hidden="true">⚠</span> Overlaps ${overlaps.map((o) => `${esc(o.title)} (${timeRange(o.start, o.end)})`).join(", ")}</p>` : ""}
    ${e.description ? `<p class="sheet-desc">${esc(e.description)}</p>` : ""}
    <div class="prep"></div>`;
  $(".sheet-close", sheet).addEventListener("click", () => sheet.close());
  sheet.showModal();
  loadPrep($(".prep", sheet), id);
}
$("#eventSheet").addEventListener("click", (ev) => { if (ev.target === ev.currentTarget) ev.currentTarget.close(); });

async function loadPrep(box, id) {
  if (!aiOn) { box.innerHTML = '<span class="muted">Meeting prep needs the AI to be switched on.</span>'; return; }
  box.innerHTML = '<span class="muted">Sage is looking for related emails…</span>';
  try {
    const p = await api(`/api/meetings/${encodeURIComponent(id)}/prep`);
    box.innerHTML = `<h3>Before this meeting</h3><p>${esc(p.summary)}</p>` +
      (p.follow_up_actions.length ? `<h3>Follow-up actions</h3><ul class="prep-actions">${p.follow_up_actions.map((q) => `<li>${esc(q)}</li>`).join("")}</ul>` : `<p class="muted">No follow-up actions identified.</p>`) +
      (p.related_emails.length ? `<h3>Related emails</h3><div class="prep-related">${p.related_emails.map((r) => `<button class="small" data-email="${esc(r.id)}">${esc(r.subject)}</button>`).join("")}</div>` : "");
    box.querySelectorAll("[data-email]").forEach((button) => button.addEventListener("click", () => { $("#eventSheet").close(); openEmail(button.dataset.email); }));
  } catch (e) { box.innerHTML = `<span class="muted">${esc(e.message)}</span>`; }
}

// ------------------------------------------------------------------ week view
const HOUR_PX = 60;
const weekStart = (d) => addDays(d, -((new Date(d + "T12:00:00").getDay() + 6) % 7));
const etDay = (iso) => new Date(iso).toLocaleDateString("en-CA", tz);
const etMinutes = (iso) => {
  const [h, m] = new Date(iso).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", hourCycle: "h23", ...tz }).split(":").map(Number);
  return h * 60 + m;
};
const hourLabel = (h) => `${h % 12 || 12} ${h < 12 ? "AM" : "PM"}`;
const calNames = (cals) => cals.map((c) => CAL_NAMES[c] || c).join(", ");

function weekLabel(start, end) {
  const s = new Date(start + "T12:00:00"), e = new Date(end + "T12:00:00");
  const month = (d, style) => d.toLocaleDateString("en-US", { month: style });
  if (s.getFullYear() !== e.getFullYear())
    return `${month(s, "short")} ${s.getDate()}, ${s.getFullYear()} – ${month(e, "short")} ${e.getDate()}, ${e.getFullYear()}`;
  if (s.getMonth() !== e.getMonth()) return `${month(s, "short")} ${s.getDate()} – ${month(e, "short")} ${e.getDate()}`;
  return `${month(s, "long")} ${s.getDate()}–${e.getDate()}`;
}

const dateObj = (d) => new Date(d + "T12:00:00");
const fullDate = (d) => dateObj(d).toLocaleDateString("en-US", { weekday: "long", month: "long", day: "numeric", year: "numeric" });
const monthYear = (d) => dateObj(d).toLocaleDateString("en-US", { month: "long", year: "numeric" });
const rangeDays = (from, to) => { const out = []; for (let d = from; d <= to; d = addDays(d, 1)) out.push(d); return out; };
const addMonths = (d, n) => {
  const [y, m, day] = d.split("-").map(Number), t = new Date(y, m - 1 + n, 1);
  const last = new Date(t.getFullYear(), t.getMonth() + 1, 0).getDate();
  return `${t.getFullYear()}-${String(t.getMonth() + 1).padStart(2, "0")}-${String(Math.min(day, last)).padStart(2, "0")}`;
};
const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

function syncCalChrome() {
  const strip = $("#dateStrip"), stripWasVisible = !strip.hidden && strip.childElementCount > 0;
  document.querySelectorAll("#calView button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.view === calView)));
  $("#calViewSelect").value = calView;
  $("#dayView").hidden = strip.hidden = calView !== "day";
  $("#week").hidden = calView !== "week";
  $("#month").hidden = calView !== "month";
  $("#periodNav").hidden = calView === "day";
  const unit = calView === "month" ? "month" : "week";
  $("#prevDay").setAttribute("aria-label", `Previous ${unit}`);
  $("#nextDay").setAttribute("aria-label", `Next ${unit}`);
  const x = dateObj(current), weekday = x.toLocaleDateString("en-US", { weekday: "long" });
  $("#dayTitle").textContent = current === today ? "Today" : `${weekday} ${x.getDate()}`;
  $("#daySub").textContent = current === today ? `${weekday}, ${x.toLocaleDateString("en-US", { month: "long", day: "numeric", year: "numeric" })}` : monthYear(current);
  $("#goToday").hidden = current === today;
  if (calView === "day") syncStrip(stripWasVisible);
}

// ------------------------------------------------------------------ date strip
// A window of dates around the selection that grows in whichever direction Monica scrolls.
const STRIP_CHUNK = 42;
let stripStart = null, stripEnd = null;
function stripItem(d) {
  const x = dateObj(d), isToday = d === today;
  const mark = x.getDate() === 1 ? x.toLocaleDateString("en-US", { month: "short" }) : "";
  return `<button type="button" role="option" class="ds-day${isToday ? " is-today" : ""}" id="ds-${d}" data-date="${d}" tabindex="-1" aria-selected="false"
    aria-label="${fullDate(d)}${isToday ? ", today" : ""}"><span class="ds-dow">${x.toLocaleDateString("en-US", { weekday: "short" })}</span>
    <span class="ds-num">${x.getDate()}</span><span class="ds-mark">${mark}</span></button>`;
}
function buildStrip(center) {
  stripStart = addDays(center, -STRIP_CHUNK); stripEnd = addDays(center, STRIP_CHUNK);
  $("#dateStrip").innerHTML = rangeDays(stripStart, stripEnd).map(stripItem).join("");
}
function extendStrip(dir) {
  const strip = $("#dateStrip");
  if (dir < 0) {
    const from = addDays(stripStart, -STRIP_CHUNK), width = strip.scrollWidth;
    strip.insertAdjacentHTML("afterbegin", rangeDays(from, addDays(stripStart, -1)).map(stripItem).join(""));
    strip.scrollLeft += strip.scrollWidth - width;
    stripStart = from;
  } else {
    const to = addDays(stripEnd, STRIP_CHUNK);
    strip.insertAdjacentHTML("beforeend", rangeDays(addDays(stripEnd, 1), to).map(stripItem).join(""));
    stripEnd = to;
  }
}
function syncStrip(smooth) {
  const strip = $("#dateStrip");
  if (!stripStart || current < stripStart || current > stripEnd) { buildStrip(current); smooth = false; }
  if (current < addDays(stripStart, 14)) extendStrip(-1);
  if (current > addDays(stripEnd, -14)) extendStrip(1);
  const prev = $('[aria-selected="true"]', strip);
  if (prev) { prev.setAttribute("aria-selected", "false"); prev.tabIndex = -1; }
  const el = $(`#ds-${current}`);
  el.setAttribute("aria-selected", "true"); el.tabIndex = 0;
  strip.scrollTo({ left: el.offsetLeft - (strip.clientWidth - el.offsetWidth) / 2, behavior: smooth && !reducedMotion() ? "smooth" : "auto" });
}
function selectStripDate(d, focus) {
  loadDay(d);
  if (focus) $(`#ds-${d}`)?.focus({ preventScroll: true });
}
$("#dateStrip").addEventListener("click", (ev) => { const b = ev.target.closest(".ds-day"); if (b) selectStripDate(b.dataset.date, false); });
$("#dateStrip").addEventListener("keydown", (ev) => {
  if (ev.key === "Home") { ev.preventDefault(); selectStripDate(today, true); return; }
  const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -7, PageDown: 7 }[ev.key];
  if (!step) return;
  ev.preventDefault(); selectStripDate(addDays(current, step), true);
});
$("#dateStrip").addEventListener("scroll", (ev) => {
  const s = ev.currentTarget;
  if (s.scrollLeft < s.clientWidth) extendStrip(-1);
  else if (s.scrollWidth - s.scrollLeft - s.clientWidth < s.clientWidth) extendStrip(1);
}, { passive: true });

// Overlapping events share a cluster and split its width into side-by-side columns.
function layoutColumns(items) {
  items.sort((a, b) => a.start - b.start || b.end - a.end);
  let cluster = [], cols = [], clusterEnd = 0;
  const flush = () => { cluster.forEach((it) => (it.cols = cols.length)); cluster = []; cols = []; };
  for (const it of items) {
    if (cluster.length && it.start >= clusterEnd) flush();
    let col = cols.findIndex((end) => end <= it.start);
    if (col === -1) { col = cols.length; cols.push(0); }
    cols[col] = it.end; it.col = col;
    clusterEnd = cluster.length ? Math.max(clusterEnd, it.end) : it.end;
    cluster.push(it);
  }
  flush();
  return items;
}

async function loadWeek(day) {
  const request = ++calRequest;
  current = day; syncCalChrome();
  const start = weekStart(day), end = addDays(start, 6);
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
  $("#periodLabel").textContent = (today >= start && today <= end ? "This week · " : "") + weekLabel(start, end);
  const { events } = await api(`/api/calendar/events?start=${start}&end=${end}`);
  if (request !== calRequest) return;

  const byDay = Object.fromEntries(days.map((d) => [d, []]));
  const allDay = Object.fromEntries(days.map((d) => [d, []]));
  for (const e of events) {
    if (e.all_day) {
      days.filter((d) => d >= e.start && (d < e.end || d === e.start)).forEach((d) => allDay[d].push(e));
      continue;
    }
    const d = etDay(e.start);
    if (!byDay[d]) continue;
    const s = etMinutes(e.start), en = etDay(e.end) > d ? 24 * 60 : etMinutes(e.end);
    byDay[d].push({ e, start: s, end: Math.max(en, s + 15) });
  }
  const timed = Object.values(byDay).flat();
  const nowDay = clockNow && etDay(clockNow);
  const [firstHour, lastHour] = hourRange(timed, nowDay >= start && nowDay <= end ? etMinutes(clockNow) : null);
  const hours = lastHour - firstHour;

  const head = days.map((d) => {
    const x = new Date(d + "T12:00:00"), isToday = d === today, isSel = d === current;
    return `<button type="button" class="wk-day${isToday ? " is-today" : ""}${isSel ? " is-selected" : ""}" data-date="${d}"
      ${isToday ? 'aria-current="date"' : ""} aria-label="${dateLabel(d)}${isToday ? ", today" : ""}${isSel ? ", selected" : ""}. Open in Day view">
      <span class="wk-dow">${x.toLocaleDateString("en-US", { weekday: "short" })}</span>
      <span class="wk-num">${x.getDate()}</span>${isToday ? '<span class="wk-today">Today</span>' : ""}</button>`;
  }).join("");
  const anyAllDay = days.some((d) => allDay[d].length);
  const allDayRow = anyAllDay ? `<div class="wk-axis wk-allday-label">All day</div>` + days.map((d) =>
    `<div class="wk-allday${d === current ? " is-selected" : ""}">${allDay[d].map((e) =>
      `<span class="wk-chip" style="--c:${calColor(e.calendars[0])}" title="${esc(e.title)} · ${esc(calNames(e.calendars))}">${esc(e.title)} · ${esc(calNames(e.calendars))}</span>`).join("")}</div>`).join("") : "";
  const axis = `<div class="wk-axis wk-hours">${Array.from({ length: hours }, (_, i) =>
    `<span class="wk-hour" style="top:${i * HOUR_PX}px">${hourLabel(firstHour + i)}</span>`).join("")}</div>`;
  const cols = days.map((d) => `<div class="wk-col${d === current ? " is-selected" : ""}" data-col-date="${d}">${layoutColumns(byDay[d]).map((t) => {
    const { e } = t, clash = t.cols > 1, sources = calNames(e.calendars);
    const label = `${e.title}, ${timeOf(e.start)} to ${timeOf(e.end)}, ${sources}${clash ? ", overlaps another event" : ""}`;
    return `<button type="button" class="wk-event${clash ? " clash" : ""}${t.end - t.start >= 90 ? " tall" : ""}" data-date="${d}" aria-label="${esc(label)}. Open in Day view" title="${esc(label)}"
      style="--c:${calColor(e.calendars[0])};top:${(t.start - firstHour * 60) * HOUR_PX / 60}px;height:${(t.end - t.start) * HOUR_PX / 60}px;left:calc(${t.col * 100 / t.cols}% + 2px);width:calc(${100 / t.cols}% - 4px)">
      <span class="wk-title">${esc(e.title)}</span><span class="wk-time">${timeOf(e.start)}–${timeOf(e.end)}</span><span class="wk-src">${esc(sources)}</span></button>`;
  }).join("")}</div>`).join("");

  $("#week").innerHTML = `<p class="week-hint muted">Scroll sideways to see the whole week.</p>
    <div class="week-scroll" tabindex="0" role="region" aria-label="Week of ${esc(weekLabel(start, end))}">
      <div class="week" data-first="${firstHour}" data-last="${lastHour}" style="--hour:${HOUR_PX}px;--hours:${hours}"><div class="wk-axis wk-corner"></div>${head}${allDayRow}${axis}${cols}</div>
    </div>${timed.length || anyAllDay ? "" : '<div class="card muted">Nothing scheduled this week.</div>'}`;
  $("#week").querySelectorAll("[data-date]").forEach((b) => b.addEventListener("click", () => openDayView(b.dataset.date)));
  drawNowLines();
}

// ------------------------------------------------------------------ month view
async function loadMonth(day) {
  const request = ++calRequest;
  current = day; syncCalChrome();
  const first = day.slice(0, 8) + "01", start = weekStart(first);
  const end = addDays(weekStart(addDays(addMonths(first, 1), -1)), 6);
  $("#periodLabel").textContent = monthYear(day);
  const { events } = await api(`/api/calendar/events?start=${start}&end=${end}`);
  if (request !== calRequest) return;
  const days = rangeDays(start, end), byDay = Object.fromEntries(days.map((d) => [d, []]));
  for (const e of events) {
    if (e.all_day) days.filter((d) => d >= e.start && (d < e.end || d === e.start)).forEach((d) => byDay[d].push(e));
    else byDay[etDay(e.start)]?.push(e);
  }
  const month = day.slice(0, 7);
  const head = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((w) => `<div class="mo-dow" aria-hidden="true">${w}</div>`).join("");
  const cells = days.map((d) => {
    const evs = byDay[d], cals = [...new Set(evs.flatMap((e) => e.calendars))], isToday = d === today;
    const summary = evs.length ? `${evs.length} ${evs.length === 1 ? "event" : "events"}: ${calNames(cals)}` : "no events";
    return `<button type="button" class="mo-day${d.slice(0, 7) !== month ? " is-out" : ""}${isToday ? " is-today" : ""}${d === current ? " is-selected" : ""}"
      data-date="${d}" tabindex="${d === current ? 0 : -1}" ${isToday ? 'aria-current="date"' : ""} aria-label="${fullDate(d)}${isToday ? ", today" : ""}, ${summary}. Open in Day view">
      <span class="mo-num">${dateObj(d).getDate()}</span><span class="mo-dots">${cals.map((c) => `<span style="background:${calColor(c)}"></span>`).join("")}</span></button>`;
  }).join("");
  $("#month").innerHTML = `<div class="month" role="group" aria-label="${esc(monthYear(day))}">${head}${cells}</div>`;
}
function markMonthSelection() {
  $("#month").querySelectorAll(".mo-day").forEach((b) => {
    const on = b.dataset.date === current;
    b.classList.toggle("is-selected", on); b.tabIndex = on ? 0 : -1;
  });
}
$("#month").addEventListener("click", (ev) => { const b = ev.target.closest(".mo-day"); if (b) openDayView(b.dataset.date); });
$("#month").addEventListener("keydown", async (ev) => {
  const step = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 }[ev.key];
  if (!step || !ev.target.closest(".mo-day")) return;
  ev.preventDefault();
  const next = addDays(current, step);
  if (next.slice(0, 7) === current.slice(0, 7)) { current = next; markMonthSelection(); syncCalChrome(); }
  else await loadMonth(next);
  $(`.mo-day[data-date="${current}"]`, $("#month"))?.focus();
});

const renderCalendar = () => ({ week: loadWeek, month: loadMonth }[calView] || loadDay)(current);
function openDayView(day) {
  calView = "day"; current = day;
  renderCalendar(); $("#dayTitle").focus();
}
function setCalView(view) {
  if (!current || calView === view) return;
  calView = view; renderCalendar();
}
document.querySelectorAll("#calView button").forEach((b) => b.addEventListener("click", () => setCalView(b.dataset.view)));
$("#calViewSelect").addEventListener("change", (ev) => setCalView(ev.target.value));
$("#goToday").addEventListener("click", () => { current = today; renderCalendar(); $("#dayTitle").focus(); });
const stepCalendar = (dir) => {
  current = calView === "month" ? addMonths(current, dir) : addDays(current, dir * (calView === "week" ? 7 : 1));
  renderCalendar();
};
$("#prevDay").addEventListener("click", () => stepCalendar(-1));
$("#nextDay").addEventListener("click", () => stepCalendar(1));
const darkScheme = matchMedia("(prefers-color-scheme: dark)");
function applySourceColors() {
  const root = document.documentElement.style;
  Object.entries(SOURCES).forEach(([k, s]) => root.setProperty(`--cal-${k}`, darkScheme.matches ? s.color_dark : s.color));
}
darkScheme.addEventListener("change", () => { applySourceColors(); if (current) renderCalendar(); });
async function loadSources() {
  const s = await api("/api/sources");
  SOURCES = s.sources;
  s.calendars.forEach((k) => { CAL_NAMES[k] = s.sources[k].label; });
  applySourceColors();
  $("#legend").innerHTML = s.calendars.map((k) =>
    `<span class="legend-item" role="listitem"><span class="dot" style="background:var(--cal-${k})" aria-hidden="true"></span>${esc(CAL_NAMES[k])}</span>`).join("");
}

// ------------------------------------------------------------------ inbox
let inboxEmails = [], inboxCategory = "reply_needed", inboxQuery = "", inboxScroll = 0;
let inboxRequest = 0;
const INBOX_FILTERS = { reply_needed: "Needs reply", scheduling: "Scheduling", fyi: "FYI", all: "All" };
async function loadInbox() {
  const request = ++inboxRequest;
  let data;
  try { data = await api("/api/emails"); }
  catch (err) { showError($("#sortBox"), err); return; }
  if (request !== inboxRequest) return;
  const { emails, sorted, total } = data;
  inboxEmails = emails;
  const box = $("#sortBox");
  if (sorted < total && aiOn) {
    box.innerHTML = `<div class="card soon">${sorted ? `${total - sorted} emails aren't sorted yet.` : "Sage can sort your inbox into Reply needed, Scheduling, and For your information."}
      <div class="btnrow"><button class="primary" id="sortBtn">Sort my inbox</button></div></div>`;
    $("#sortBtn").addEventListener("click", (ev) => busy(ev.target, "Sorting… (about a minute)", async () => {
      try { await post("/api/triage/run"); loadInbox(); } catch (e) { showError(box, e); }
    }));
  } else box.innerHTML = "";

  renderInbox();
}

function renderInbox() {
  const query = inboxQuery.trim().toLocaleLowerCase();
  const matches = inboxEmails.filter((e) => !query ||
    [e.from_name, e.from_email, e.subject, e.preview, e.triage?.reason].join(" ").toLocaleLowerCase().includes(query));
  const filters = { ...INBOX_FILTERS };
  if (inboxEmails.some((e) => !e.triage?.category)) filters.unsorted = "Unsorted";
  const inCategory = (e, category) => category === "all" ||
    (category === "unsorted" ? !e.triage?.category : e.triage?.category === category);
  $("#inboxFilters").innerHTML = Object.entries(filters).map(([key, label]) => {
    const count = matches.filter((e) => inCategory(e, key)).length;
    return `<button class="inbox-filter" data-category="${key}" aria-pressed="${inboxCategory === key}">${label}<span>${count}</span></button>`;
  }).join("");
  $("#inboxFilters").querySelectorAll("button").forEach((button) => button.addEventListener("click", () => {
    inboxCategory = button.dataset.category; inboxScroll = 0; renderInbox();
    $(`[data-category="${inboxCategory}"]`, $("#inboxFilters")).focus();
  }));
  const emails = matches.filter((e) => inCategory(e, inboxCategory)).sort((a, b) =>
    Number(!!b.triage?.urgent) - Number(!!a.triage?.urgent) || new Date(b.received_at) - new Date(a.received_at));
  $("#clearInboxSearch").hidden = !inboxQuery;
  $("#inboxResults").textContent = `${emails.length} ${emails.length === 1 ? "email" : "emails"}${query ? ` matching “${inboxQuery.trim()}”` : ""} · ${filters[inboxCategory] || "Unsorted"} · Urgent first`;
  if (!emails.length) {
    $("#inbox").innerHTML = `<div class="card inbox-empty"><h3>${query ? "No matching emails" : "Nothing here right now"}</h3><p class="muted">${query ? "Try another name or keyword, or choose a different category." : "Choose another category to see the rest of your inbox."}</p><button class="secondary" id="showAllInbox">${query ? "Clear search and show all" : "Show all emails"}</button></div>`;
    $("#showAllInbox").addEventListener("click", () => { inboxCategory = "all"; inboxQuery = ""; $("#inboxSearch").value = ""; renderInbox(); });
    return;
  }
  $("#inbox").innerHTML = `<ul class="inbox inbox-compact">${emails.map((e) => {
    const label = e.triage?.category === "reply_needed" ? "Review and reply" : e.triage?.category === "scheduling" ? "Review times" : "Read email";
    return `<li><button class="inbox-open" data-id="${esc(e.id)}">
      <span class="row"><span class="from">${esc(e.from_name)}</span><span class="when">${shortDate(e.received_at)}</span></span>
      <span class="inbox-card-title">${esc(e.subject)}</span>
      <span class="inbox-card-reason">${esc(e.triage?.reason || e.preview.replace(/\s+/g, " "))}</span>
      <span class="inbox-card-footer"><span>${urgentTag(e.triage)}${inboxCategory === "all" ? `<span class="inbox-category">${esc(CAT_NAMES[e.triage?.category] || "Unsorted")}</span>` : ""}</span><span class="inbox-cta">${label} <span aria-hidden="true">→</span></span></span>
    </button></li>`;
  }).join("")}</ul>`;
  $("#inbox").querySelectorAll("[data-id]").forEach((button) => button.addEventListener("click", () => {
    inboxScroll = window.scrollY; openEmail(button.dataset.id);
  }));
}
$("#inboxSearch").addEventListener("input", (ev) => { inboxQuery = ev.target.value; inboxScroll = 0; renderInbox(); });
$("#clearInboxSearch").addEventListener("click", () => { inboxQuery = ""; $("#inboxSearch").value = ""; renderInbox(); $("#inboxSearch").focus(); });

let draftAction = null;
async function openEmail(id) {
  show("email");
  draftAction = null;
  $("#emailDetail").innerHTML = "Loading…"; $("#emailTools").innerHTML = ""; $("#emailOriginal").innerHTML = "";
  const [e, p] = await Promise.all([api(`/api/emails/${id}`), api(`/api/emails/${id}/privacy`)]);
  const history = e.history.map((h) => `<div class="thread"><strong>Earlier · ${esc(h.from)} · ${shortDate(h.date)}</strong>\n${esc(h.body)}</div>`).join("");
  const privacy = p.hidden_count
    ? `🔒 <strong>${p.hidden_count} private detail${p.hidden_count === 1 ? "" : "s"}</strong> hidden before Sage reads this email.`
    : "🔒 No private details found. Sage sees this email as written.";
  const category = e.triage?.category;
  const heading = category === "reply_needed" ? "Reply needed" : category === "scheduling" ? "Arrange a time" : category === "fyi" ? "For your information" : "Review this email";
  const draftButton = `<button class="${category === "reply_needed" ? "primary" : "secondary"}" id="btnDraft">Suggest a reply</button>`;
  const scheduleButton = `<button class="${category === "scheduling" ? "primary" : "secondary"}" id="btnSchedule">Find meeting times</button>`;
  $("#emailDetail").className = "card email-action";
  $("#emailDetail").innerHTML = `
    <div class="action-heading"><h2>${heading}</h2>${urgentTag(e.triage)}</div>
    <p class="action-reason">${esc(e.triage?.reason || "Read the original message below to decide what to do next.")}</p>
    <div class="email-context"><strong>${esc(e.from_name)}</strong><span>${shortDate(e.received_at)}</span><div>${esc(e.subject)}</div></div>
    <div class="btnrow email-buttons">
      ${category === "scheduling" ? scheduleButton + draftButton : draftButton + scheduleButton}
      <button class="secondary" id="btnSummary">Summarize thread</button>
    </div>
    <p class="action-note">Review and edit any suggestion before you approve it.</p>`;
  $("#emailOriginal").innerHTML = `<details class="card original-email">
    <summary><span>Original email <span class="original-hint">Read the message and earlier conversation</span></span></summary>
    <div class="original-content">
      <div class="row"><strong>${esc(e.from_name)}</strong><span class="when">${shortDate(e.received_at)}</span></div>
      <h3>${esc(e.subject)}</h3>
      <div class="body">${esc(e.body)}</div>${history}
      <details class="privacy"><summary>${privacy}</summary><p>This is exactly what Sage receives:</p><pre>${esc(p.sent_to_ai.body)}</pre></details>
    </div></details>`;
  const tools = $("#emailTools");
  $("#btnSummary").addEventListener("click", (ev) => busy(ev.target, "Reading…", async () => {
    try {
      const s = await post(`/api/emails/${id}/summary`);
      $("#sumCard")?.remove();
      tools.insertAdjacentHTML("afterbegin", `<div class="card summary" id="sumCard"><dl>
        <dt>Main request</dt><dd>${esc(s.main_request)}</dd>
        <dt>Deadline</dt><dd>${esc(s.deadline || "None mentioned")}</dd>
        <dt>Already agreed</dt><dd>${s.already_agreed.length ? s.already_agreed.map(esc).join("; ") : "Nothing yet"}</dd>
        <dt>Suggested next step</dt><dd>${esc(s.suggested_next_step)}</dd></dl></div>`);
    } catch (err) { showError(tools, err); }
  }));
  $("#btnDraft").addEventListener("click", (ev) => busy(ev.target, "Writing…", () => makeDraft(id, {})));
  $("#btnSchedule").addEventListener("click", (ev) => busy(ev.target, "Checking your calendar…", async () => {
    try {
      const r = await post(`/api/emails/${id}/schedule`);
      if (!r.is_meeting_request) { showError(tools, new Error(r.message)); return; }
      renderAction(r.action, tools);
    } catch (err) { showError(tools, err); }
  }));
}

async function makeDraft(id, opts) {
  const tools = $("#emailTools");
  try {
    const a = await post(`/api/emails/${id}/draft`, { ...opts, previous_action_id: draftAction ? draftAction.id : null });
    $("#draftWrap")?.remove();
    draftAction = a;
    const wrap = document.createElement("div"); wrap.id = "draftWrap"; tools.appendChild(wrap);
    renderAction(a, wrap, () => { draftAction = null; $("#toneRow")?.remove(); });
    wrap.insertAdjacentHTML("beforeend", `<div class="chips" id="toneRow">
      <button class="chip" data-tone="shorter">Shorter</button>
      <button class="chip" data-tone="friendlier">More friendly</button>
      <button class="chip" data-tone="formal">More formal</button></div>`);
    wrap.querySelectorAll("[data-tone]").forEach((b) => b.addEventListener("click", () =>
      busy(b, "Rewriting…", () => makeDraft(id, { tone: b.dataset.tone }))));
  } catch (err) { showError(tools, err); }
}
$("#backToInbox").addEventListener("click", () => {
  show("inbox"); renderInbox(); window.scrollTo(0, inboxScroll);
});

// ------------------------------------------------------------------ follow-ups
async function loadFollowups() {
  const f = await api("/api/followups");
  $("#needReply").innerHTML = f.need_to_reply.length
    ? f.need_to_reply.map((x) => `<li><div class="row"><strong>${esc(x.subject)}${x.urgent ? '<span class="urgent">Urgent</span>' : ""}</strong></div>
        <div class="muted">${esc(x.from)} · ${esc(x.why)}</div>
        <div class="btnrow"><button class="small" data-open="${x.email_id}">Open</button>
        <button class="small" data-snooze="${x.email_id}">Snooze 1 day</button><button class="small" data-done="${x.email_id}">Mark done</button></div></li>`).join("")
    : `<li class="muted">${f.emails_sorted ? "You're all caught up." : "Sort your inbox first (Inbox tab) to see what needs a reply."}</li>`;
  $("#waiting").innerHTML = f.waiting_for_response.map((w) => `<li><div class="row"><strong>${esc(w.subject)}</strong><span class="when">${w.days_waiting} days</span></div>
      <div class="muted">To ${esc(w.to)} · sent ${shortDate(w.sent_at)}</div>
      <div class="btnrow"><button class="small" data-done="${w.id}">Got a reply / done</button></div></li>`).join("") || "<li class='muted'>Nothing outstanding.</li>";
  document.querySelectorAll("[data-done]").forEach((b) => b.addEventListener("click", async () => { await post(`/api/followups/${b.dataset.done}/done`); loadFollowups(); }));
  document.querySelectorAll("[data-snooze]").forEach((b) => b.addEventListener("click", async () => { await post(`/api/followups/${b.dataset.snooze}/snooze`, { days: 1 }); loadFollowups(); }));
  document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => openEmail(b.dataset.open)));
}

// ------------------------------------------------------------------ chat
function bubble(text, who) {
  const d = document.createElement("div"); d.className = `bubble ${who}`; d.textContent = text;
  $("#chatLog").appendChild(d); d.scrollIntoView({ behavior: "smooth", block: "end" }); return d;
}
const CHAT_WARNINGS = {
  unverified_citations_removed: "Sage removed references it couldn't match to your records.",
  no_citations: "This answer has no linked sources. Check it before relying on it.",
  some_lookups_failed: "Some lookups failed, so this answer may be incomplete.",
  tool_budget_exhausted: "Sage reached its lookup limit, so this answer may be incomplete.",
};
const TOOL_LABELS = {
  get_calendar_events: "calendar", find_calendar_conflicts: "conflicts", search_emails: "email search",
  get_email_thread: "email threads", get_followup_candidates: "follow-ups", prepare_reply_draft: "reply draft",
  find_free_time: "free time",
};
function citationLabel(c) {
  if (c.kind === "event") return `${c.title} · ${shortDate(c.start)} ${timeOf(c.start)}`;
  if (c.kind === "email") return `${c.title} · ${c.from_name} · ${shortDate(c.sent_at)}`;
  return c.title;
}
function renderChatMeta(bubbleEl, r) {
  const meta = document.createElement("div"); meta.className = "chatmeta";
  if (r.citations?.length) {
    const ol = document.createElement("ol"); ol.className = "cites"; ol.setAttribute("aria-label", "Sources for this answer");
    r.citations.forEach((c, i) => {
      const li = document.createElement("li");
      const label = `[${i + 1}] ${citationLabel(c)}`;
      const openEvent = c.kind === "event" && c.date;
      const openMail = c.open_email_id;
      if (openEvent || openMail) {
        const b = document.createElement("button"); b.type = "button"; b.className = "cite"; b.textContent = label;
        b.addEventListener("click", () => {
          if (openEvent) { show("today"); openDayView(c.date); } else openEmail(c.open_email_id);
        });
        li.appendChild(b);
      } else {
        const s = document.createElement("span"); s.className = "cite static"; s.textContent = label;
        s.title = "This record can't be opened in the prototype.";
        li.appendChild(s);
      }
      ol.appendChild(li);
    });
    meta.appendChild(ol);
  }
  (r.warnings || []).filter((w) => CHAT_WARNINGS[w]).forEach((w) => {
    const p = document.createElement("p"); p.className = "chatwarn"; p.textContent = CHAT_WARNINGS[w]; meta.appendChild(p);
  });
  if (r.tools_used?.length) {
    const p = document.createElement("p"); p.className = "chattools";
    p.textContent = "Checked: " + [...new Set(r.tools_used.map((t) => TOOL_LABELS[t] || t))].join(", ");
    meta.appendChild(p);
  }
  if (meta.childNodes.length) bubbleEl.appendChild(meta);
}
async function sendChat(text) {
  if (!text.trim()) return;
  bubble(text, "me");
  const thinking = bubble("…", "bot");
  const btn = $("#chatForm button[type=submit]"); btn.disabled = true;
  try {
    const r = await post("/api/chat", { message: text, history: chatHistory.slice(-10) });
    thinking.textContent = r.reply;
    renderChatMeta(thinking, r);
    if (r.status === "ok" || r.status === "budget_exhausted")
      chatHistory.push({ role: "user", content: text }, { role: "assistant", content: r.reply });
    (r.proposed_actions || []).forEach((a) => a && renderAction(a, $("#chatLog")));
  } catch (e) { thinking.textContent = e.message; }
  finally { btn.disabled = false; }
}
// A photo of a paper schedule. Shrunk on the device first: a smaller upload, and re-drawing it
// drops the photo's hidden details (such as where it was taken).
async function shrinkPhoto(file, max = 1600) {
  const img = await createImageBitmap(file);
  const scale = Math.min(1, max / Math.max(img.width, img.height));
  const c = document.createElement("canvas");
  c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
  c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
  return c.toDataURL("image/jpeg", 0.85);
}
async function sendPhoto(file) {
  const me = bubble("Photo of my paper schedule", "me");
  const thinking = bubble("Reading your photo…", "bot");
  const btns = [$("#chatForm button[type=submit]"), $("#photoBtn")]; btns.forEach((b) => (b.disabled = true));
  try {
    let image;
    try { image = await shrinkPhoto(file); } catch { throw new Error("Couldn't open that photo. Try a JPEG or PNG."); }
    const thumb = document.createElement("img"); thumb.className = "chatphoto"; thumb.src = image; thumb.alt = "";
    me.appendChild(thumb);
    const r = await post("/api/schedule-photo", { image });
    if (!r.is_schedule) { thinking.textContent = r.message; return; }
    const blocks = r.action.payload.blocks, unsure = blocks.filter((b) => b.check).length;
    thinking.textContent = !blocks.length
      ? "This looks like a schedule, but I couldn't read any times. Add them by hand below."
      : `I found ${blocks.length} busy time${blocks.length > 1 ? "s" : ""}. Check them against your paper`
        + (unsure ? `, especially the ${unsure} I've highlighted` : "")
        + ". If I read anything wrong, fix it by hand, then tap Add to calendar.";
    renderAction(r.action, $("#chatLog"), () => renderCalendar());
  } catch (e) { thinking.textContent = e.message; }
  finally { btns.forEach((b) => (b.disabled = false)); }
}
$("#photoBtn").addEventListener("click", () => $("#photoInput").click());
$("#photoInput").addEventListener("change", (ev) => { const f = ev.target.files[0]; ev.target.value = ""; if (f) sendPhoto(f); });
$("#chatForm").addEventListener("submit", (ev) => { ev.preventDefault(); const t = $("#chatInput").value; $("#chatInput").value = ""; sendChat(t); });
document.querySelectorAll("#chatChips .chip").forEach((c) => c.addEventListener("click", () => sendChat(c.textContent)));

// ------------------------------------------------------------------ start
(async function init() {
  try {
    const h = await api("/api/health");
    tz.timeZone = h.time_zone || Intl.DateTimeFormat().resolvedOptions().timeZone;
    today = h.now.slice(0, 10); clockNow = h.now; aiOn = h.ai_available; dataRange = h.data_range || null;
    userName = h.user_name || "";
    if (userName) {
      $("#userLabel").textContent = `· ${userName}'s assistant`;
      document.title = `Sage · ${userName}'s assistant`;
      document.querySelectorAll(".user-name").forEach((s) => { s.textContent = ` ${userName}`; });
    }
    $("#aiBanner").hidden = aiOn;
    $("#inboxSource").hidden = h.email_source !== "gmail";
    if (h.email_source === "gmail") $("header .sub").textContent = "Prototype · Gmail inbox (read-only) · simulated calendars";
    if (!aiOn) { $("#chatForm").hidden = true; $("#chatChips").hidden = true; $("#photoNote").hidden = true;
      bubble("Sage's AI is unavailable on this server (no model is configured), so Ask Sage can't answer. "
        + "Your calendar, inbox, and follow-ups still work.", "bot"); }
    await loadSources();
    await Promise.all([loadDay(today), loadBriefing(), loadPending(), loadInbox()]);
    tickClock();
  } catch (err) {
    $("#briefing").textContent = "Couldn't reach the assistant. Is the server running?";
    console.error(err);
  }
})();
