// Chama a API do backend e monta as fileiras, a busca e o player.
const $ = (s) => document.querySelector(s);
const api = async (path) => {
  const r = await fetch(path);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json();
};
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtMs = (ms) => (ms < 10 ? ms.toFixed(1) : Math.round(ms)).toString().replace(".", ",") + " ms";

// --- abas ---------------------------------------------------------------------------------------------
document.querySelectorAll(".tab").forEach((b) => b.addEventListener("click", () => {
  document.querySelectorAll(".tab").forEach((x) => x.classList.toggle("active", x === b));
  document.querySelectorAll(".panel").forEach((p) => p.classList.toggle("active", p.id === b.dataset.tab));
}));

// --- capas: as que faltam são pedidas ao Deezer quando o card aparece --------------------------------
const previewCache = new Map();
async function getPreview(id) {
  if (!previewCache.has(id)) previewCache.set(id, api(`/api/preview/${id}`).catch(() => null));
  return previewCache.get(id);
}
const lazy = new IntersectionObserver((entries) => {
  for (const e of entries) {
    if (!e.isIntersecting) continue;
    lazy.unobserve(e.target);
    getPreview(e.target.dataset.id).then((p) => {
      if (p?.cover) e.target.style.backgroundImage = `url("${p.cover}")`;
      else e.target.textContent = "♪";
    });
  }
}, { rootMargin: "200px" });
function cover(el, f) {
  if (f.cover) el.style.backgroundImage = `url("${f.cover}")`;
  else { el.dataset.id = f.track_id; lazy.observe(el); }
}

// --- player -------------------------------------------------------------------------------------------
const audio = $("#audio");
// O que toca a seguir:
//  - ouvinte ao vivo: sempre a primeira recomendação ainda não tocada, recalculada após cada faixa (rádio);
//  - ouvinte do dataset: a fileira (ou coluna da busca) clicada e, quando ela acaba, as "Recomendadas para você".
// O "anterior" volta pelo que foi de fato tocado.
const queue = { list: [], pos: -1, repeat: "off" };  // repeat: off | all | one
const played = [];          // faixas tocadas, em ordem (para o "anterior")
const attempted = new Set(); // já tentadas (inclui as sem prévia), para a rádio não repeti-las
let lastRec = null, recReady = Promise.resolve();
let playSeq = 0;
function playFrom(lista, i) {
  queue.list = lista.slice(); queue.pos = i;
  play(queue.list[i]);
}
async function play(f, { back = false } = {}) {
  const seq = ++playSeq;
  attempted.add(f.track_id);
  $("#p-title").textContent = f.track;
  $("#p-artist").textContent = f.artist + " · carregando prévia…";
  const p = await getPreview(f.track_id);
  if (seq !== playSeq) return;  // outra faixa foi pedida enquanto esta carregava
  if (!p?.preview) {
    $("#p-artist").textContent = f.artist + " · sem prévia no Deezer";
    if (!back) setTimeout(() => seq === playSeq && next(true), 900);  // pula para a seguinte
    return;
  }
  $("#p-cover").src = p.cover || "";
  $("#p-artist").textContent = f.artist;
  $("#p-link").href = p.link; $("#p-link").textContent = "abrir no Deezer";
  audio.src = p.preview; audio.play().catch(() => {});
  if (!back) played.push(f);
  updateNextInfo();
  if (isLive()) recordListen(f);  // recalcula as recomendações; a próxima sai do perfil novo
}
// primeira faixa recomendada ainda não tentada
function fromRecs() {
  return lastRec?.linhas?.[0]?.faixas.find((x) => !attempted.has(x.track_id)) || null;
}
// a próxima faixa e de onde ela vem, sem tocar
function peekNext() {
  if (isLive()) { const f = fromRecs(); return f && { f, origem: "recomendada para você" }; }
  const n = queue.list.length;
  if (queue.pos + 1 < n) return { f: queue.list[queue.pos + 1], pos: queue.pos + 1, origem: "da fila" };
  if (queue.repeat === "all" && n) return { f: queue.list[0], pos: 0, origem: "da fila, do início" };
  const f = fromRecs();
  return f && { f, origem: "recomendada para você" };
}
async function next(auto = false) {
  if (isLive()) await recReady;  // espera as recomendações da última escuta
  const nx = peekNext();
  if (!nx) { if (!auto) audio.currentTime = audio.duration || 0; return; }
  if (nx.pos != null) queue.pos = nx.pos;
  else { queue.list = []; queue.pos = -1; }  // saiu da fila: segue pelas recomendações
  play(nx.f);
}
function updateNextInfo() {
  const nx = peekNext();
  $("#p-next").disabled = !nx;
  $("#p-prev").disabled = played.length === 0;
  $("#p-upnext").innerHTML = nx
    ? `A seguir: <b>${esc(nx.f.track)}</b> · ${esc(nx.f.artist)} <span class="origem">(${nx.origem})</span>` : "";
}
$("#p-prev").addEventListener("click", () => {
  if (audio.currentTime > 3 || played.length < 2) { audio.currentTime = 0; return; }  // como no Spotify
  played.pop();
  const f = played[played.length - 1];
  const i = queue.list.findIndex((x) => x.track_id === f.track_id);
  if (i >= 0) queue.pos = i;
  play(f, { back: true });
});
$("#p-next").addEventListener("click", () => next());
$("#p-repeat").addEventListener("click", () => {
  const next = { off: "all", all: "one", one: "off" }[queue.repeat];
  queue.repeat = next;
  $("#p-repeat").dataset.mode = next;
  $("#p-repeat").title = { off: "Repetir", all: "Repetir a fila", one: "Repetir a faixa" }[next];
  updateNextInfo();
});
audio.addEventListener("ended", () => {
  if (queue.repeat === "one") { audio.currentTime = 0; audio.play(); }
  else next(true);
});

