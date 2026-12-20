/* ==========================================================================
   SantaRelay — Festive Enhancements, Inline SVG Art & Web Audio Chimes
   Zero-dependency, offline-safe, safely guarded for non-browser test runners.
   ========================================================================== */

(function initSantaRelayFestive(global) {
  const SNOW_KEY = "santarelay_snow_enabled";
  const SOUND_KEY = "santarelay_sound_enabled";
  const MUSIC_KEY = "santarelay_music_enabled";

  function readFlag(key, fallback) {
    try {
      const v = global.localStorage?.getItem(key);
      if (v === "on") return true;
      if (v === "off") return false;
      return fallback;
    } catch {
      return fallback;
    }
  }

  function writeFlag(key, enabled) {
    try {
      global.localStorage?.setItem(key, enabled ? "on" : "off");
    } catch {}
  }

  function safeEsc(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  /* ------------------------------------------------------------------------
     Gentle Ambient Snowfall (Toggleable)
     ------------------------------------------------------------------------ */
  function isSnowEnabled() {
    return readFlag(SNOW_KEY, true);
  }

  function applySnowState(enabled) {
    if (typeof document === "undefined" || !document.body) return;
    document.body.classList?.toggle("snow-off", !enabled);
    document.querySelectorAll?.("[data-snow-toggle]").forEach((btn) => {
      btn.setAttribute?.("aria-pressed", enabled ? "true" : "false");
      const label = btn.querySelector?.("[data-toggle-label]");
      if (label) label.textContent = enabled ? "Snow on" : "Snow off";
    });
  }

  function mountSnowLayer() {
    if (typeof document === "undefined" || !document.body) return;
    if (document.getElementById("santaSnowLayer")) return;
    const layer = document.createElement("div");
    layer.id = "santaSnowLayer";
    layer.className = "snow-layer";
    layer.setAttribute("aria-hidden", "true");
    const count = 22;
    for (let i = 0; i < count; i += 1) {
      const flake = document.createElement("span");
      flake.className = "snowflake";
      const size = (1.8 + (i % 4) * 0.9).toFixed(1);
      const left = ((i * 4.7 + (i % 3) * 1.9) % 100).toFixed(1);
      const dur = (11 + (i % 7) * 2.4).toFixed(1);
      const delay = (-(i * 1.3)).toFixed(1);
      const drift = (i % 2 === 0 ? 1 : -1) * (16 + (i % 5) * 9);
      const opacity = (0.28 + (i % 4) * 0.14).toFixed(2);
      flake.style.width = `${size}px`;
      flake.style.height = `${size}px`;
      flake.style.left = `${left}%`;
      flake.style.animationDuration = `${dur}s`;
      flake.style.animationDelay = `${delay}s`;
      flake.style.setProperty("--flake-drift", `${drift}px`);
      flake.style.setProperty("--flake-opacity", opacity);
      layer.appendChild(flake);
    }
    document.body.appendChild(layer);
    applySnowState(isSnowEnabled());
  }

  function toggleSnow() {
    const next = !isSnowEnabled();
    writeFlag(SNOW_KEY, next);
    applySnowState(next);
    return next;
  }

  /* ------------------------------------------------------------------------
     Web Audio API GPay-Style Synthesized Chimes (Zero MP3 Files)
     ------------------------------------------------------------------------ */
  let audioCtx = null;

  function isSoundEnabled() {
    return readFlag(SOUND_KEY, true);
  }

  function applySoundState(enabled) {
    if (typeof document === "undefined") return;
    document.querySelectorAll?.("[data-sound-toggle]").forEach((btn) => {
      btn.setAttribute?.("aria-pressed", enabled ? "true" : "false");
      const label = btn.querySelector?.("[data-toggle-label]");
      if (label) label.textContent = enabled ? "Chimes on" : "Muted";
    });
  }

  function getAudioContext() {
    const Ctx = global.AudioContext || global.webkitAudioContext;
    if (!Ctx) return null;
    if (!audioCtx) audioCtx = new Ctx();
    if (audioCtx.state === "suspended") audioCtx.resume?.().catch(() => {});
    return audioCtx;
  }

  function playNotes(notes) {
    if (!isSoundEnabled()) return;
    const ctx = getAudioContext();
    if (!ctx) return;
    const now = ctx.currentTime;
    for (const { freq, delay = 0, dur = 0.22, gain = 0.08, type = "sine" } of notes) {
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = type;
      osc.frequency.setValueAtTime(freq, now + delay);
      g.gain.setValueAtTime(0.0001, now + delay);
      g.gain.exponentialRampToValueAtTime(gain, now + delay + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, now + delay + dur);
      osc.connect(g);
      g.connect(ctx.destination);
      osc.start(now + delay);
      osc.stop(now + delay + dur + 0.03);
    }
  }

  function playSantaChime(kind = "confirm") {
    try {
      if (kind === "tap") {
        // Subtle soft tactile UI tap
        playNotes([
          { freq: 520, delay: 0, dur: 0.045, gain: 0.032, type: "sine" },
        ]);
      } else if (kind === "tick") {
        // Bright checklist / catalog pop
        playNotes([
          { freq: 660, delay: 0, dur: 0.055, gain: 0.04, type: "triangle" },
          { freq: 880, delay: 0.04, dur: 0.08, gain: 0.04, type: "sine" },
        ]);
      } else if (kind === "offer") {
        // Crisp double-pulse dispatch alert
        playNotes([
          { freq: 659.25, delay: 0, dur: 0.14, gain: 0.08, type: "triangle" },
          { freq: 880, delay: 0.14, dur: 0.24, gain: 0.09, type: "triangle" },
        ]);
      } else if (kind === "near") {
        // Bright ascending GPay-style arrival chime
        playNotes([
          { freq: 523.25, delay: 0, dur: 0.16, gain: 0.08 },
          { freq: 659.25, delay: 0.1, dur: 0.16, gain: 0.08 },
          { freq: 1046.5, delay: 0.2, dur: 0.34, gain: 0.1 },
        ]);
      } else if (kind === "fanfare" || kind === "complete") {
        // Celebratory festive Santa completion music (ascending arpeggio + warm chord)
        playNotes([
          { freq: 523.25, delay: 0, dur: 0.14, gain: 0.075, type: "triangle" },
          { freq: 659.25, delay: 0.1, dur: 0.14, gain: 0.08, type: "triangle" },
          { freq: 783.99, delay: 0.2, dur: 0.16, gain: 0.085, type: "sine" },
          { freq: 1046.5, delay: 0.3, dur: 0.42, gain: 0.1, type: "sine" },
          { freq: 659.25, delay: 0.32, dur: 0.36, gain: 0.05, type: "triangle" },
          { freq: 783.99, delay: 0.32, dur: 0.36, gain: 0.05, type: "triangle" },
        ]);
      } else if (kind === "alert") {
        // Subtle low warning tone
        playNotes([
          { freq: 311.13, delay: 0, dur: 0.22, gain: 0.08, type: "triangle" },
          { freq: 261.63, delay: 0.18, dur: 0.28, gain: 0.08, type: "triangle" },
        ]);
      } else {
        // Warm confirming chord (accept / billed / chat)
        playNotes([
          { freq: 587.33, delay: 0, dur: 0.16, gain: 0.07 },
          { freq: 783.99, delay: 0.08, dur: 0.22, gain: 0.07 },
        ]);
      }
    } catch {}
  }

  function launchSantaConfetti() {
    if (typeof document === "undefined" || !document.body) return;
    if (global.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches) return;
    let host = document.getElementById("santaConfettiHost");
    if (!host) {
      host = document.createElement("div");
      host.id = "santaConfettiHost";
      host.setAttribute("aria-hidden", "true");
      host.style.cssText = "position:fixed;inset:0;pointer-events:none;z-index:80;overflow:hidden;";
      document.body.appendChild(host);
    }
    const colors = ["#F5C451", "#21A068", "#67E8F9", "#D9414E", "#F8FAFC"];
    for (let i = 0; i < 28; i += 1) {
      const p = document.createElement("span");
      const left = (10 + Math.random() * 80).toFixed(1);
      const drift = ((Math.random() - 0.5) * 140).toFixed(0);
      const rot = (Math.random() * 540 - 270).toFixed(0);
      const delay = (Math.random() * 0.25).toFixed(2);
      const dur = (1.1 + Math.random() * 0.7).toFixed(2);
      p.style.cssText = `position:absolute;top:-12px;left:${left}%;width:8px;height:8px;border-radius:${i % 2 === 0 ? "50%" : "2px"};background:${colors[i % colors.length]};opacity:0.95;transition:transform ${dur}s cubic-bezier(.2,.7,.3,1) ${delay}s,opacity ${dur}s ease-out ${delay}s;`;
      host.appendChild(p);
      requestAnimationFrame(() => {
        p.style.transform = `translate3d(${drift}px, 85vh, 0) rotate(${rot}deg)`;
        p.style.opacity = "0";
      });
      setTimeout(() => p.remove(), 2200);
    }
  }

  let swRegPromise = null;

  function registerSantaServiceWorker() {
    if (typeof navigator === "undefined" || !("serviceWorker" in navigator)) return null;
    if (!swRegPromise) {
      swRegPromise = navigator.serviceWorker.register("/sw.js", { scope: "/" }).catch(() => null);
    }
    return swRegPromise;
  }

  const LIVE_NOTIF_TAG = "santarelay-live-order";

  async function sendBrowserNotification(title, body, tag = LIVE_NOTIF_TAG) {
    try {
      if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
      const isMobile = typeof navigator !== "undefined" && /Android|iPhone|iPad|iPod/i.test(navigator.userAgent || "");
      // Always reuse one stable tag so the OS overwrites the single live notifier instead of flooding
      const fixedTag = LIVE_NOTIF_TAG;

      // Desktop (Windows / macOS): native Notification overwrites the single live toast in place
      if (!isMobile && typeof Notification === "function") {
        try {
          const n = new Notification(title, {
            body: body || "",
            tag: fixedTag,
            renotify: false,
            silent: false,
          });
          n.onclick = () => { try { global.focus?.(); n.close(); } catch {} };
          return;
        } catch {
          // Fall through to Service Worker if direct constructor is restricted
        }
      }

      // Mobile (Android Chrome / PWA): Service Worker overwrites the single shade notification
      if (typeof navigator !== "undefined" && "serviceWorker" in navigator) {
        const reg = (await registerSantaServiceWorker()) || (await navigator.serviceWorker.ready.catch(() => null));
        if (reg && typeof reg.showNotification === "function") {
          await reg.showNotification(title, {
            body: body || "",
            tag: fixedTag,
            renotify: false,
            vibrate: [120, 60, 120],
            data: { url: "/" },
          });
          return;
        }
      }
      if (typeof Notification === "function") {
        new Notification(title, { body: body || "", tag: fixedTag, renotify: false });
      }
    } catch {}
  }

  function toggleSound() {
    const next = !isSoundEnabled();
    writeFlag(SOUND_KEY, next);
    applySoundState(next);
    if (next) playSantaChime("near");
    return next;
  }

  /* ------------------------------------------------------------------------
     Gentle Christmas Music-Box Loop (Default ON, starts on first user tap)
     ------------------------------------------------------------------------ */
  let musicTimer = null;
  let musicArmed = false;
  let musicStep = 0;

  // Jingle Bells chorus in soft music-box frequencies (Hz, beats)
  const XMAS_MELODY = [
    [659.25, 1], [659.25, 1], [659.25, 2],
    [659.25, 1], [659.25, 1], [659.25, 2],
    [659.25, 1], [783.99, 1], [523.25, 1.5], [587.33, 0.5], [659.25, 4],
    [698.46, 1], [698.46, 1], [698.46, 1.5], [698.46, 0.5],
    [698.46, 1], [659.25, 1], [659.25, 1], [659.25, 0.5], [659.25, 0.5],
    [659.25, 1], [587.33, 1], [587.33, 1], [659.25, 1], [587.33, 2], [783.99, 2],
    [659.25, 1], [659.25, 1], [659.25, 2],
    [659.25, 1], [659.25, 1], [659.25, 2],
    [659.25, 1], [783.99, 1], [523.25, 1.5], [587.33, 0.5], [659.25, 4],
    [698.46, 1], [698.46, 1], [698.46, 1.5], [698.46, 0.5],
    [698.46, 1], [659.25, 1], [659.25, 1], [659.25, 0.5], [659.25, 0.5],
    [783.99, 1], [783.99, 1], [698.46, 1], [587.33, 1], [523.25, 4],
  ];

  function isMusicEnabled() {
    return readFlag(MUSIC_KEY, true);
  }

  function applyMusicState(enabled) {
    if (typeof document === "undefined") return;
    document.querySelectorAll?.("[data-music-toggle]").forEach((btn) => {
      btn.setAttribute?.("aria-pressed", enabled ? "true" : "false");
      const label = btn.querySelector?.("[data-toggle-label]");
      if (label) label.textContent = enabled ? "🎵 Music on" : "🔇 Music off";
    });
  }

  function stopChristmasMusic() {
    if (musicTimer) {
      clearTimeout(musicTimer);
      musicTimer = null;
    }
  }

  function scheduleNextXmasNote() {
    stopChristmasMusic();
    if (!isMusicEnabled()) return;
    const ctx = getAudioContext();
    if (!ctx) return;
    if (ctx.state === "suspended") {
      ctx.resume?.().then(() => {
        if (isMusicEnabled() && !musicTimer) scheduleNextXmasNote();
      }).catch(() => {});
      return;
    }
    const [freq, beats] = XMAS_MELODY[musicStep % XMAS_MELODY.length];
    musicStep = (musicStep + 1) % XMAS_MELODY.length;
    const beatMs = 290;
    const durSec = Math.max(0.16, (beats * beatMs) / 1000 * 0.9);
    try {
      const now = ctx.currentTime;
      // Lead melody (crisp, loud & clear on phone speakers)
      const osc = ctx.createOscillator();
      const g = ctx.createGain();
      osc.type = "triangle";
      osc.frequency.setValueAtTime(freq, now);
      g.gain.setValueAtTime(0.0001, now);
      g.gain.exponentialRampToValueAtTime(0.14, now + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, now + durSec);
      osc.connect(g);
      g.connect(ctx.destination);
      osc.start(now);
      osc.stop(now + durSec + 0.03);

      // Warm lower octave shimmer for rich clarity
      const sub = ctx.createOscillator();
      const sg = ctx.createGain();
      sub.type = "sine";
      sub.frequency.setValueAtTime(freq * 0.5, now);
      sg.gain.setValueAtTime(0.0001, now);
      sg.gain.exponentialRampToValueAtTime(0.055, now + 0.025);
      sg.gain.exponentialRampToValueAtTime(0.0001, now + durSec);
      sub.connect(sg);
      sg.connect(ctx.destination);
      sub.start(now);
      sub.stop(now + durSec + 0.03);
    } catch {}
    musicTimer = setTimeout(scheduleNextXmasNote, beats * beatMs);
  }

  function startChristmasMusic() {
    if (!isMusicEnabled()) return;
    if (musicTimer) return;
    scheduleNextXmasNote();
  }

  function toggleMusic() {
    const next = !isMusicEnabled();
    writeFlag(MUSIC_KEY, next);
    applyMusicState(next);
    if (next) startChristmasMusic();
    else stopChristmasMusic();
    return next;
  }

  /* ------------------------------------------------------------------------
     Smart Flat Layered SVG Food / Errand Art (Stitch Style)
     ------------------------------------------------------------------------ */
  function santaFoodIcon(foodName) {
    const name = String(foodName || "").toLowerCase();
    if (/coffee|tea|chai|latte|cocoa|milk|shake|juice|drink/.test(name)) {
      return `<svg viewBox="0 0 48 48" aria-hidden="true">
        <path class="steam-wisp" d="M 19 14 C 17 11, 21 9, 19 6" fill="none" stroke="#F5C451" stroke-width="1.6" stroke-linecap="round"></path>
        <path class="steam-wisp" d="M 25 13 C 23 10, 27 8, 25 5" fill="none" stroke="#F8FAFC" stroke-width="1.5" stroke-linecap="round"></path>
        <path class="steam-wisp" d="M 30 14 C 28 11, 32 9, 30 6" fill="none" stroke="#F5C451" stroke-width="1.4" stroke-linecap="round"></path>
        <rect x="13" y="17" width="22" height="4" rx="2" fill="#F8FAFC"></rect>
        <rect x="16" y="14.5" width="16" height="2.5" rx="1" fill="#BCCBDE"></rect>
        <path d="M 15 21 L 33 21 L 30.5 41 C 30.3 42.2 29.3 43 28.1 43 L 19.9 43 C 18.7 43 17.7 42.2 17.5 41 Z" fill="#223452" stroke="#2B3F60" stroke-width="1"></path>
        <path d="M 16 26 L 32 26 L 31 35 L 17 35 Z" fill="#F5C451"></path>
        <circle cx="24" cy="30.5" r="2" fill="#0B1526"></circle>
      </svg>`;
    }
    if (/soup|pasta|noodle|maggi|ramen|rice|biryani|bowl|dal|curry/.test(name)) {
      return `<svg viewBox="0 0 48 48" aria-hidden="true">
        <path class="steam-wisp" d="M 17 17 C 15 13, 19 11, 17 8" fill="none" stroke="#F5C451" stroke-width="1.6" stroke-linecap="round"></path>
        <path class="steam-wisp" d="M 24 16 C 22 12, 26 10, 24 7" fill="none" stroke="#F8FAFC" stroke-width="1.5" stroke-linecap="round"></path>
        <path class="steam-wisp" d="M 31 17 C 29 13, 33 11, 31 8" fill="none" stroke="#67E8F9" stroke-width="1.4" stroke-linecap="round"></path>
        <ellipse cx="24" cy="23" rx="15" ry="4" fill="#F5C451"></ellipse>
        <path d="M 9 23 C 9 34, 15 40, 24 40 C 33 40, 39 34, 39 23 Z" fill="#223452" stroke="#2B3F60" stroke-width="1"></path>
        <path d="M 11 28 H 37" stroke="#D9414E" stroke-width="2.5" stroke-linecap="round"></path>
        <rect x="17" y="40" width="14" height="3" rx="1.5" fill="#BCCBDE"></rect>
      </svg>`;
    }
    if (/sandwich|roll|burger|puff|toast|wrap|bread|roti|dosa|samosa/.test(name)) {
      return `<svg viewBox="0 0 48 48" aria-hidden="true">
        <path d="M 10 22 C 10 13, 38 13, 38 22 Z" fill="#F5C451"></path>
        <circle cx="19" cy="18" r="1.2" fill="#0B1526" opacity="0.45"></circle>
        <circle cx="28" cy="17" r="1.2" fill="#0B1526" opacity="0.45"></circle>
        <rect x="9" y="23" width="30" height="4" rx="2" fill="#21A068"></rect>
        <rect x="10" y="27" width="28" height="4" rx="2" fill="#D9414E"></rect>
        <rect x="9" y="31" width="30" height="7" rx="3.5" fill="#F5C451"></rect>
      </svg>`;
    }
    if (/choco|gift|card|cake|sweet|dessert|wrap|present|cookie|brownie/.test(name)) {
      return `<svg viewBox="0 0 48 48" aria-hidden="true">
        <rect x="11" y="20" width="26" height="20" rx="4" fill="#223452" stroke="#F5C451" stroke-width="1.4"></rect>
        <rect x="9" y="15" width="30" height="7" rx="3" fill="#2B3F60" stroke="#F5C451" stroke-width="1.2"></rect>
        <rect x="22" y="15" width="4" height="25" fill="#D9414E"></rect>
        <path d="M 24 15 C 19 8, 12 10, 15 14 C 17 16, 22 15.5, 24 15 Z" fill="#D9414E"></path>
        <path d="M 24 15 C 29 8, 36 10, 33 14 C 31 16, 26 15.5, 24 15 Z" fill="#D9414E"></path>
      </svg>`;
    }
    if (/book|note|pen|print|med|parcel|charger|item/.test(name)) {
      return `<svg viewBox="0 0 48 48" aria-hidden="true">
        <rect x="11" y="11" width="26" height="28" rx="4" fill="#223452" stroke="#67E8F9" stroke-width="1.4"></rect>
        <rect x="11" y="11" width="6" height="28" rx="2" fill="#D9414E"></rect>
        <line x1="21" y1="19" x2="32" y2="19" stroke="#F5C451" stroke-width="2" stroke-linecap="round"></line>
        <line x1="21" y1="25" x2="32" y2="25" stroke="#BCCBDE" stroke-width="1.6" stroke-linecap="round"></line>
        <line x1="21" y1="30" x2="29" y2="30" stroke="#BCCBDE" stroke-width="1.6" stroke-linecap="round"></line>
      </svg>`;
    }
    // Warm takeaway bag default
    return `<svg viewBox="0 0 48 48" aria-hidden="true">
      <path d="M 18 18 C 18 11, 30 11, 30 18" fill="none" stroke="#F5C451" stroke-width="2.4" stroke-linecap="round"></path>
      <path d="M 13 18 L 35 18 L 37 40 C 37 41.5, 35.8 42.5, 34.3 42.5 L 13.7 42.5 C 12.2 42.5, 11 41.5, 11 40 Z" fill="#223452" stroke="#2B3F60" stroke-width="1"></path>
      <rect x="15" y="25" width="18" height="10" rx="2.5" fill="#F5C451"></rect>
      <circle cx="24" cy="30" r="2.2" fill="#D9414E"></circle>
    </svg>`;
  }

  /* ------------------------------------------------------------------------
     Dynamic Miniature Campus Route SVG (Stitch Sleigh Graphic)
     ------------------------------------------------------------------------ */
  function santaRouteGraphic(order) {
    const status = String(order?.status || "OPEN");
    if (["CANCELLED", "CANCELLED_MUTUAL", "EXPIRED"].includes(status)) return "";

    const progressMap = {
      OPEN: 0.08,
      OFFERED: 0.2,
      ACCEPTED: 0.34,
      BILLED: 0.52,
      CANCEL_REQUESTED: 0.52,
      DELIVERING: 0.74,
      MANUAL_REVIEW: 0.6,
      DELIVERED: 1.0,
    };
    const labelMap = {
      OPEN: "Looking for a partner heading your way…",
      OFFERED: "Offer sent to best ranked partner",
      ACCEPTED: "Partner matched — awaiting bill",
      BILLED: "Billed at counter · Preparing",
      CANCEL_REQUESTED: "Mutual cancel pending",
      DELIVERING: "On the way to your drop point!",
      MANUAL_REVIEW: "Coordinator reviewing",
      DELIVERED: "Wish fulfilled!",
    };
    const stepIndexMap = {
      OPEN: 0,
      OFFERED: 0,
      ACCEPTED: 1,
      BILLED: 2,
      CANCEL_REQUESTED: 2,
      DELIVERING: 3,
      MANUAL_REVIEW: 3,
      DELIVERED: 4,
    };

    const pct = progressMap[status] ?? 0.1;
    const stepIdx = stepIndexMap[status] ?? 0;

    // Quadratic Bezier arc from canteen (x=34,y=62) through peak (x=163,y=14) to destination (x=292,y=62)
    const p0 = { x: 34, y: 62 };
    const p1 = { x: 163, y: 12 };
    const p2 = { x: 292, y: 62 };
    const t = Math.max(0.04, Math.min(1, pct));
    const mt = 1 - t;
    const sx = mt * mt * p0.x + 2 * mt * t * p1.x + t * t * p2.x;
    const sy = mt * mt * p0.y + 2 * mt * t * p1.y + t * t * p2.y;
    const q1x = p0.x + (p1.x - p0.x) * t;
    const q1y = p0.y + (p1.y - p0.y) * t;
    const sleighX = Math.round(sx - 20);
    const sleighY = Math.round(sy - 20);

    const etaText = order.expected_delivery_time_hhmm
      ? `ETA ${safeEsc(order.expected_delivery_time_hhmm)}`
      : order.earliest_delivery_hhmm
        ? `${safeEsc(order.earliest_delivery_hhmm)}–${safeEsc(order.latest_delivery_hhmm)}`
        : "Route preview";

    const steps = ["Placed", "Matched", "Billed", "On the way", "Done"];
    const stepperHtml = steps.map((s, i) => {
      const cls = i < stepIdx || status === "DELIVERED" ? "done" : i === stepIdx ? "active" : "";
      return `<div class="step-node ${cls}"><div class="step-bar"></div><span>${s}</span></div>`;
    }).join("");

    const typingHtml = ["ACCEPTED", "BILLED", "DELIVERING"].includes(status)
      ? `<span class="typing-indicator" aria-hidden="true"><span>Live</span><span class="typing-dot"></span><span class="typing-dot"></span><span class="typing-dot"></span></span>`
      : "";

    const safeId = String(order?.order_id || "x").replace(/[^a-zA-Z0-9_-]/g, "") || "x";
    return `
      <div class="tracking-route-card" aria-label="Santa delivery route" style="background:linear-gradient(180deg,#081326 0%,#0E203C 100%);border:1px solid rgba(103,232,249,0.28);box-shadow:0 10px 28px rgba(0,0,0,0.35);">
        <div class="tracking-route-top">
          <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
            <span class="tracking-eta">${etaText}</span>
            <span class="tracking-status-note" style="color:#67E8F9;">● ${safeEsc(labelMap[status] || status)}</span>
            ${typingHtml}
          </div>
          <span class="sim-tag">Live Route</span>
        </div>
        <svg viewBox="0 0 326 84" style="width:100%;height:84px;display:block;border-radius:10px;margin:4px 0 6px;" aria-hidden="true">
          <defs>
            <linearGradient id="sky_${safeId}" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stop-color="#071225"></stop>
              <stop offset="70%" stop-color="#11284A"></stop>
              <stop offset="100%" stop-color="#17335C"></stop>
            </linearGradient>
            <linearGradient id="arcGlow_${safeId}" x1="0" y1="0" x2="1" y2="0">
              <stop offset="0%" stop-color="#34D399"></stop>
              <stop offset="65%" stop-color="#67E8F9"></stop>
              <stop offset="100%" stop-color="#F5C451"></stop>
            </linearGradient>
            <radialGradient id="routeGlow_${safeId}" cx="50%" cy="50%" r="55%">
              <stop offset="0%" stop-color="#F5C451" stop-opacity="0.5"></stop>
              <stop offset="100%" stop-color="#F5C451" stop-opacity="0"></stop>
            </radialGradient>
            <radialGradient id="canteenGlow_${safeId}" cx="50%" cy="50%" r="55%">
              <stop offset="0%" stop-color="#FBBF24" stop-opacity="0.4"></stop>
              <stop offset="100%" stop-color="#FBBF24" stop-opacity="0"></stop>
            </radialGradient>
          </defs>
          <!-- Midnight Starry Sky -->
          <rect width="326" height="84" rx="10" fill="url(#sky_${safeId})"></rect>
          <circle cx="52" cy="14" r="1.1" fill="#F8FAFC" opacity="0.7"></circle>
          <circle cx="98" cy="22" r="0.9" fill="#BAE6FD" opacity="0.65"></circle>
          <circle cx="142" cy="10" r="1.2" fill="#F8FAFC" opacity="0.8"></circle>
          <circle cx="204" cy="18" r="1.0" fill="#FDE68A" opacity="0.7"></circle>
          <circle cx="246" cy="12" r="1.1" fill="#F8FAFC" opacity="0.75"></circle>
          <circle cx="272" cy="24" r="0.8" fill="#BAE6FD" opacity="0.6"></circle>
          <!-- Distant Mountains & Pine Silhouettes -->
          <path d="M0 72 Q65 44 132 64 T264 58 T326 68 L326 84 L0 84 Z" fill="#0B1B33" opacity="0.75"></path>
          <polygon points="62,68 68,48 74,68" fill="#0E2540"></polygon>
          <polygon points="74,70 79,54 84,70" fill="#0C2038"></polygon>
          <polygon points="242,70 248,50 254,70" fill="#0E2540"></polygon>
          <polygon points="256,69 261,55 266,69" fill="#0C2038"></polygon>
          <!-- Remaining Dashed Flight Arc -->
          <path d="M ${p0.x} ${p0.y} Q ${p1.x} ${p1.y} ${p2.x} ${p2.y}" fill="none" stroke="#94A3B8" stroke-width="2" stroke-dasharray="4 4" stroke-linecap="round" opacity="0.45"></path>
          <!-- Completed Glowing Cyan-to-Gold Arc -->
          <path d="M ${p0.x} ${p0.y} Q ${q1x.toFixed(1)} ${q1y.toFixed(1)} ${sx.toFixed(1)} ${sy.toFixed(1)}" fill="none" stroke="url(#arcGlow_${safeId})" stroke-width="5.5" stroke-linecap="round" opacity="0.28"></path>
          <path d="M ${p0.x} ${p0.y} Q ${q1x.toFixed(1)} ${q1y.toFixed(1)} ${sx.toFixed(1)} ${sy.toFixed(1)}" fill="none" stroke="url(#arcGlow_${safeId})" stroke-width="2.8" stroke-linecap="round"></path>
          <!-- Left Endpoint: Warm Canteen Cottage -->
          <circle cx="30" cy="60" r="24" fill="url(#canteenGlow_${safeId})"></circle>
          <polygon points="10,48 28,34 46,48" fill="#7F1D1D"></polygon>
          <rect x="13" y="47" width="30" height="22" rx="2" fill="#1E293B" stroke="#F5C451" stroke-width="0.9" stroke-opacity="0.5"></rect>
          <rect x="18" y="53" width="8" height="9" rx="1" fill="#FDE68A"></rect>
          <rect x="30" y="53" width="8" height="9" rx="1" fill="#FBBF24"></rect>
          <circle cx="34" cy="62" r="4" fill="#67E8F9" stroke="#081326" stroke-width="1.2"></circle>
          <!-- Right Endpoint: Destination Amber Building -->
          <circle cx="296" cy="54" r="26" fill="url(#routeGlow_${safeId})"></circle>
          <polygon points="274,40 296,26 318,40" fill="#1E3A5F"></polygon>
          <rect x="278" y="38" width="36" height="32" rx="3" fill="#162844" stroke="#F5C451" stroke-width="0.9" stroke-opacity="0.55"></rect>
          <rect x="285" y="45" width="7" height="8" rx="1" fill="#FDE68A"></rect>
          <rect x="300" y="45" width="7" height="8" rx="1" fill="#FDE68A"></rect>
          <rect x="292" y="56" width="8" height="14" rx="1" fill="#F5C451"></rect>
          <circle cx="292" cy="62" r="4" fill="#F5C451" stroke="#081326" stroke-width="1.2"></circle>
          <!-- Santa Sleigh + Reindeer + Sparkle Trail -->
          <g class="${status === "DELIVERING" ? "sleigh-float" : ""}" transform="translate(${sleighX}, ${sleighY})">
            <circle cx="-2" cy="18" r="1.3" fill="#FDE68A" opacity="0.85"></circle>
            <circle cx="-7" cy="20" r="0.9" fill="#67E8F9" opacity="0.7"></circle>
            <circle cx="-11" cy="17" r="0.8" fill="#FDE68A" opacity="0.6"></circle>
            <!-- Gold runners -->
            <path d="M 1 20 L 22 20 C 26 20, 27 17, 24 15.5" fill="none" stroke="#F5C451" stroke-width="1.8" stroke-linecap="round"></path>
            <line x1="7" y1="17" x2="7" y2="20" stroke="#F5C451" stroke-width="1.3"></line>
            <line x1="17" y1="17" x2="17" y2="20" stroke="#F5C451" stroke-width="1.3"></line>
            <!-- Red sleigh body & gift bag -->
            <path d="M 2 10 L 8 10 L 11 13 L 21 13 L 23 9 L 25 9 L 22 17 L 4 17 Z" fill="#D9414E"></path>
            <rect x="5" y="6" width="5" height="5" rx="1" fill="#F5C451"></rect>
            <circle cx="15" cy="9" r="3" fill="#FCA5A5"></circle>
            <path d="M 12 7.5 L 18 7.5 L 15 3.5 Z" fill="#D9414E"></path>
            <!-- Reins & stylized reindeer -->
            <line x1="23" y1="12" x2="31" y2="11" stroke="#FDE68A" stroke-width="0.9"></line>
            <ellipse cx="34" cy="13" rx="5.5" ry="2.6" fill="#B45309"></ellipse>
            <circle cx="39" cy="9.5" r="2" fill="#D97706"></circle>
            <path d="M 38.5 7.5 L 37 4.5 M 39.5 7.5 L 41.5 4.8" stroke="#FDE68A" stroke-width="1" stroke-linecap="round"></path>
            <circle cx="41" cy="9.5" r="1" fill="#EF4444"></circle>
          </g>
        </svg>
        <div class="tracking-endpoints">
          <span>${safeEsc(order.canteen || "Main Canteen")}</span>
          <span>${safeEsc(order.location || "Destination")}</span>
        </div>
        <div class="status-stepper">${stepperHtml}</div>
      </div>
    `;
  }

  /* ------------------------------------------------------------------------
     Tactile 4-Digit Private OTP Display (Stitch Pattern)
     ------------------------------------------------------------------------ */
  function santaOtpTiles(otp, carrierId) {
    const digits = String(otp || "----").padEnd(4, "-").slice(0, 4).split("");
    return `
      <div class="otp-panel" aria-label="Private handoff code">
        <div class="otp-panel-head">
          <span>🔒 Handoff code</span>
          <span style="color:var(--muted);font-weight:500;">Wisher only</span>
        </div>
        <div class="otp-digits" aria-label="Code ${safeEsc(digits.join(" "))}">
          ${digits.map((d) => `<div class="otp-digit">${safeEsc(d)}</div>`).join("")}
        </div>
        <div class="muted" style="text-align:center;font-size:11.5px;">Share with <strong>${safeEsc(carrierId || "partner")}</strong> ONLY upon handoff</div>
      </div>
    `;
  }

  /* ------------------------------------------------------------------------
     Visual Sack Slot Dots for Source Hero
     ------------------------------------------------------------------------ */
  function santaSlotDots(used, capacity) {
    const cap = Math.max(1, Number(capacity) || 1);
    const fill = Math.max(0, Math.min(cap, Number(used) || 0));
    let html = "";
    for (let i = 0; i < cap; i += 1) {
      if (i < fill) {
        html += `<span class="sack-slot filled" title="Occupied slot">📦 #${i + 1}</span>`;
      } else {
        html += `<span class="sack-slot open" title="Open slot">+ Open</span>`;
      }
    }
    return html;
  }

  /* ------------------------------------------------------------------------
     Boot Toggles Safely on DOM Ready
     ------------------------------------------------------------------------ */
  function wireToggles() {
    if (typeof document === "undefined") return;
    document.querySelectorAll?.("[data-snow-toggle]").forEach((btn) => {
      if (btn.dataset.santaBound) return;
      btn.dataset.santaBound = "1";
      btn.addEventListener("click", () => toggleSnow());
    });
    document.querySelectorAll?.("[data-sound-toggle]").forEach((btn) => {
      if (btn.dataset.santaBound) return;
      btn.dataset.santaBound = "1";
      btn.addEventListener("click", () => toggleSound());
    });
    document.querySelectorAll?.("[data-music-toggle]").forEach((btn) => {
      if (btn.dataset.santaBound) return;
      btn.dataset.santaBound = "1";
      btn.addEventListener("click", () => toggleMusic());
    });
    applySnowState(isSnowEnabled());
    applySoundState(isSoundEnabled());
    applyMusicState(isMusicEnabled());

    // Arm background Christmas music cleanly on first user tap (mobile & desktop unlock)
    if (!musicArmed && typeof document.addEventListener === "function") {
      musicArmed = true;
      const unlockMusic = () => {
        const ctx = getAudioContext();
        const launch = () => { if (isMusicEnabled()) startChristmasMusic(); };
        if (ctx && ctx.state === "suspended") {
          ctx.resume?.().then(launch).catch(() => {});
        } else {
          launch();
        }
        document.removeEventListener("pointerdown", unlockMusic);
        document.removeEventListener("touchstart", unlockMusic);
        document.removeEventListener("click", unlockMusic);
        document.removeEventListener("keydown", unlockMusic);
      };
      document.addEventListener("pointerdown", unlockMusic, { passive: true });
      document.addEventListener("touchstart", unlockMusic, { passive: true });
      document.addEventListener("click", unlockMusic, { passive: true });
      document.addEventListener("keydown", unlockMusic, { passive: true });
    }

    // Global tactile button sound feedback (non-intrusive, respects mute toggle)
    if (!document.__santaClickSoundWired && typeof document.addEventListener === "function") {
      document.__santaClickSoundWired = true;
      document.addEventListener("click", (ev) => {
        const btn = ev.target?.closest?.("button, [role='button'], [role='tab']");
        if (!btn || btn.disabled) return;
        if (btn.hasAttribute?.("data-sound-toggle")) return;
        if (btn.hasAttribute?.("data-add-item") || btn.hasAttribute?.("data-qty-inc") || btn.hasAttribute?.("data-qty-dec")) {
          playSantaChime("tick");
        } else if (!btn.hasAttribute?.("data-verify-otp") && !btn.hasAttribute?.("data-delivering")) {
          playSantaChime("tap");
        }
      });
    }
  }

  if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", () => {
        registerSantaServiceWorker();
        mountSnowLayer();
        wireToggles();
      });
    } else {
      registerSantaServiceWorker();
      mountSnowLayer();
      wireToggles();
    }
  }

  global.santaSnowToggle = toggleSnow;
  global.santaSoundToggle = toggleSound;
  global.santaMusicToggle = toggleMusic;
  global.startChristmasMusic = startChristmasMusic;
  global.playSantaChime = playSantaChime;
  global.launchSantaConfetti = launchSantaConfetti;
  global.sendBrowserNotification = sendBrowserNotification;
  global.registerSantaServiceWorker = registerSantaServiceWorker;
  global.santaFoodIcon = santaFoodIcon;
  global.santaRouteGraphic = santaRouteGraphic;
  global.santaOtpTiles = santaOtpTiles;
  global.santaSlotDots = santaSlotDots;
})(typeof window !== "undefined" ? window : globalThis);
