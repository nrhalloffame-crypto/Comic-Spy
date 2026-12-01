// Comic Spy Production Station: one page, nine tabs, data from the station's JSON API.
// Every value from the server is inserted as text (never as HTML).
"use strict";

const TABS = [
  { id: "a1", num: "1", label: "Research", agent: 1 },
  { id: "a2", num: "2", label: "Script", agent: 2 },
  { id: "a3", num: "3", label: "Video", agent: 3 },
  { id: "a4", num: "4", label: "Editorial", agent: 4 },
  { id: "a5", num: "5", label: "Publishing", agent: 5 },
  { id: "a6", num: "6", label: "Merch", agent: 6 },
  { id: "chat", num: "7", label: "Claude chat" },
  { id: "approvals", num: "8", label: "Approvals" },
  { id: "history", num: "9", label: "History" },
];
const STATE_WORDS = { done: "Finished", active: "Working", queued: "Queued", blocked: "Needs attention",
  todo: "Not started", partial: "In progress", needs_you: "Needs you" };

const S = {
  tab: (location.hash || "#a1").slice(1),
  episode: null, overview: null, chatId: null, chatConfirmed: false,
  history: { type: "", q: "" }, busy: false, timer: null, drafts: {},
};
if (!TABS.some((t) => t.id === S.tab)) S.tab = "a1";

// --- tiny DOM helper -----------------------------------------------------------------------------------------
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const kid of kids.flat()) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid instanceof Node ? kid : document.createTextNode(String(kid)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);
// replaceChildren without the null placeholders conditional parts leave behind.
const fill = (el, ...kids) => el.replaceChildren(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
const money = (v) => (v === null || v === undefined ? "varies" : `$${Number(v).toFixed(Number(v) < 0.1 ? 3 : 2)}`);
function when(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  if (isNaN(d)) return String(iso);
  return d.toLocaleString(undefined, { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
}

// --- API -----------------------------------------------------------------------------------------------------
async function api(path, body) {
  const opts = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json", "X-Comic-Spy-Station": "1" },
    body: JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  let data = null;
  try { data = await r.json(); } catch { /* not JSON */ }
  if (!r.ok) throw new Error((data && data.error) || `request failed (${r.status})`);
  return data;
}
function toast(text, bad) {
  const t = $("toast");
  t.textContent = text;
  t.className = bad ? "toast bad" : "toast";
  t.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { t.hidden = true; }, bad ? 9000 : 6000);
}

// --- dialogs -------------------------------------------------------------------------------------------------
function confirmCost({ title, text, est, account, ok }) {
  const d = $("confirm");
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  $("confirm-cost").textContent = account
    ? (est === null || est === undefined ? `Spends ${account} credits (the amount varies).`
      : `Estimated cost: about ${money(est)} from ${account}.`)
    : "Free: no credits are used.";
  $("confirm-ok").textContent = ok || "Go ahead";
  d.returnValue = "";
  d.showModal();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "ok"), { once: true }));
}
function promptText(title, label, initial) {
  const d = $("prompt");
  $("prompt-title").textContent = title;
  $("prompt-label").textContent = label;
  const ta = $("prompt-text");
  ta.value = initial || "";
  d.returnValue = "";
  d.showModal();
  ta.focus();
  return new Promise((res) => d.addEventListener("close", () => res(d.returnValue === "ok" ? ta.value.trim() : null), { once: true }));
}

async function act(fn, { reload = true } = {}) {
  if (S.busy) return;
  S.busy = true;
  document.body.setAttribute("aria-busy", "true");
  try {
    const r = await fn();
    if (r && r.message) toast(r.message);
    if (reload) await refresh(true);
    return r;
  } catch (e) {
    toast(e.message, true);
  } finally {
    S.busy = false;
    document.body.removeAttribute("aria-busy");
  }
}