// controles do player: play/pause e barra de progresso clicável
const fmtTime = (s) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;
$("#p-play").addEventListener("click", () => (audio.paused ? audio.play() : audio.pause()));
audio.addEventListener("play", () => { $("#p-play").classList.add("playing"); $("#p-play").disabled = false; });
audio.addEventListener("pause", () => $("#p-play").classList.remove("playing"));
audio.addEventListener("timeupdate", () => {
  const d = audio.duration || 30;
  $("#p-fill").style.width = `${(100 * audio.currentTime) / d}%`;
  $("#p-cur").textContent = fmtTime(audio.currentTime);
  $("#p-dur").textContent = fmtTime(d);
});
$("#p-track").addEventListener("click", (e) => {
  if (!audio.duration) return;
  const r = e.currentTarget.getBoundingClientRect();
  audio.currentTime = ((e.clientX - r.left) / r.width) * audio.duration;
});

// volume: arrastar ou clicar na barra, botão de mudo, setas ↑/↓ e roda do mouse; lembrado entre visitas
const VOL_KEY = "volume";
let lastVol = 0.8;
function setVolume(v) {
  v = Math.min(1, Math.max(0, v));
  audio.volume = v; audio.muted = v === 0;
  if (v > 0) lastVol = v;
  localStorage.setItem(VOL_KEY, v);
}
function renderVolume() {
  const v = audio.muted ? 0 : audio.volume;
  $("#p-vol-fill").style.width = `${v * 100}%`;
  $("#p-mute").dataset.level = v === 0 ? "0" : v < 0.5 ? "1" : "2";
  $("#p-mute").title = v === 0 ? "Ativar som" : "Silenciar";
}
audio.addEventListener("volumechange", renderVolume);
const volFromEvent = (e) => {
  const r = $("#p-vol").getBoundingClientRect();
  return (e.clientX - r.left) / r.width;
};
$("#p-vol").addEventListener("pointerdown", (e) => {
  const bar = e.currentTarget;
  bar.setPointerCapture(e.pointerId);
  setVolume(volFromEvent(e));
  const move = (ev) => setVolume(volFromEvent(ev));
  bar.addEventListener("pointermove", move);
  bar.addEventListener("pointerup", () => bar.removeEventListener("pointermove", move), { once: true });
});
$("#p-vol").addEventListener("wheel", (e) => { e.preventDefault(); setVolume(audio.volume - Math.sign(e.deltaY) * 0.05); },
  { passive: false });
$("#p-mute").addEventListener("click", () => setVolume(audio.muted || audio.volume === 0 ? lastVol : 0));
document.addEventListener("keydown", (e) => {
  if (e.target.matches("input, select, textarea")) return;
  if (e.key === "ArrowUp") { e.preventDefault(); setVolume(audio.volume + 0.1); }
  if (e.key === "ArrowDown") { e.preventDefault(); setVolume(audio.volume - 0.1); }
});
setVolume(+(localStorage.getItem(VOL_KEY) ?? 0.8));
renderVolume();

// --- ouvinte ao vivo: o histórico é o que foi tocado nesta sessão (guardado no navegador) ------------
const LIVE = "live", LIVE_KEY = "escutas_ao_vivo";
const isLive = () => $("#user").value === LIVE;
const liveListens = () => JSON.parse(localStorage.getItem(LIVE_KEY) || "[]");
function recordListen(f) {
  const l = liveListens();
  l.push({ track_id: f.track_id, ts: new Date().toISOString() });
  localStorage.setItem(LIVE_KEY, JSON.stringify(l.slice(-500)));
  loadRec();
}
function updateLiveUi() {
  const live = isLive();
  $("#live-reset").classList.toggle("hidden", !live);
  if (live) $("#user-info").textContent = `${liveListens().length} escutas nesta sessão`;
}
$("#live-reset").addEventListener("click", () => { localStorage.removeItem(LIVE_KEY); attempted.clear(); loadRec(); });

