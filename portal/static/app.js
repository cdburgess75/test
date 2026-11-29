"use strict";
const $ = (id) => document.getElementById(id);
const BANDS = [["160", 1840000], ["80", 3573000], ["60", 5357000], ["40", 7074000],
  ["30", 10136000], ["20", 14074000], ["17", 18100000], ["15", 21074000],
  ["12", 24915000], ["10", 28074000]];

let ws, rate = 16000, status = {}, audioCtx, gain, playHead = 0, listening = false;
let mic = null, transmitting = false;

function fmtFreq(hz) {
  const s = String(hz).padStart(7, "0");
  return s.slice(0, -6) + "." + s.slice(-6, -3) + "." + s.slice(-3);
}
function send(obj) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(obj)); }
function setFreq(hz) { if (hz > 0) send({ type: "freq", hz: Math.round(hz) }); }

function connect() {
  ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
  ws.binaryType = "arraybuffer";
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") { if (listening) playPcm(ev.data); return; }
    const m = JSON.parse(ev.data);
    if (m.type === "hello") { rate = m.rate; buildModes(m.modes); }
    else if (m.type === "status") render(m);
    else if (m.type === "ptt" && !m.ok) { stopTx(); $("pttNote").textContent = "TX refused (another user is transmitting, TX disabled, or CAT error)"; }
    else if (m.type === "error") console.warn(m.msg);
  };
  ws.onclose = () => { render({ connected: false }); stopTx(); setTimeout(connect, 2000); };
}

function render(s) {
  status = s;
  $("conn").textContent = s.connected ? "rig online" : (ws && ws.readyState === 1 ? "rig offline" : "portal offline");
  $("conn").className = "pill " + (s.connected ? "on" : "off");
  if (!s.connected) return;
  $("freq").textContent = fmtFreq(s.freq);
  $("mode").textContent = s.mode;
  $("bw").textContent = s.passband ? (s.passband / 1000).toFixed(1) + " kHz" : "";
  $("tx").classList.toggle("hidden", !s.ptt);
  document.querySelectorAll("#modes button").forEach((b) => b.classList.toggle("sel", b.textContent === s.mode));
  if (s.smeter === null || s.smeter === undefined) { $("slabel").textContent = "S-meter not reported"; }
  else {
    const pct = Math.max(0, Math.min(100, (s.smeter + 54) / 114 * 100)); // S0=-54dB .. S9+60
    $("smeter").style.width = pct + "%";
    $("slabel").textContent = s.smeter <= 0 ? "S" + Math.max(0, Math.round((s.smeter + 54) / 6)) : "S9+" + s.smeter + " dB";
  }
  $("ptt").disabled = !s.allow_tx || !window.isSecureContext;
}

function buildModes(modes) {
  $("modes").innerHTML = "";
  modes.forEach((md) => {
    const b = document.createElement("button");
    b.textContent = md; b.onclick = () => send({ type: "mode", mode: md, passband: 0 });
    $("modes").appendChild(b);
  });
}
BANDS.forEach(([name, hz]) => {
  const b = document.createElement("button");
  b.textContent = name + "m"; b.onclick = () => setFreq(hz);
  $("bands").appendChild(b);
});

// --- tuning ---
const step = () => Number($("step").value);
const tune = (dir) => status.freq && setFreq(Math.round(status.freq / step()) * step() + dir * step());
$("up").onclick = () => tune(1);
$("dn").onclick = () => tune(-1);
$("freq").addEventListener("wheel", (e) => { e.preventDefault(); tune(e.deltaY < 0 ? 1 : -1); }, { passive: false });
$("freqForm").onsubmit = (e) => { e.preventDefault(); setFreq(parseFloat($("freqIn").value) * 1000); $("freqIn").value = ""; };
document.addEventListener("keydown", (e) => {
  if (e.target.tagName === "INPUT") return;
  if (e.key === "ArrowUp") tune(1); else if (e.key === "ArrowDown") tune(-1);
});

// --- RX audio ---
function ensureCtx() {
  if (!audioCtx) {
    audioCtx = new AudioContext();
    gain = audioCtx.createGain(); gain.connect(audioCtx.destination);
    gain.gain.value = Number($("vol").value);
  }
  return audioCtx.resume();
}
function playPcm(buf) {
  const i16 = new Int16Array(buf), ab = audioCtx.createBuffer(1, i16.length, rate), ch = ab.getChannelData(0);
  for (let i = 0; i < i16.length; i++) ch[i] = i16[i] / 32768;
  const src = audioCtx.createBufferSource(); src.buffer = ab; src.connect(gain);
  const now = audioCtx.currentTime;
  if (playHead < now || playHead > now + 0.5) playHead = now + 0.12; // (re)prime jitter buffer
  src.start(playHead); playHead += ab.duration;
}
$("listen").onclick = async () => {
  await ensureCtx(); listening = !listening;
  $("listen").textContent = listening ? "■ Mute" : "▶ Listen";
  $("listen").classList.toggle("sel", listening);
};
$("vol").oninput = () => gain && (gain.gain.value = Number($("vol").value));

// --- TX audio (browser mic -> 16 kHz S16 -> server) ---
async function startTx() {
  if (transmitting || $("ptt").disabled) return;
  await ensureCtx();
  if (!mic) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true } });
    const srcNode = audioCtx.createMediaStreamSource(stream);
    const proc = audioCtx.createScriptProcessor(4096, 1, 1);
    const ratio = audioCtx.sampleRate / rate;
    proc.onaudioprocess = (e) => {
      if (!transmitting) return;
      const inp = e.inputBuffer.getChannelData(0), n = Math.floor(inp.length / ratio), out = new Int16Array(n);
      for (let i = 0; i < n; i++) {
        let sum = 0, a = Math.floor(i * ratio), b = Math.floor((i + 1) * ratio);
        for (let j = a; j < b; j++) sum += inp[j];
        out[i] = Math.max(-1, Math.min(1, sum / (b - a))) * 32767;
      }
      if (ws.readyState === 1) ws.send(out.buffer);
    };
    srcNode.connect(proc); proc.connect(audioCtx.createGain()).connect(audioCtx.destination); // keep node alive, silent
    mic = proc;
  }
  transmitting = true; $("ptt").classList.add("active"); $("pttNote").textContent = "";
  send({ type: "ptt", on: true });
}
function stopTx() {
  if (!transmitting) return;
  transmitting = false; $("ptt").classList.remove("active");
  send({ type: "ptt", on: false });
}
const ptt = $("ptt");
ptt.addEventListener("pointerdown", (e) => { ptt.setPointerCapture(e.pointerId); startTx(); });
["pointerup", "pointercancel", "lostpointercapture"].forEach((ev) => ptt.addEventListener(ev, stopTx));
document.addEventListener("keydown", (e) => { if (e.code === "Space" && e.target.tagName !== "INPUT" && !e.repeat) { e.preventDefault(); startTx(); } });
document.addEventListener("keyup", (e) => { if (e.code === "Space") stopTx(); });
window.addEventListener("blur", stopTx);
if (!window.isSecureContext) $("pttNote").textContent = "Mic/TX needs HTTPS (see README). Receive works over plain HTTP.";

connect();
