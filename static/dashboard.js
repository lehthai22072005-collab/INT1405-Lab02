"use strict";
const ids = [1, 4, 8, 12];
const names = { 1: "A", 4: "B", 8: "C", 12: "D" };
let state = null, selected = 1, route = [], busy = false, refreshing = false;
const $ = id => document.getElementById(id);
const escapeHtml = value => String(value).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const address = peer => `${peer.host}:${peer.port}`;
const time = stamp => new Date(stamp * 1000).toLocaleTimeString("vi-VN");

function showMobile(view) {
  document.querySelector(".workspace").dataset.view = view;
  document.querySelectorAll(".mobile-nav button").forEach(button => {
    const active = button.dataset.view === view;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function showInspector(view) {
  document.querySelectorAll("[data-inspector]").forEach(button => {
    const active = button.dataset.inspector === view;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
    document.getElementById(`view-${button.dataset.inspector}`).hidden = !active;
  });
}

function showLog(view) {
  document.querySelectorAll("[data-log]").forEach(button => {
    const active = button.dataset.log === view;
    button.classList.toggle("active", active);
    button.setAttribute("aria-selected", String(active));
  });
  $("events").hidden = view !== "events";
  $("tcp-panel").hidden = view !== "tcp";
}

document.querySelectorAll("[data-inspector]").forEach(button => button.addEventListener("click", () => showInspector(button.dataset.inspector)));
document.querySelectorAll("[data-log]").forEach(button => button.addEventListener("click", () => showLog(button.dataset.log)));
document.querySelectorAll(".mobile-nav button").forEach(button => button.addEventListener("click", () => showMobile(button.dataset.view)));

for (const id of ids) {
  const button = document.createElement("button");
  button.type = "button"; button.className = "node-card"; button.dataset.id = id;
  button.innerHTML = `<span class="node-avatar">${names[id]}</span><span class="node-text"><b>Node ${names[id]} <small>ID ${id}</small></b><span class="node-address">—</span></span><span class="node-status">Offline</span>`;
  button.addEventListener("click", () => select(id));
  $("nodes").append(button);
}

function select(id) {
  if (selected !== id) $("raw-log").textContent = "Bấm “Đọc log” để xem log của node đang chọn.";
  selected = id;
  showMobile("detail");
  if (state) { renderCards(); renderDetail(); renderRing(); }
}

function renderCards() {
  for (const node of state.nodes) {
    const card = document.querySelector(`.node-card[data-id="${node.id}"]`);
    card.className = `node-card ${node.online ? "online" : "offline"} ${node.id === selected ? "selected" : ""}`;
    card.setAttribute("aria-pressed", String(node.id === selected));
    card.querySelector(".node-address").textContent = `127.0.0.1:${node.port}`;
    card.querySelector(".node-status").textContent = node.online ? "Online" : "Offline";
  }
}

function position(id, radius = 166) {
  const angle = id / 16 * Math.PI * 2 - Math.PI / 2;
  return { x: 280 + Math.cos(angle) * radius, y: 226 + Math.sin(angle) * radius };
}

function edge(from, to, highlight = false) {
  if (from === to) return "";
  const a = position(from), b = position(to);
  const distance = Math.hypot(b.x - a.x, b.y - a.y);
  const ux = (b.x - a.x) / distance, uy = (b.y - a.y) / distance;
  return `<line x1="${a.x + ux * 29}" y1="${a.y + uy * 29}" x2="${b.x - ux * 36}" y2="${b.y - uy * 36}" class="${highlight ? "route-edge" : "successor-edge"}" marker-end="url(#${highlight ? "gold" : "green"})"/>`;
}

function renderRing() {
  let html = `<defs><marker id="green" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10Z" fill="#59d3aa"/></marker><marker id="gold" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10Z" fill="#ffc36c"/></marker></defs><circle cx="280" cy="226" r="166" class="ring-track"/>`;
  for (let id = 0; id < 16; id++) {
    const p = position(id), text = position(id, 207);
    html += `<circle cx="${p.x}" cy="${p.y}" r="3" fill="#8da3bf"/><text x="${text.x}" y="${text.y + 4}" class="position-label">${id}</text>`;
  }
  for (const node of state.nodes.filter(n => n.online)) {
    const successor = node.state.successors[0];
    if (state.nodes.some(n => n.id === successor.id && n.online)) html += edge(node.id, successor.id);
  }
  for (const step of route) html += edge(step.at, step.next.id, true);
  const live = state.nodes.filter(n => n.online).length;
  html += `<text x="280" y="211" class="ring-caption">CHORD RING</text><text x="280" y="245" class="ring-total">${live}<tspan class="ring-denominator"> / 4 online</tspan></text><text x="280" y="270" class="ring-subtitle">Không gian ID: 0–15</text>`;
  for (const node of state.nodes) {
    const p = position(node.id);
    html += `<g class="ring-node ${node.online ? "live" : "dead"} ${node.id === selected ? "chosen" : ""}" data-id="${node.id}" role="button" tabindex="0" aria-label="Xem node ${names[node.id]}, ID ${node.id}, ${node.online ? "online" : "offline"}"><circle cx="${p.x}" cy="${p.y}" r="27"/><text x="${p.x}" y="${p.y + 6}">${names[node.id]}</text></g>`;
  }
  $("ring").innerHTML = html;
  $("ring").querySelectorAll(".ring-node").forEach(node => {
    node.addEventListener("click", () => select(Number(node.dataset.id)));
    node.addEventListener("keydown", event => { if (event.key === "Enter" || event.key === " ") { event.preventDefault(); select(Number(node.dataset.id)); } });
  });
  $("ring-status").textContent = live === 0 ? "Chưa có vòng" : state.stable ? "Vòng đã ổn định" : "Đang cập nhật vòng";
  $("ring-status").className = `pill ${state.stable ? "stable" : ""}`;
}

function renderDetail() {
  const node = state.nodes.find(n => n.id === selected), info = node.state;
  $("detail-title").textContent = `Node ${names[selected]} · ID ${selected}`;
  $("restart").disabled = busy || Boolean(node.online);
  const predecessor = info?.predecessor;
  $("detail-state").textContent = node.online
    ? `127.0.0.1:${node.port}   ·   Predecessor: ${predecessor ? predecessor.id : "—"}   ·   Successor list: ${info.successors.map(p => p.id).join(" → ")}`
    : `Node offline · địa chỉ gần nhất 127.0.0.1:${node.port} · dữ liệu RAM đã mất. Khởi động lại để tham gia vòng.`;
  $("fingers").innerHTML = info ? info.fingers.map(f => `<tr><td>+${2 ** (f.index - 1)}</td><td>${f.start}</td><td>N${f.peer.id}</td><td>${escapeHtml(address(f.peer))}</td></tr>`).join("") : '<tr><td colspan="4" class="empty">Bảng định tuyến được dựng lại khi node online.</td></tr>';
  $("registry").innerHTML = info && Object.keys(info.registry).length
    ? Object.entries(info.registry).sort((a, b) => Number(a[0]) - Number(b[0])).map(([key, record]) => `<div><span>Khóa <b>${escapeHtml(key)}</b></span><code>${escapeHtml(address(record))}</code></div>`).join("")
    : '<p class="empty">Chọn một node online để xem registry đang phục vụ.</p>';
  const inbox = info?.inbox || [];
  $("message-count").textContent = info?.message_count ?? 0;
  $("inbox").innerHTML = inbox.length ? [...inbox].reverse().map(m => `<article class="mail"><div><b>${escapeHtml(m.sender)}</b><time>${time(m.received_at)}</time></div><p>${escapeHtml(m.message)}</p><small>Đã nhận trong RAM · ${escapeHtml(m.message_id.slice(0, 8))}</small></article>`).join("") : '<p class="empty inbox-empty">Không có tin trong RAM. Node cần online để nhận tin; khởi động lại sẽ xóa hộp thư cũ.</p>';
}

function renderEvents() {
  $("events").innerHTML = state.events.length ? [...state.events].reverse().map(e => `<div class="event ${escapeHtml(e.kind)}"><time>${time(e.timestamp)}</time><span class="event-dot"></span><p>${escapeHtml(e.message)}</p></div>`).join("") : '<p class="empty">Các thao tác sẽ xuất hiện tại đây.</p>';
}

async function refresh() {
  if (refreshing) return;
  refreshing = true;
  try {
    const response = await fetch("/api/state");
    if (!response.ok) throw new Error("Không đọc được trạng thái.");
    state = await response.json();
    $("connection").textContent = "● Dashboard đang kết nối";
    $("connection").className = "connection connected";
    renderCards(); renderRing(); renderDetail(); renderEvents();
  } catch (error) {
    $("connection").textContent = "● Mất kết nối dashboard";
    $("connection").className = "connection disconnected";
  } finally { refreshing = false; }
}

async function action(path, body, pending) {
  if (busy) return null;
  busy = true;
  document.querySelectorAll(".action").forEach(button => { button.disabled = true; });
  $("notice").className = "notice pending";
  $("notice").textContent = pending;
  try {
    const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Thao tác không thành công.");
    $("notice").className = "notice success";
    $("notice").textContent = result.message || "Thao tác đã hoàn tất.";
    return result;
  } catch (error) {
    $("notice").className = "notice error";
    $("notice").textContent = error.message;
    return null;
  } finally {
    // Keep controls locked until the post-action snapshot has finished, so a
    // second action cannot overlap the previous action's refresh/result update.
    await refresh();
    busy = false;
    document.querySelectorAll(".action").forEach(button => { button.disabled = false; });
    if (state) renderDetail();
  }
}

function showTrace(result, message) {
  route = result.trace;
  $("outcome").textContent = message;
  $("elapsed").textContent = `${result.elapsed_ms} ms`;
  $("trace").innerHTML = route.map(step => `<li><b>N${step.at} → N${step.next.id}</b><span>${escapeHtml(step.reason)}</span></li>`).join("");
  if (state) renderRing();
}

$("start-all").addEventListener("click", () => action("/api/start", { node: "all" }, "Đang khởi động 4 tiến trình và chờ vòng ổn định…"));
$("stop-all").addEventListener("click", () => action("/api/stop-all", {}, "Đang dừng các node và giải phóng dữ liệu RAM…"));
$("restart").addEventListener("click", () => action("/api/start", { node: selected }, `Đang khởi động lại node ${names[selected]} và xây dựng lại định tuyến…`));
$("refresh").addEventListener("click", refresh);
$("move-form").addEventListener("submit", async event => {
  event.preventDefault();
  const node = Number($("move-node").value);
  const result = await action("/api/move", { node, port: Number($("move-port").value) }, `Đang chuyển nhà cho ${names[node]}. Chờ cập nhật địa chỉ và finger table…`);
  if (result) select(node);
});
$("crash-form").addEventListener("submit", async event => {
  event.preventDefault();
  const node = Number($("crash-node").value);
  const result = await action("/api/stop", { node }, `Đã yêu cầu ngắt ${names[node]}. Đang chờ các node tự phát hiện và sửa vòng…`);
  if (result) select(node);
});
$("send-form").addEventListener("submit", async event => {
  event.preventDefault();
  const source = Number($("source").value), target = Number($("target").value);
  const result = await action("/api/send", { source, target, message: $("message").value }, `${names[source]} đang tra cứu địa chỉ của ${names[target]} và chờ ACK…`);
  if (result) {
    showTrace({ ...result.result, elapsed_ms: result.elapsed_ms }, `Đã nhận ACK từ ${names[target]} tại ${address(result.result.destination)}. Tin đã được nhận trong RAM.`);
    select(target);
    showInspector("inbox");
  } else { route = []; $("outcome").textContent = "Gửi chưa được xác nhận. Xem thông báo lỗi phía trên."; $("trace").replaceChildren(); $("elapsed").textContent = ""; if (state) renderRing(); }
});
$("lookup-form").addEventListener("submit", async event => {
  event.preventDefault();
  const key = Number($("lookup-key").value);
  const result = await action("/api/lookup", { source: Number($("source").value), key }, `Đang tra cứu khóa ${key} bằng finger table…`);
  if (result) showTrace(result, `Khóa ${key} do node ${names[result.owner.id]} (ID ${result.owner.id}) quản lý.`);
});
$("load-logs").addEventListener("click", async () => {
  showLog("tcp");
  try { const response = await fetch(`/api/logs/${selected}`); const result = await response.json(); $("raw-log").textContent = result.lines.join("\n") || "Chưa có log."; }
  catch { $("raw-log").textContent = "Không đọc được log. Kiểm tra dashboard đang chạy."; }
});
refresh();
setInterval(refresh, 1500);