// --- cards --------------------------------------------------------------------------------------------
function card(f, lista = [f], i = 0) {
  const d = document.createElement("div");
  d.className = "card" + (f.ouviu_depois ? " ok" : "");
  d.innerHTML = `<div class="cover"></div>
    ${f.ouviu_depois ? '<span class="badge">ouviu depois</span>' : ""}
    <button class="sim" title="Faixas parecidas">≈</button>
    <div class="t" title="${esc(f.track)}">${esc(f.track)}</div>
    <div class="a" title="${esc(f.artist)}">${esc(f.artist)}</div>`;
  cover(d.querySelector(".cover"), f);
  d.addEventListener("click", () => playFrom(lista, i));
  d.querySelector(".sim").addEventListener("click", (ev) => { ev.stopPropagation(); showSimilar(f.track_id); });
  return d;
}
function row(title, sub, faixas, cls = "row") {
  const s = document.createElement("div");
  s.className = cls;
  s.innerHTML = `<h2>${esc(title)}</h2>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}<div class="cards"></div>`;
  const c = s.querySelector(".cards");
  faixas.forEach((f, i) => c.appendChild(card(f, faixas, i)));
  return s;
}
function item(f, lista = [f], i = 0) {
  const d = document.createElement("div");
  d.className = "item";
  d.innerHTML = `<div class="cover"></div><div><div class="t">${esc(f.track)}</div><div class="a">${esc(f.artist)}</div></div>
    <span class="score">${f.score != null ? String(f.score).replace(".", ",") : ""}</span>`;
  cover(d.querySelector(".cover"), f);
  d.addEventListener("click", () => playFrom(lista, i));
  return d;
}
function column(title, sub, faixas, neural) {
  const c = document.createElement("div");
  c.className = "col" + (neural ? " neural" : "");
  c.innerHTML = `<h3>${esc(title)}</h3><div class="sub">${esc(sub)}</div>`;
  if (!faixas.length) c.insertAdjacentHTML("beforeend", '<div class="empty">nenhuma faixa encontrada</div>');
  faixas.forEach((f, i) => c.appendChild(item(f, faixas, i)));
  return c;
}

// --- recomendações ------------------------------------------------------------------------------------
async function loadUsers() {
  const users = await api("/api/users");
  const sel = $("#user");
  sel.innerHTML = `<option value="${LIVE}">● Ao vivo (você): recomendações a partir do que você tocar</option>` +
    users.map((u) =>
    `<option value="${u.user_id}">#${u.user_id} · ${esc(u.top_artistas.join(", "))} (${u.escutas.toLocaleString("pt-BR")} escutas)</option>`).join("");
  sel.value = users.length ? users[0].user_id : LIVE;
  sel.addEventListener("change", () => { attempted.clear(); loadRec(); });  // outro ouvinte, outra rádio
  await loadRec();
}
let recSeq = 0;
// recReady fica com o pedido mais recente, para o "próxima" do ouvinte ao vivo esperar o perfil novo
function loadRec() { recReady = fetchRec(); return recReady; }
async function fetchRec() {
  const uid = $("#user").value, lam = $("#lam").value, live = isLive(), seq = ++recSeq;
  if (!$("#rows").children.length || !live) {
    $("#rows").innerHTML = '<div class="loading">Gerando candidatos e ranqueando…</div>';
    $("#history").innerHTML = ""; $("#timings").innerHTML = "";
  }
  let r;
  try {
    r = live
      ? await fetch(`/api/recommend/live?mmr=${lam}`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ listens: liveListens() }),
        }).then(async (x) => { if (!x.ok) throw new Error(`${x.status} ${await x.text()}`); return x.json(); })
      : await api(`/api/recommend/${uid}?mmr=${lam}`);
  } catch (e) { $("#rows").innerHTML = `<div class="loading">Erro: ${esc(e.message)}</div>`; return; }
  if (seq !== recSeq) return;  // uma resposta mais nova já foi pedida
  const t = r.tempos;
  const chips = [
    ["perfil", t.perfil_ms], ["geração de candidatos", t.candidatos_ms], ["ranqueamento", t.ranqueamento_ms],
    ["busca HNSW", t.hnsw_ms],
  ].filter(([, v]) => v != null).map(([k, v]) => `<span class="timing">${k}: <b>${fmtMs(v)}</b></span>`);
  if (!live) chips.push(`<span class="timing hit">no top-10: <b>${r.acertos_top} de 10</b> ouvidas depois (de ${r.novas_no_teste} faixas novas que ele ouviu em mar–jun/2009)</span>`);
  $("#timings").innerHTML = chips.join("");
  $("#user-info").textContent = "";
  $("#history").innerHTML = "";
  if (live) {
    const n = r.historico.length;
    if (n) $("#history").appendChild(row(`Você ouviu nesta sessão · ${n} ${n === 1 ? "faixa" : "faixas"}`, "", r.historico));
  }
  else $("#history").appendChild(row("Ouviu recentemente (antes de 01/03/2009)", "", r.historico));
  $("#rows").innerHTML = "";
  r.linhas.forEach((l) => $("#rows").appendChild(row(l.titulo, l.subtitulo, l.faixas)));
  lastRec = r;
  updateLiveUi();
  updateNextInfo();
}
$("#lam").addEventListener("input", () => { $("#lam-out").textContent = (+$("#lam").value).toFixed(1).replace(".", ","); });
$("#lam").addEventListener("change", loadRec);

