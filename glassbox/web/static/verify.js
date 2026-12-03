// Verify the GlassBox ledger in the visitor's own browser, trusting nothing the server says about it:
// 1. check the Ed25519 signature on the server's latest checkpoint (WebCrypto);
// 2. stream every ledger entry and re-hash it: hash = SHA-256(prev_hash + payload);
// 3. check the chain passes through the signed head;
// 4. witness: compare against every checkpoint this browser verified before. A ledger that no longer
//    contains a head you once verified has had its history rewritten.

const WITNESS_KEY = "gb-witness";
const enc = new TextEncoder();
const b64 = s => Uint8Array.from(atob(s), c => c.charCodeAt(0));
const hex = buf => [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, "0")).join("");
const message = cp => `glassbox-checkpoint/v1|${cp.entries}|${cp.head}|${cp.at}|${cp.prev_checkpoint}`;

export const witnesses = () => { try { return JSON.parse(localStorage.getItem(WITNESS_KEY) || "[]"); } catch { return []; } };

async function checkSignature(cp) {
  try {
    const key = await crypto.subtle.importKey("raw", b64(cp.public_key), { name: "Ed25519" }, false, ["verify"]);
    return (await crypto.subtle.verify({ name: "Ed25519" }, key, b64(cp.signature), enc.encode(message(cp)))) ? "valid" : "invalid";
  } catch { return "unsupported"; }
}

export async function verifyLedger(apiBase, onProgress = () => {}) {
  const t0 = performance.now();
  const cp = await (await fetch(`${apiBase}/audit/checkpoint`)).json();
  const signature = await checkSignature(cp);
  const past = witnesses();
  const want = new Map(past.map(w => [w.entries, null]));
  want.set(cp.entries, null);

  const res = await fetch(`${apiBase}/audit/export`);
  if (!res.ok || !res.body) throw new Error(`export failed (${res.status})`);
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buf = "", prev = "0".repeat(64), n = 0, broken = null;
  const total = cp.entries;
  const handle = async line => {
    if (!line || broken) return;
    const e = JSON.parse(line);
    n++;
    if (e.prev_hash !== prev) { broken = { seq: e.seq, reason: "does not link to the entry before it" }; return; }
    const h = hex(await crypto.subtle.digest("SHA-256", enc.encode(prev + e.payload)));
    if (h !== e.hash) { broken = { seq: e.seq, reason: `${e.entry_type.toLowerCase()} ${e.ref_id} was modified` }; return; }
    prev = h;
    if (want.has(e.seq)) want.set(e.seq, h);
    if (n % 50 === 0) onProgress(n, total);
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += value;
    let i;
    while ((i = buf.indexOf("\n")) >= 0) { await handle(buf.slice(0, i)); buf = buf.slice(i + 1); if (broken) break; }
    if (broken) { reader.cancel(); break; }
  }
  if (!broken) await handle(buf.trim());
  onProgress(n, total);

  const throughHead = want.get(cp.entries) === cp.head;
  const history = past.map(w => ({ ...w, status: w.entries > n ? "ahead" : want.get(w.entries) === w.head ? "consistent" : "rewritten" }));
  if (!broken && throughHead && signature !== "invalid") {
    const keep = [...past.filter(w => w.head !== cp.head), { entries: cp.entries, head: cp.head, at: cp.at, key_id: cp.key_id, seen: new Date().toISOString() }];
    localStorage.setItem(WITNESS_KEY, JSON.stringify(keep.slice(-25)));
  }
  return { checkpoint: cp, signature, entries: n, broken, head: prev, throughHead, history, ms: performance.now() - t0 };
}
