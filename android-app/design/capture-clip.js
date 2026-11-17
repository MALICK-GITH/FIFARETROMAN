// Capture déterministe des frames du clip via Chrome DevTools Protocol.
const fs = require('fs');
const path = require('path');
const os = require('os');
const { spawn } = require('child_process');

const CHROME = process.env.CHROME_PATH ||
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe';
const HTML = path.resolve(__dirname, 'coupon-clip.html');
const OUT = path.resolve(__dirname, 'clip-frames');
const PORT = 9333;
const FPS = Number(process.env.FPS || 30);
const DURATION = Number(process.env.DURATION || 15);

fs.rmSync(OUT, { recursive: true, force: true });
fs.mkdirSync(OUT, { recursive: true });
const profile = fs.mkdtempSync(path.join(os.tmpdir(), 'orx-clip-'));

const url = 'file:///' + HTML.replace(/\\/g, '/') + '?t=0';
const chrome = spawn(CHROME, [
  '--headless=new', '--disable-gpu', '--hide-scrollbars',
  '--force-device-scale-factor=1', '--window-size=1080,1920',
  `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
  '--no-first-run', '--no-default-browser-check', '--disable-extensions',
  '--disable-background-timer-throttling', '--disable-renderer-backgrounding',
  '--disable-backgrounding-occluded-windows', url
], { stdio: 'ignore' });

const sleep = ms => new Promise(r => setTimeout(r, ms));

async function targets() {
  const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
  return res.json();
}

(async () => {
  let page = null;
  for (let i = 0; i < 120 && !page; i++) {
    try {
      const list = await targets();
      page = list.find(t => t.type === 'page' && t.url.includes('coupon-clip.html'));
    } catch (_) {}
    if (!page) await sleep(250);
  }
  if (!page) throw new Error('page introuvable');

  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });

  let seq = 0;
  const pending = new Map();
  ws.onmessage = ev => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { res, rej, timer } = pending.get(msg.id);
      clearTimeout(timer);
      pending.delete(msg.id);
      msg.error ? rej(new Error(JSON.stringify(msg.error))) : res(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((res, rej) => {
    const id = ++seq;
    const timer = setTimeout(() => { pending.delete(id); rej(new Error('timeout ' + method)); }, 20000);
    pending.set(id, { res, rej, timer });
    ws.send(JSON.stringify({ id, method, params }));
  });

  await send('Page.enable');
  await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', {
    width: 1080, height: 1920, deviceScaleFactor: 1, mobile: false
  });
  await send('Runtime.evaluate', {
    expression: 'document.fonts.ready.then(() => 1)', awaitPromise: true
  });
  for (const name of ['barca.png', 'real.png', 'bayern.png', 'werder.png', 'juve.png', 'verona.png']) {
    await send('Runtime.evaluate', {
      expression: `new Promise(r=>{const i=new Image();i.onload=()=>r(1);i.onerror=()=>r(0);i.src='coupon-compare-assets/${name}'})`,
      awaitPromise: true
    });
  }
  await sleep(300);

  const metrics = await send('Page.getLayoutMetrics');
  console.log('viewport', metrics.cssVisualViewport.clientWidth, metrics.cssVisualViewport.clientHeight);

  const total = Math.round(FPS * DURATION);
  const start = Date.now();
  for (let i = 0; i < total; i++) {
    const t = i / FPS;
    await send('Runtime.evaluate', {
      expression: `new Promise(r=>{setTime(${t});requestAnimationFrame(()=>requestAnimationFrame(()=>r(1)))})`,
      awaitPromise: true
    });
    const shot = await send('Page.captureScreenshot', { format: 'png', fromSurface: true });
    const file = path.join(OUT, `frame-${String(i).padStart(4, '0')}.png`);
    fs.writeFileSync(file, Buffer.from(shot.data, 'base64'));
    if (i % 30 === 0 || i === total - 1) {
      const secs = ((Date.now() - start) / 1000).toFixed(1);
      console.log(`frame ${i + 1}/${total} · t=${t.toFixed(2)}s · ${secs}s`);
    }
  }
  console.log('done', total, 'frames in', ((Date.now() - start) / 1000).toFixed(1), 's');
  ws.close();
  chrome.kill();
  fs.rmSync(profile, { recursive: true, force: true });
})().catch(err => {
  console.error('ERREUR', err.message);
  try { chrome.kill(); } catch (_) {}
  process.exit(1);
});
