// Motion toolkit: Lenis smooth scroll, GSAP entrances, split headlines, odometer figures,
// decrypting codes, cursor spotlight and magnetic buttons. Vanilla ports of the React Bits ideas.
// Every effect checks prefers-reduced-motion and degrades to a static render.

const g = window.gsap;
const ST = window.ScrollTrigger;
if (g && ST) g.registerPlugin(ST, window.SplitText);

export const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export const hasGsap = () => !!(g && ST);

let lenis = null;
export function smoothScroll() {
  if (lenis || reduced() || !window.Lenis || !hasGsap()) return lenis;
  lenis = new window.Lenis({ duration: 1.1, easing: t => 1 - Math.pow(1 - t, 4), anchors: false });
  window.__lenis = lenis;           // handy for automated screenshots and the console
  lenis.on("scroll", ST.update);
  g.ticker.add(t => lenis.raf(t * 1000));
  g.ticker.lagSmoothing(0);
  return lenis;
}
export const scrollToY = (y, immediate = false) => lenis ? lenis.scrollTo(y, { immediate, duration: 1.2 }) : window.scrollTo({ top: y, behavior: immediate ? "auto" : "smooth" });
export const scrollTop = () => (lenis ? lenis.scrollTo(0, { immediate: true }) : window.scrollTo(0, 0));

// One GSAP context per page, reverted on navigation so triggers never leak between routes.
let pageCtx = null;
export function pageScope(fn) {
  if (pageCtx) { pageCtx.revert(); pageCtx = null; }
  if (!hasGsap()) return;
  pageCtx = g.context(() => {});
  if (fn) pageCtx.add(fn);
}
export const inScope = fn => (pageCtx ? pageCtx.add(fn) : fn());
export const refresh = () => hasGsap() && ST.refresh();

/** Staggered rise for every [data-reveal] element under root, batched as they scroll into view. */
export function reveal(root) {
  // Only the landing hero gets an entrance; everything else is simply there (no fade-in on scroll).
  if (!hasGsap() || reduced()) return;
  const els = [...root.querySelectorAll(".hero [data-reveal]")];
  if (!els.length) return;
  inScope(() => g.from(els, { autoAlpha: 0, y: 12, duration: .52, ease: "power3.out", stagger: .06, delay: .55 }));
}

/** Words rise out of a line mask. */
export function splitRise(el, { delay = 0, scroll = false, stagger = .045 } = {}) {
  if (!el || !hasGsap() || reduced() || !window.SplitText) return;
  inScope(() => {
    const split = new window.SplitText(el, { type: "lines,words", mask: "lines", linesClass: "split-line" });
    g.from(split.words, {
      yPercent: 110, duration: .7, ease: "power3.out", stagger: Math.min(stagger, .03), delay,
      scrollTrigger: scroll ? { trigger: el, start: "top 88%", once: true } : undefined,
    });
  });
}

/** Odometer: each digit is a column of 0-9 that rolls into place. Re-renders when called again. */
export function odometer(el, text, { delay = 0, scroll = false } = {}) {
  if (!el) return;
  text = String(text);
  if (reduced() || !hasGsap()) { el.textContent = text; return; }
  el.setAttribute("aria-label", text);
  el.innerHTML = `<span class="odo" aria-hidden="true">${[...text].map(ch => /\d/.test(ch)
    ? `<span class="col"><span>${"0123456789".split("").map(d => `<b>${d}</b>`).join("")}</span></span>`
    : `<span>${ch === " " ? "&nbsp;" : ch}</span>`).join("")}</span>`;
  const cols = [...el.querySelectorAll(".col > span")];
  const digits = [...text].filter(ch => /\d/.test(ch)).map(Number);
  inScope(() => {
    cols.forEach((c, i) => g.fromTo(c, { yPercent: 0 }, {
      yPercent: -10 * digits[i], duration: 1.4 + i * .06, ease: "expo.out", delay: delay + i * .035,
      onComplete: i === cols.length - 1 ? () => { el.textContent = text; } : undefined,
      scrollTrigger: scroll ? { trigger: el, start: "top 92%", once: true } : undefined,
    }));
  });
}

/** Characters resolve out of noise: used for hashes and IDs. */
export function decrypt(el, text, duration = .8) {
  if (!el) return Promise.resolve();
  if (reduced()) { el.textContent = text; return Promise.resolve(); }
  const glyphs = "0123456789abcdef";
  const start = performance.now();
  return new Promise(res => {
    const step = now => {
      const p = Math.min(1, (now - start) / (duration * 1000));
      const fixed = Math.floor(p * text.length);
      el.textContent = [...text].map((c, i) => i < fixed || /[\s\-·:]/.test(c) ? c : glyphs[(Math.random() * 16) | 0]).join("");
      if (p < 1) requestAnimationFrame(step); else res();
    };
    requestAnimationFrame(step);
  });
}

// Cursor spotlight on .spot panels and magnetic .btn[data-magnet], via delegation (bound once).
let bound = false;
export function bindPointerFx() {
  if (bound) return;
  bound = true;
  document.addEventListener("pointermove", e => {
    const spot = e.target.closest?.(".spot");
    if (spot) {
      const r = spot.getBoundingClientRect();
      spot.style.setProperty("--mx", `${e.clientX - r.left}px`);
      spot.style.setProperty("--my", `${e.clientY - r.top}px`);
    }
    if (reduced()) return;
    const m = e.target.closest?.("[data-magnet]");
    if (m) {
      const r = m.getBoundingClientRect();
      m.style.setProperty("--tx", `${((e.clientX - r.left) / r.width - .5) * 10}px`);
      m.style.setProperty("--ty", `${((e.clientY - r.top) / r.height - .5) * 8}px`);
    }
  }, { passive: true });
  document.addEventListener("pointerout", e => {
    const m = e.target.closest?.("[data-magnet]");
    if (m && !m.contains(e.relatedTarget)) { m.style.setProperty("--tx", "0px"); m.style.setProperty("--ty", "0px"); }
  });
}

/** Top bar: border once scrolled, hides on scroll down, returns on scroll up. */
export function topbarBehaviour() {
  const bar = document.getElementById("topbar");
  if (!bar) return;
  let last = 0;
  const on = y => {
    bar.classList.toggle("scrolled", y > 8);
    if (y > 240 && y > last + 2) bar.classList.add("hide");
    else if (y < last - 2 || y < 240) bar.classList.remove("hide");
    last = y;
  };
  if (lenis) lenis.on("scroll", ({ scroll }) => on(scroll));
  else addEventListener("scroll", () => on(scrollY), { passive: true });
}