// --- busca --------------------------------------------------------------------------------------------
const EXEMPLOS = ["calm solo piano", "heavy metal guitar riffs", "upbeat dance pop with female vocals",
  "sad acoustic love song", "jazz saxophone", "hip hop beat with rap", "ambient electronic soundscape", "radiohead"];
$("#chips").innerHTML = EXEMPLOS.map((q) => `<button class="chip">${esc(q)}</button>`).join("");
$("#chips").addEventListener("click", (e) => {
  if (e.target.classList.contains("chip")) { $("#q").value = e.target.textContent; doSearch(); }
});
$("#search-form").addEventListener("submit", (e) => { e.preventDefault(); doSearch(); });
async function doSearch() {
  const q = $("#q").value.trim();
  if (!q) return;
  const box = $("#search-results");
  box.innerHTML = '<div class="loading">Buscando…</div>';
  const r = await api(`/api/search?q=${encodeURIComponent(q)}`);
  const t = r.tempos, res = r.resultados;
  box.innerHTML = "";
  box.appendChild(column("Palavras-chave (BM25)", `conta palavras em comum com "artista - faixa" · ${fmtMs(t.lexical_ms)}`, res.lexical));
  box.appendChild(column("Significado do texto (MiniLM)", `embedding do nome "artista - faixa" · ${fmtMs(t.minilm_ms)}`, res.minilm, true));
  box.appendChild(column("Som da faixa (CLAP)", `embedding do áudio da prévia · ${t.clap_ms != null ? fmtMs(t.clap_ms) : "indisponível"}`, res.clap, true));
  box.appendChild(column("Híbrido (MiniLM + CLAP)", `fusão das duas listas por posição (RRF) · ${t.hibrido_ms != null ? fmtMs(t.hibrido_ms) : "indisponível"}`, res.hibrido, true));
  $("#search-info").innerHTML = `Mesmo catálogo para todos: <b>${r.catalogo.toLocaleString("pt-BR")}</b> faixas com prévia de áudio. ` +
    `O de palavras-chave só vê o texto <em>artista - faixa</em>; o MiniLM entende o significado desse texto; o CLAP compara a consulta com o <strong>som</strong>; ` +
    `o híbrido junta o que o MiniLM e o CLAP encontraram numa lista só.`;
}

// --- faixas parecidas ---------------------------------------------------------------------------------
async function showSimilar(id) {
  $("#similar").classList.remove("hidden");
  const body = $("#similar-body");
  body.innerHTML = '<div class="loading">Buscando vizinhos…</div>';
  const r = await api(`/api/similar/${id}`);
  body.innerHTML = `<h2>Parecidas com ${esc(r.faixa.track)} <span class="muted">· ${esc(r.faixa.artist)}</span></h2><div class="cols"></div>`;
  const cols = body.querySelector(".cols");
  cols.appendChild(column("item2vec (comportamento)", "ouvidas nas mesmas sessões · HNSW", r.item2vec, true));
  cols.appendChild(column("CLAP (som)", "áudio parecido · só faixas com prévia", r.clap, true));
}
$("#similar-close").addEventListener("click", () => $("#similar").classList.add("hidden"));
$("#similar").addEventListener("click", (e) => { if (e.target.id === "similar") $("#similar").classList.add("hidden"); });

// links diretos: #busca=<consulta> abre a busca; #usuario=<id> escolhe o ouvinte
const hash = new URLSearchParams(location.hash.slice(1));
loadUsers().then(() => {
  if (hash.get("usuario")) { $("#user").value = hash.get("usuario"); loadRec(); }
}).catch((e) => { $("#rows").innerHTML = `<div class="loading">Erro ao carregar: ${esc(e.message)}</div>`; });
if (hash.get("busca")) {
  document.querySelector('.tab[data-tab="busca"]').click();
  $("#q").value = hash.get("busca"); doSearch();
}