// --- header, spend, tabs -------------------------------------------------------------------------------------
async function loadOverview() {
  const q = S.episode ? `?episode=${encodeURIComponent(S.episode)}` : "";
  const o = await api(`/api/overview${q}`);
  S.overview = o;
  S.episode = o.episode;
  $("who").textContent = `signed in to the database as ${o.login}` + (o.roles.length ? ` (${o.roles.join(", ")})` : "")
    + " · localhost";
  const sel = $("episode");
  sel.replaceChildren(...(o.episodes.length ? o.episodes : [{ code: "", character: "No Shorts started yet", stage_label: "" }])
    .map((e) => h("option", { value: e.code, selected: e.code === o.episode },
      e.code ? `${e.code} · ${e.character} — ${e.stage_label}${e.blocked ? " ⚠" : ""}` : e.character)));
  sel.disabled = !o.episodes.length;
  renderSpend(o.spend);
  renderTabs();
}
function renderSpend(meters) {
  $("spend").replaceChildren(...meters.map((m) => h("div", { class: "meter" },
    h("div", { class: "name" }, m.name),
    h("div", { class: "amt" }, money(m.spent), m.limit ? h("span", { class: "muted small" }, ` of $${m.limit}`) : null),
    m.limit ? h("progress", { max: m.limit, value: Math.min(m.spent, m.limit), "aria-label": `${m.name} spend` }) : null,
    h("div", { class: "muted small" }, m.account + (m.note ? ` · ${m.note}` : "")))));
}
function renderTabs() {
  const badges = {};
  for (const a of (S.overview && S.overview.agents) || []) badges[a.num] = a.status;
  $("tabs").replaceChildren(...TABS.map((t) => h("button", {
    class: "tab", type: "button", role: "tab", "aria-selected": String(S.tab === t.id), onclick: () => go(t.id),
  }, h("span", { class: "num" }, t.num), t.label,
  t.agent && badges[t.agent] ? h("span", { class: `dot ${badges[t.agent]}`, title: STATE_WORDS[badges[t.agent]] }) : null,
  t.id === "approvals" && S.overview && S.overview.approvals ? h("span", { class: "count" }, S.overview.approvals) : null)));
}
function go(tab) {
  S.tab = tab;
  history.replaceState(null, "", `#${tab}`);
  renderTabs();
  refresh();
}

// --- refresh loop ----------------------------------------------------------------------------------------------
async function refresh(withOverview) {
  clearTimeout(S.timer);
  try {
    if (withOverview || !S.overview) await loadOverview();
    const tab = TABS.find((t) => t.id === S.tab);
    if (tab.agent) await showAgent(tab.agent);
    else if (S.tab === "chat") await showChat();
    else if (S.tab === "approvals") await showApprovals();
    else await showHistory();
  } catch (e) {
    fill($("main"), h("div", { class: "empty" }, `Can't reach the station's data: ${e.message}`));
  }
  schedule();
}

// Agent tabs follow the work live; the others refresh less often. Nothing redraws while you're typing,
// a dialog is open or the page is in the background.
function schedule() {
  clearTimeout(S.timer);
  const ms = TABS.find((t) => t.id === S.tab).agent ? 5000 : 20000;
  S.timer = setTimeout(() => {
    const el = document.activeElement;
    const typing = el && (el.tagName === "TEXTAREA" || (el.tagName === "INPUT" && el.type !== "checkbox" && el.type !== "radio"));
    if (document.hidden || typing || S.busy || document.querySelector("dialog[open]")) schedule();
    else refresh(true);
  }, ms);
}

