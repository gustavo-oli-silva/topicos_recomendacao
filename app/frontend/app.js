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
async function play(f) {
  $("#p-title").textContent = f.track;
  $("#p-artist").textContent = f.artist + " · carregando prévia…";
  const p = await getPreview(f.track_id);
  if (!p?.preview) { $("#p-artist").textContent = f.artist + " · sem prévia no Deezer"; return; }
  $("#p-cover").src = p.cover || "";
  $("#p-artist").textContent = f.artist;
  $("#p-link").href = p.link; $("#p-link").textContent = "abrir no Deezer";
  const a = $("#audio"); a.src = p.preview; a.play().catch(() => {});
}

// --- cards --------------------------------------------------------------------------------------------
function card(f) {
  const d = document.createElement("div");
  d.className = "card" + (f.ouviu_depois ? " ok" : "");
  d.innerHTML = `<div class="cover"></div>
    ${f.ouviu_depois ? '<span class="badge">ouviu depois</span>' : ""}
    <button class="sim" title="Faixas parecidas">≈</button>
    <div class="t" title="${esc(f.track)}">${esc(f.track)}</div>
    <div class="a" title="${esc(f.artist)}">${esc(f.artist)}</div>`;
  cover(d.querySelector(".cover"), f);
  d.addEventListener("click", () => play(f));
  d.querySelector(".sim").addEventListener("click", (ev) => { ev.stopPropagation(); showSimilar(f.track_id); });
  return d;
}
function row(title, sub, faixas, cls = "row") {
  const s = document.createElement("div");
  s.className = cls;
  s.innerHTML = `<h2>${esc(title)}</h2>${sub ? `<div class="sub">${esc(sub)}</div>` : ""}<div class="cards"></div>`;
  const c = s.querySelector(".cards");
  faixas.forEach((f) => c.appendChild(card(f)));
  return s;
}
function item(f) {
  const d = document.createElement("div");
  d.className = "item";
  d.innerHTML = `<div class="cover"></div><div><div class="t">${esc(f.track)}</div><div class="a">${esc(f.artist)}</div></div>
    <span class="score">${f.score != null ? String(f.score).replace(".", ",") : ""}</span>`;
  cover(d.querySelector(".cover"), f);
  d.addEventListener("click", () => play(f));
  return d;
}
function column(title, sub, faixas, neural) {
  const c = document.createElement("div");
  c.className = "col" + (neural ? " neural" : "");
  c.innerHTML = `<h3>${esc(title)}</h3><div class="sub">${esc(sub)}</div>`;
  if (!faixas.length) c.insertAdjacentHTML("beforeend", '<div class="empty">nenhuma faixa encontrada</div>');
  faixas.forEach((f) => c.appendChild(item(f)));
  return c;
}

// --- recomendações ------------------------------------------------------------------------------------
async function loadUsers() {
  const users = await api("/api/users");
  const sel = $("#user");
  sel.innerHTML = users.map((u) =>
    `<option value="${u.user_id}">#${u.user_id} · ${esc(u.top_artistas.join(", "))} (${u.escutas.toLocaleString("pt-BR")} escutas)</option>`).join("");
  sel.addEventListener("change", loadRec);
  await loadRec();
}
async function loadRec() {
  const uid = $("#user").value, lam = $("#lam").value;
  $("#rows").innerHTML = '<div class="loading">Gerando candidatos e ranqueando…</div>';
  $("#history").innerHTML = ""; $("#timings").innerHTML = "";
  let r;
  try { r = await api(`/api/recommend/${uid}?mmr=${lam}`); }
  catch (e) { $("#rows").innerHTML = `<div class="loading">Erro: ${esc(e.message)}</div>`; return; }
  const t = r.tempos;
  const chips = [
    ["perfil", t.perfil_ms], ["geração de candidatos", t.candidatos_ms], ["ranqueamento", t.ranqueamento_ms],
    ["busca HNSW", t.hnsw_ms],
  ].filter(([, v]) => v != null).map(([k, v]) => `<span class="timing">${k}: <b>${fmtMs(v)}</b></span>`);
  chips.push(`<span class="timing hit">no top-10: <b>${r.acertos_top} de 10</b> ouvidas depois (de ${r.novas_no_teste} faixas novas que ele ouviu em mar–jun/2009)</span>`);
  $("#timings").innerHTML = chips.join("");
  $("#user-info").textContent = "";
  $("#history").appendChild(row("Ouviu recentemente (antes de 01/03/2009)", "", r.historico));
  $("#rows").innerHTML = "";
  r.linhas.forEach((l) => $("#rows").appendChild(row(l.titulo, l.subtitulo, l.faixas)));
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