// --- agent tabs --------------------------------------------------------------------------------------------------
async function showAgent(num) {
  const main = $("main");
  if (!S.episode) {
    fill(main, h("div", { class: "empty" }, "No Short has started yet. Press ",
      h("b", {}, "+ New project"), " to start one from the slate."));
    return;
  }
  const v = await api(`/api/agent/${num}?episode=${encodeURIComponent(S.episode)}`);

  const actionButtons = v.actions.map((a, i) => h("button", {
    class: i === 0 && a.id !== "retry_job" ? "primary" : "ghost", type: "button", disabled: Boolean(a.disabled),
    title: a.disabled || `about ${money(a.est)} · ${a.account}`,
    onclick: async () => {
      const ok = await confirmCost({ title: a.label, text: actionText(a, v), est: a.est, account: a.account });
      if (ok) act(() => api("/api/actions", { action: a.id, episode: S.episode, job_id: a.job_id, panels: a.panels }));
    },
  }, a.label, a.est !== null && a.est !== undefined ? h("span", { class: "small" }, ` · ~${money(a.est)}`) : null));
  const disabledWhy = v.actions.filter((a) => a.disabled).map((a) => h("div", { class: "muted small" }, a.disabled));

  const head = h("div", { class: "head" },
    h("div", {}, h("div", { class: "kicker" }, `Agent ${v.num} · ${v.episode.code}`),
      h("h1", {}, v.name), h("div", { class: "lede" }, v.role),
      h("div", { class: "muted small" }, `${v.episode.character} · ${v.episode.topic}`
        + (v.episode.live ? "" : " · fixture (no paid calls)"))),
    h("div", { class: "stack" }, h("div", { class: "row end" }, h("span", { class: `badge ${v.status}` },
      STATE_WORDS[v.status] || v.status), ...actionButtons), ...disabledWhy));

  const steps = h("section", { class: "card c1", "aria-label": "Process" }, h("h2", {}, "Process"),
    ...v.steps.map((s) => h("div", { class: "step" }, h("span", { class: `dot ${s.state}`, "aria-hidden": "true" }),
      h("div", {}, h("div", { class: "what" }, s.label), h("div", { class: "state" }, s.words + (s.job_id ? ` · job ${s.job_id}` : "")),
        s.detail ? h("div", { class: "small muted" }, s.detail) : null))),
    h("div", { class: "muted small" }, "Hands off to: ", h("span", {}, v.hands_off_to)),
    h("div", { class: "muted small" }, "Spends: ", v.provider));

  const log = h("div", { class: "log" }, v.log.length ? v.log.map((l) => h("div", { class: `item ${l.kind}` },
    h("time", { datetime: l.at || "" }, when(l.at)), h("span", {}, l.text)))
    : h("div", { class: "muted" }, "No runs yet on this Short."));
  const work = h("section", { class: "card c2", "aria-label": "Live work log" },
    h("div", { class: "row" }, h("h2", { class: "grow" }, "Live work log"), h("span", { class: "muted small" }, "updates every 5 seconds")),
    log, h("h2", { class: "mt" }, "Latest output"), renderOutput(v), renderSummaries(v.summaries), renderJobs(v));

  const talk = h("section", { class: "card c3 stack", "aria-label": `Talk to Agent ${v.num}` },
    h("h2", {}, `Talk to Agent ${v.num}`), h("div", { class: "muted small" }, v.notes_reach),
    h("div", { class: "stack" }, v.notes.length ? [...v.notes].reverse().map((n) => h("div", { class: `msg you${n.used_at ? " used" : ""}` },
      h("div", { class: "who" }, `${n.created_by} · ${when(n.created_at)} · ${n.used_at ? `used by ${n.used_by}` : "waiting for the next run"}`),
      n.note)) : h("div", { class: "muted small" }, "No notes yet.")),
    h("label", { for: "note-text", class: "small muted" }, "Instruction for this agent's next run"),
    h("textarea", { id: "note-text", rows: 3, maxlength: 4000,
      oninput: (e) => { S.drafts[num] = e.target.value; },
      placeholder: num === 1 ? "e.g. Use the 2002 hallway scene, not the cafeteria" : "e.g. Make the hook shorter" }),
    h("button", { class: "primary", type: "button", onclick: async () => {
      const text = (S.drafts[num] || "").trim();
      if (!text) return toast("Write the instruction first.", true);
      await act(async () => {
        const r = await api(`/api/agent/${v.num}/notes`, { episode: S.episode, text });
        delete S.drafts[num];   // sent: the redrawn tab starts with an empty box
        return r;
      });
    } }, `Send to Agent ${v.num}`),
    h("div", { class: "muted small" }, "Saving a note is free. It's used, and paid for, when the agent next runs."));

  fill(main, head, h("div", { class: "cols" }, steps, work, talk));
  if (S.drafts[num]) $("note-text").value = S.drafts[num];
}

function actionText(a, v) {
  const t = {
    start_research: `Make ${S.episode} live and queue Agent 1 (real Claude and Firecrawl).`,
    rerun_research: "Agent 1 researches this Short again from the approved sources. The old brief stays in history.",
    revise_storyboard: "Agent 2 rewrites the current storyboard from your waiting notes. Jobs built on the old version are cancelled.",
    draw_panels: `The render service draws ${(a.panels || []).join(", ") || "the missing panels"} with Gemini. They appear in Approvals for you to check.`,
    retry_job: "Queue this step again (its history is kept).",
  };
  return t[a.id] || a.label;
}

function renderOutput(v) {
  const o = v.output || {};
  const box = h("div", { class: "output" });
  if (o.kind === "brief") {
    box.append(h("div", {}, o.text), h("div", { class: "muted small" }, `Brief revision ${o.revision}`),
      o.items.length ? h("ul", {}, o.items.map((i) => h("li", {}, i))) : "");
    if (o.open && o.open.length) {
      box.append(h("p", { class: "notice" }, `${o.open.length} claim(s) need your first-hand check. They're listed in Approvals.`));
    }
  } else if (o.kind === "storyboard") {
    box.append(h("div", { class: "muted small" }, `Storyboard revision ${o.revision}`),
      h("div", {}, h("b", {}, "Titles: "), o.titles.join("  |  ")),
      h("ul", {}, o.items.map((i) => h("li", {}, i))));
  } else if (o.kind === "images") {
    const imgs = o.images.length ? o.images : [];
    box.append(h("div", { class: "thumbs" }, ["P1", "P2", "P3", "P4", "P5"].map((p) => {
      const i = imgs.find((x) => x.panel_id === p);
      return h("figure", { class: "thumb" },
        i && i.url ? h("img", { src: i.url, alt: `Panel ${p}, attempt ${i.attempt}`, loading: "lazy" })
          : h("div", { class: "ph" }, i ? (i.error || "not drawn") : "not drawn yet"),
        h("figcaption", { class: "cap" }, h("span", {}, p), h("span", { class: "muted" }, i ? i.status : "")));
    })));
    if (o.animatic) box.append(h("div", { class: "row" }, h("a", { href: o.animatic, target: "_blank", rel: "noopener" }, "Watch the newest animatic")));
    if (o.final) {
      box.append(h("div", { class: "small mt" }, h("b", {}, "Final cut: "), `render ${o.final.id} · ${o.final.sha256.slice(0, 12)}…`,
        o.final.practice_file ? ` · from ${o.final.practice_file}` : "",
        ` · Agent 4: ${o.final.review ? o.final.review.toUpperCase() : "not reviewed yet"} · `,
        h("a", { href: o.final.video, target: "_blank", rel: "noopener" }, "watch")));
    }
    if (o.practice && o.practice.length) box.append(practiceCuts(o.practice, o.final));
    for (const t of v.tasks.slice(0, 2)) {
      const res = t.result && t.result.panels ? t.result.panels.map((p) => `${p.panel}: ${p.drawn ? "drawn" : (p.skipped || p.error || "-")}`).join("; ") : "";
      const what = t.kind === "promote_practice" ? `Practice-cut request ${t.id} (${(t.args && t.args.file) || ""})` : `Drawing request ${t.id}`;
      const msg = t.result && t.result.message ? ` · ${t.result.message}` : "";
      box.append(h("div", { class: `small ${t.status === "failed" ? "" : "muted"}` }, `${what}: ${t.status}${t.error ? ` · ${t.error}` : ""}${res ? ` · ${res}` : ""}${msg}`));
    }
  } else if (o.kind === "reviews") {
    if (!o.reviews.length) box.append(h("div", { class: "muted" }, "No reviews yet."));
    for (const r of o.reviews) {
      box.append(h("div", { class: "step" }, h("span", { class: `dot ${r.decision === "pass" ? "done" : "blocked"}` }),
        h("div", {}, h("div", { class: "what" }, `${r.stage} review: ${r.decision.toUpperCase()}`),
          r.decision !== "pass" ? h("div", { class: "small" }, `${r.defect} → ${r.required_change} (for ${r.next_owner})`) : null,
          h("div", { class: "small muted" }, when(r.created_at)))));
    }
  } else if (o.kind === "release") {
    box.append(h("div", {}, o.text), o.studio ? h("a", { href: o.studio, target: "_blank", rel: "noopener" }, "Open in YouTube Studio") : null);
  } else {
    box.append(h("div", { class: "muted" }, o.text || "Nothing yet."));
  }
  return box;
}

function practiceCuts(cuts, final) {
  return h("div", { class: "stack mt" }, h("h2", {}, "Practice cuts"),
    h("div", { class: "muted small" }, "Videos from the animation course. Using one makes that exact file the final cut; Agent 4 then gives it the full final review before it can reach Approvals."),
    cuts.map((c) => {
      const inUse = final && final.practice_file === c.file;
      const g = c.grade;
      const grade = g ? `course grade ${String(g.result || "").toUpperCase()} ${g.passed}/${g.graded}` + (g.improvement ? ` · ${g.improvement.replace(/_/g, " ")} than the cut before` : "") : "not graded";
      const why = inUse ? "This is the final cut now" : (c.clips.length ? "Has AI video clips, which aren't cleared for release" : null);
      return h("div", { class: "topic" },
        h("div", { class: "grow" }, h("div", {}, h("b", {}, c.file)),
          h("div", { class: "small muted" }, `${c.module} attempt ${c.attempt} · ${c.seconds ? `${c.seconds}s` : ""} · ${when(c.created_at)} · ${grade}`),
          g && g.summary ? h("div", { class: "small" }, g.summary) : null,
          h("a", { href: c.url, target: "_blank", rel: "noopener", class: "small" }, "Watch this video")),
        h("button", { class: inUse ? "ghost" : "primary", type: "button", disabled: Boolean(why), title: why || "", onclick: async () => {
          const ok = await confirmCost({ title: "Use as the final cut", ok: "Use this cut", account: "Google Cloud",
            text: `Make ${c.file} ${S.episode}'s final cut, exactly as it is. The current final cut stays in history. Agent 4 then reviews it (rights, accuracy, captions); only if it passes does it appear in Approvals.` });
          if (ok) act(() => api("/api/actions", { action: "use_practice_cut", episode: S.episode, file: c.file }));
        } }, inUse ? "In use" : "Use as final cut"));
    }));
}

function renderSummaries(list) {
  if (!list.length) return null;
  return h("div", { class: "output" }, h("h2", {}, "What the agent reported"),
    list.map((s) => h("div", { class: "step" }, h("span", { class: `dot ${s.outcome === "succeeded" ? "done" : "blocked"}` }),
      h("div", {}, h("div", { class: "small muted" }, `${s.stage} · ${s.outcome} · ${when(s.created_at)}`), h("div", {}, s.what_i_did),
        s.open_issues.length ? h("div", { class: "small" }, "Open issues: " + s.open_issues.join("; ")) : null))));
}

function renderJobs(v) {
  if (!v.jobs.length) return null;
  return h("div", { class: "output scroll" }, h("h2", {}, "Jobs"), h("table", {},
    h("thead", {}, h("tr", {}, ["Job", "Step", "Status", "Tries", "Cost", "Started"].map((c) => h("th", {}, c)))),
    h("tbody", {}, v.jobs.map((j) => h("tr", {}, h("td", { class: "mono" }, j.id), h("td", {}, j.stage),
      h("td", {}, h("span", { class: `badge ${{ succeeded: "done", claimed: "active", queued: "queued", retry_wait: "queued", blocked: "blocked", exhausted: "blocked" }[j.status] || "todo"}` }, j.status),
        j.detail && ["blocked", "exhausted"].includes(j.status) ? h("div", { class: "small muted" }, j.detail) : null),
      h("td", {}, `${j.attempt_count}/${j.max_attempts}`), h("td", {}, money(j.cost)), h("td", { class: "small" }, when(j.created_at)))))));
}

// --- approvals ---------------------------------------------------------------------------------------------------
async function showApprovals() {
  const a = await api("/api/approvals");
  const sections = [];

  sections.push(h("section", { class: "block" }, h("h2", {}, `Final cuts (${a.finals.length})`),
    a.finals.length ? a.finals.map(finalCard) : h("div", { class: "empty" }, "No final cut is waiting. Agent 4 passes cuts here.")));
  sections.push(h("section", { class: "block" }, h("h2", {}, `Animatics (${a.animatics.length})`),
    a.animatics.length ? a.animatics.map(animaticCard) : h("div", { class: "empty" }, "No animatic is waiting.")));
  sections.push(h("section", { class: "block" }, h("h2", {}, `Panel images (${a.images.length})`),
    a.images.length ? h("div", { class: "thumbs big" }, a.images.map(imageCard)) : h("div", { class: "empty" }, "No panel image is waiting.")));
  const cast = a.cast3d || [];
  const castWaiting = cast.filter((m) => m.state === "waiting");
  sections.push(h("section", { class: "block" }, h("h2", {}, `3D cast (${castWaiting.length})`),
    castWaiting.length ? castWaiting.map(cast3dCard) : h("div", { class: "empty" }, "No 3D model is waiting."),
    cast.filter((m) => m.state !== "waiting").length ? h("div", { class: "small muted" }, cast.filter((m) => m.state !== "waiting")
      .map((m) => `${m.name}: ${m.state === "missing" ? "not built yet" : m.state}`).join(" · ")) : null));
  sections.push(h("section", { class: "block" }, h("h2", {}, `Research claims to check first-hand (${a.claims.length})`),
    a.claims.length ? h("div", { class: "card stack" }, a.claims.map((c) => h("div", { class: "step" }, h("span", { class: "dot needs_you" }),
      h("div", { class: "grow" }, h("div", { class: "what" }, `${c.code} · ${c.claim_id}: ${c.statement}`),
        c.gap ? h("div", { class: "small muted" }, `To check: ${c.gap}`) : null,
        h("div", { class: "small" }, "Confirm or reject it in Terminal: ",
          h("code", { class: "mono" }, `cs research show ${c.code}`)))))) : h("div", { class: "empty" }, "Nothing to check.")));

  fill($("main"), h("div", { class: "head" }, h("div", {}, h("h1", {}, "Approvals"),
    h("div", { class: "lede" }, "Everything waiting on you, across every Short. Uploads are always private; you make a video public in YouTube Studio."))),
  ...sections);
}

function reviewChecks(review) {
  if (!review) return h("div", { class: "muted small" }, "No review yet.");
  const checks = review.release_checks || {};
  const items = Object.entries(checks).map(([k, v]) => h("li", {}, `${k.replace(/_/g, " ")}: ${typeof v === "object" ? JSON.stringify(v) : v}`));
  return h("div", {}, h("span", { class: `badge ${review.decision === "pass" ? "done" : "blocked"}` }, `Agent 4: ${review.decision.toUpperCase()}`),
    items.length ? h("ul", { class: "checks small" }, items) : null);
}

function finalCard(f) {
  const name = `title-${f.render_id}`;
  const custom = h("input", { type: "text", maxlength: 100, placeholder: "Your own title", "aria-label": "Your own title" });
  const options = [...f.titles.map((t, i) => ({ t, i })), { t: null, i: "custom" }];
  const fs = h("fieldset", {}, h("legend", {}, "YouTube title"), options.map(({ t, i }) => h("label", { class: "choice" },
    h("input", { type: "radio", name, value: String(i), checked: i === 0 }), t === null ? custom : h("span", {}, t))));
  custom.addEventListener("focus", () => { fs.querySelector('input[value="custom"]').checked = true; });
  return h("article", { class: "card approval" },
    h("video", { src: f.video, controls: true, preload: "metadata", playsinline: true, "aria-label": `${f.code} final cut` }),
    h("div", { class: "side" },
      h("div", { class: "row" }, h("span", { class: "badge needs_you" }, "Final cut"), h("span", { class: "muted small mono" }, `${f.code} · render ${f.render_id} · ${f.sha256.slice(0, 12)}…`)),
      f.practice_file ? h("div", { class: "notice" }, `This is your practice cut ${f.practice_file}, unchanged.`) : null,
      h("h3", {}, `${f.character}: ${f.topic}`), reviewChecks(f.review), fs,
      h("div", { class: "row" },
        h("button", { class: "primary", type: "button", onclick: async () => {
          const pick = fs.querySelector(`input[name="${name}"]:checked`).value;
          const title = pick === "custom" ? custom.value.trim() : f.titles[Number(pick)];
          if (!title) return toast("Type your title or pick one of the options.", true);
          const ok = await confirmCost({ title: "Approve and upload privately", ok: "Approve & upload",
            text: `Approve exactly this cut of ${f.code} and upload it as a PRIVATE video titled “${title}”. Only you can see it until you make it public in YouTube Studio.` });
          if (ok) act(() => api("/api/approvals/final", { episode: f.code, render_id: f.render_id, sha256: f.sha256, title }));
        } }, "Approve & upload private"),
        h("button", { class: "ghost", type: "button", onclick: () => sendBack(f.code) }, "Send back to Agent 2"))));
}

function animaticCard(a) {
  return h("article", { class: "card approval" },
    h("video", { src: a.video, controls: true, preload: "metadata", playsinline: true, "aria-label": `${a.code} animatic` }),
    h("div", { class: "side" },
      h("div", { class: "row" }, h("span", { class: "badge needs_you" }, "Animatic"), h("span", { class: "muted small mono" }, `${a.code} · render ${a.render_id}`)),
      h("h3", {}, a.character), a.review ? h("div", {}, h("span", { class: `badge ${a.review.decision === "pass" ? "done" : "blocked"}` }, `Agent 4: ${a.review.decision.toUpperCase()}`),
        a.review.defect ? h("div", { class: "small" }, `${a.review.defect} → ${a.review.required_change}`) : null) : h("div", { class: "muted small" }, "Agent 4 hasn't reviewed it yet."),
      h("div", { class: "muted small" }, "Approving clears Kristen's narration for the final cut, which then renders (Google Cloud)."),
      h("div", { class: "row" },
        h("button", { class: "primary", type: "button", onclick: async () => {
          const ok = await confirmCost({ title: "Approve the animatic", ok: "Approve", account: "Google Cloud",
            text: `Approve this animatic of ${a.code}. The final cut renders next with Kristen's Gemini voice.` });
          if (ok) act(() => api("/api/approvals/animatic", { episode: a.code, render_id: a.render_id }));
        } }, "Approve animatic"),
        h("button", { class: "ghost", type: "button", onclick: () => sendBack(a.code) }, "Send back to Agent 2"))));
}

function cast3dCard(m) {
  const last = m.last;
  return h("article", { class: "card stack" },
    m.preview_url ? h("a", { href: m.preview_url, target: "_blank", rel: "noopener" },
      h("img", { src: m.preview_url, alt: `${m.name}: 3D model from the front, side, back, other side, and in a noir action shot`, style: "width:100%;height:auto;border-radius:8px" }))
      : h("div", { class: "notice" }, "No turnaround picture yet: run scripts/cast3d.sh turnaround " + m.slug),
    h("div", { class: "row" }, h("span", { class: "badge needs_you" }, "3D model"),
      h("span", { class: "muted small mono" }, `${m.file} · ${m.sha256.slice(0, 12)}…`)),
    h("h3", {}, m.name),
    m.changed_since_approval ? h("div", { class: "notice" }, "Rebuilt since you approved it: this is a new version.") : null,
    last && last.decision === "rejected" ? h("div", { class: "small muted" }, `Your last note: ${last.note}`) : null,
    h("div", { class: "muted small" }, "Front · side · back · side, in neutral light, then a noir action shot. Approving locks this exact file for use in Shorts; a rebuilt model comes back here."),
    h("div", { class: "row" },
      h("button", { class: "primary", type: "button", onclick: () => act(() => api("/api/approvals/cast3d", { slug: m.slug, sha256: m.sha256, decision: "approved" })) }, "Approve model"),
      h("button", { class: "ghost", type: "button", onclick: async () => {
        const note = await promptText(`Changes to ${m.name}`, "What should change? (hair, clothes, build, colours…)");
        if (note) act(() => api("/api/approvals/cast3d", { slug: m.slug, sha256: m.sha256, decision: "rejected", note }));
      } }, "Request changes")));
}

function imageCard(i) {
  return h("figure", { class: "thumb" },
    h("a", { href: i.url, target: "_blank", rel: "noopener" }, h("img", { src: i.url, alt: `${i.code} panel ${i.panel_id}, attempt ${i.attempt}`, loading: "lazy" })),
    h("figcaption", { class: "stack small" }, h("div", { class: "cap" }, h("span", {}, `${i.code} ${i.panel_id}`), h("span", { class: "muted" }, `try ${i.attempt}`)),
      h("div", { class: "row" },
        h("button", { class: "primary", type: "button", onclick: () => act(() => api("/api/approvals/image", { episode: i.code, panel: i.panel_id, decision: "approved" })) }, "Approve"),
        h("button", { class: "danger", type: "button", onclick: async () => {
          const note = await promptText(`Reject ${i.code} ${i.panel_id}`, "What should the next drawing fix?");
          if (note) act(() => api("/api/approvals/image", { episode: i.code, panel: i.panel_id, decision: "rejected", note }));
        } }, "Reject"))));
}

async function sendBack(code) {
  const note = await promptText(`Send ${code} back to Agent 2`, "What should change? Agent 2 rewrites the storyboard from this.");
  if (!note) return;
  const ok = await confirmCost({ title: `Send ${code} back`, ok: "Send back", account: "Anthropic",
    text: "Agent 2 rewrites the storyboard from your note. Work built on the current version (animatic, final cut) is cancelled and redone." });
  if (ok) act(() => api("/api/approvals/send-back", { episode: code, note }));
}

// --- chat --------------------------------------------------------------------------------------------------------
async function showChat() {
  const main = $("main");
  const draft = $("chat-text") ? $("chat-text").value : "";
  const [chats, msgs] = await Promise.all([api("/api/chats"), S.chatId ? api(`/api/chats/${S.chatId}`) : Promise.resolve([])]);
  const o = S.overview || {};
  const about = h("input", { type: "checkbox", id: "chat-about", checked: Boolean(S.episode) });
  const list = h("aside", { class: "card list stack", "aria-label": "Chats" },
    h("button", { class: "ghost", type: "button", onclick: () => { S.chatId = null; refresh(); } }, "+ New chat"),
    chats.map((c) => h("button", { type: "button", "aria-current": String(c.id === S.chatId), onclick: () => { S.chatId = c.id; refresh(); } },
      h("div", {}, c.title), h("div", { class: "muted small" }, `${c.code || "general"} · ${when(c.created_at)} · ${money(c.cost)}`))));
  const box = h("div", { class: "msgs", id: "chat-msgs" }, msgs.length ? msgs.map((m) => h("div", { class: `msg ${m.role === "user" ? "you" : "them"}` },
    h("div", { class: "who" }, m.role === "user" ? "You" : `Claude · ${money(m.cost)}`), m.content))
    : h("div", { class: "muted" }, "Ask about any Short, agent or rule. Claude can read the station's data and suggest what to do next, but it can't change anything."));
  const input = h("textarea", { id: "chat-text", rows: 3, maxlength: 8000, placeholder: "Message Claude…", "aria-label": "Message Claude" });
  input.value = draft;
  const send = h("button", { class: "primary", type: "button", disabled: !o.chat_ready, onclick: async () => {
    const message = input.value.trim();
    if (!message) return;
    if (!S.chatConfirmed) {
      const ok = await confirmCost({ title: "Ask Claude", text: "Each answer uses your Anthropic credits. You won't be asked again until you reload the page.",
        est: o.chat_estimate, account: "Anthropic", ok: "Send" });
      if (!ok) return;
      S.chatConfirmed = true;
    }
    input.value = "";
    box.append(h("div", { class: "msg you" }, h("div", { class: "who" }, "You"), message), h("div", { class: "msg them muted" }, "Claude is reading the station…"));
    box.scrollTop = box.scrollHeight;
    const r = await act(() => api("/api/chat", { chat_id: S.chatId, episode: about.checked ? S.episode : null, message }), { reload: false });
    if (r) S.chatId = r.chat_id;
    else input.value = message;
    refresh(true);
  } }, "Send");
  fill(main, 
    h("div", { class: "head" }, h("div", {}, h("h1", {}, "Chat with Claude"),
      h("div", { class: "lede" }, "Reads episodes, agent logs, grades and notes, and advises. It can't take actions."))),
    o.chat_ready ? null : h("p", { class: "notice" }, "Add ANTHROPIC_API_KEY to .env and restart the station to use the chat."),
    h("div", { class: "chat" }, list, h("section", { class: "card conv" }, box,
      h("label", { class: "choice small" }, about, S.episode ? `About ${S.episode} (Claude reads its six agents)` : "No Short selected"),
      input, h("div", { class: "row" }, h("span", { class: "muted small grow" }, `About ${money(o.chat_estimate)} per answer · Anthropic`), send))));
  box.scrollTop = box.scrollHeight;
}

// --- history -----------------------------------------------------------------------------------------------------
async function showHistory() {
  const q = new URLSearchParams({ type: S.history.type, q: S.history.q });
  const rows = await api(`/api/history?${q}`);
  const typing = document.activeElement && document.activeElement.id === "hist-q";
  const search = h("input", { id: "hist-q", type: "search", placeholder: "Search sessions…", value: S.history.q, "aria-label": "Search history" });
  let t;
  search.addEventListener("input", () => { clearTimeout(t); t = setTimeout(() => { S.history.q = search.value; refresh(); }, 350); });
  const filter = h("select", { "aria-label": "Filter by type", onchange: (e) => { S.history.type = e.target.value; refresh(); } },
    [["", "All types"], ["run", "Agent runs"], ["approval", "Approvals"], ["chat", "Chats"], ["note", "Notes"], ["task", "Drawing requests"], ["action", "Other actions"]]
      .map(([v, l]) => h("option", { value: v, selected: S.history.type === v }, l)));
  fill($("main"), 
    h("div", { class: "head" }, h("div", {}, h("h1", {}, "History"), h("div", { class: "lede" }, "Every past session: agent runs, approvals, chats, notes and requests, newest first.")),
      h("div", { class: "row" }, search, filter)),
    rows.length ? h("div", { class: "card scroll" }, h("table", {},
      h("thead", {}, h("tr", {}, ["When", "Type", "Short", "What happened", "Who", "Cost"].map((c) => h("th", {}, c)))),
      h("tbody", {}, rows.map((r) => h("tr", {}, h("td", { class: "small muted" }, when(r.at)), h("td", {}, h("span", { class: "pill" }, r.type)),
        h("td", { class: "mono" }, r.code || "—"), h("td", {}, r.what, r.type === "chat" ? [" ", h("a", { href: "#chat", onclick: (e) => { e.preventDefault(); S.chatId = Number(r.ref.split(":")[1]); go("chat"); } }, "Open")] : null),
        h("td", { class: "small muted" }, r.who || ""), h("td", {}, r.cost === null ? "" : money(r.cost)))))))
      : h("div", { class: "empty" }, "Nothing matches."));
  if (typing) { const s = $("hist-q"); s.focus(); s.setSelectionRange(s.value.length, s.value.length); }
}

// --- new project -----------------------------------------------------------------------------------------------
async function loadTopics() {
  const q = $("topic-q").value;
  try {
    const topics = await api(`/api/topics?q=${encodeURIComponent(q)}`);
    $("topics").replaceChildren(...(topics.length ? topics.map((t) => h("div", { class: "topic" },
      h("div", {}, h("div", {}, h("b", {}, `${t.code} · ${t.character}`), ` — ${t.topic}`),
        h("div", { class: "small muted" }, `${t.film || ""}${t.clip_title ? ` · “${t.clip_title}”` : ""} · comic lead: ${t.comic_lead}`)),
      h("button", { class: "primary", type: "button", onclick: async () => {
        $("projects").close();
        const ok = await confirmCost({ title: `Start ${t.code}`, ok: "Start",
          text: `Make ${t.code} (${t.character}) live and queue Agent 1 to research it. Each research run is capped at $${S.overview.research_cap}.`,
          est: S.overview.research_cap, account: "Anthropic + Firecrawl" });
        if (!ok) return;
        const r = await act(() => api("/api/projects", { episode: t.code }), { reload: false });
        if (r) { S.episode = t.code; go("a1"); refresh(true); }
      } }, "Start"))) : [h("div", { class: "empty" }, "No startable topic matches (held and started topics are hidden).")]));
  } catch (e) { toast(e.message, true); }
}

// --- boot ---------------------------------------------------------------------------------------------------------
function boot() {
  $("episode").addEventListener("change", (e) => { S.episode = e.target.value; refresh(true); });
  $("spend-btn").addEventListener("click", (e) => {
    const sp = $("spend");
    sp.hidden = !sp.hidden;
    e.currentTarget.setAttribute("aria-expanded", String(!sp.hidden));
  });
  $("new-project").addEventListener("click", () => { $("projects").showModal(); $("topic-q").value = ""; loadTopics(); $("topic-q").focus(); });
  let t;
  $("topic-q").addEventListener("input", () => { clearTimeout(t); t = setTimeout(loadTopics, 300); });
  document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(true); });
  window.addEventListener("hashchange", () => {
    const t = location.hash.slice(1);
    if (TABS.some((x) => x.id === t) && t !== S.tab) go(t);
  });
  renderTabs();
  refresh(true);
}
document.addEventListener("DOMContentLoaded", boot);
