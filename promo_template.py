"""Page dédiée au code promo Betwinner (affichée avant l'accueil)."""

PROMO_TEMPLATE = r'''<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <link rel="icon" href="/static/assets/oracxpred-icon-2026.png" type="image/png">
  <link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png">
  <meta name="theme-color" content="#070d19">
  <title>Code promo Betwinner {{ promo_code }} — ORACXPRED</title>
  <meta name="description" content="Code promo Betwinner {{ promo_code }} : inscris-toi avec le code et effectue un dépôt pour recevoir 5 points de prédiction gratuits.">
  <style>
    :root{
      --bg:#060b14;
      --panel:#0d1729;
      --panel-2:#111e36;
      --line:rgba(148,170,214,.18);
      --text:#f1f5ff;
      --muted:#9fb0cd;
      --gold:#ffd66b;
      --orange:#ff8a3d;
      --teal:#74e7c3;
    }
    *{-webkit-tap-highlight-color:transparent}
    *,*::before,*::after{box-sizing:border-box}
    html,body{margin:0;min-height:100%}
    body{
      min-height:100svh;
      background:
        radial-gradient(900px 520px at 10% -12%,rgba(63,122,255,.30),transparent 62%),
        radial-gradient(760px 520px at 112% 8%,rgba(255,138,61,.20),transparent 62%),
        linear-gradient(180deg,#070d19,#050910 72%);
      color:var(--text);
      font-family:-apple-system,BlinkMacSystemFont,"SF Pro Display","Segoe UI",Roboto,Arial,sans-serif;
      letter-spacing:-.01em;
      line-height:1.45;
      -webkit-font-smoothing:antialiased;
      text-rendering:optimizeLegibility;
    }
    body::before{
      content:"";position:fixed;inset:0;pointer-events:none;
      background-image:
        linear-gradient(rgba(255,255,255,.03) 1px,transparent 1px),
        linear-gradient(90deg,rgba(255,255,255,.03) 1px,transparent 1px);
      background-size:44px 44px;
      -webkit-mask-image:radial-gradient(ellipse at 50% 18%,#000 22%,transparent 74%);
      mask-image:radial-gradient(ellipse at 50% 18%,#000 22%,transparent 74%);
    }
    .wrap{
      position:relative;z-index:1;
      min-height:100svh;
      display:flex;flex-direction:column;align-items:center;justify-content:center;
      padding:max(20px,env(safe-area-inset-top)) 16px max(22px,env(safe-area-inset-bottom));
    }
    .brand{
      display:flex;align-items:center;gap:10px;
      margin-bottom:16px;color:#dbe6fb;
      font-size:12px;font-weight:800;letter-spacing:.16em;text-transform:uppercase;
    }
    .brand img{width:32px;height:32px;border-radius:9px;display:block;box-shadow:0 6px 18px rgba(0,0,0,.35)}
    .brand-sep{width:4px;height:4px;border-radius:50%;background:#4a5f86}
    .brand-tag{color:#8fa5c8;letter-spacing:.12em;font-weight:700}
    .card{
      position:relative;overflow:hidden;
      width:min(100%,560px);
      padding:clamp(20px,5vw,34px);
      border:1px solid rgba(255,206,84,.26);
      border-radius:26px;
      background:linear-gradient(158deg,var(--panel-2),var(--panel) 55%,#0a1220);
      box-shadow:0 28px 70px rgba(0,0,0,.5),inset 0 1px 0 rgba(255,255,255,.05);
    }
    .card::before{
      content:"";position:absolute;left:-20%;right:-20%;top:-140px;height:240px;
      background:radial-gradient(ellipse at 50% 50%,rgba(255,190,90,.24),transparent 68%);
      pointer-events:none;
    }
    .card > *{position:relative}
    .partner{
      display:flex;align-items:center;gap:8px;flex-wrap:wrap;
      margin-bottom:14px;
      color:var(--muted);font-size:11px;font-weight:750;letter-spacing:.1em;text-transform:uppercase;
    }
    .partner-pill{
      display:inline-flex;align-items:center;gap:6px;
      padding:5px 10px;border-radius:999px;
      background:rgba(255,138,61,.14);border:1px solid rgba(255,138,61,.38);
      color:#ffc07d;font-weight:850;letter-spacing:.09em;
    }
    h1{
      margin:0 0 10px;
      font-size:clamp(26px,6.2vw,38px);
      line-height:1.08;letter-spacing:-.03em;font-weight:900;color:#fff;
    }
    h1 span{
      background:linear-gradient(100deg,var(--gold),var(--orange));
      -webkit-background-clip:text;background-clip:text;color:transparent;
    }
    .lead{margin:0 0 18px;color:var(--muted);font-size:14px}
    .lead strong{color:#fff;font-weight:800}
    .code-box{
      display:flex;align-items:center;justify-content:space-between;gap:12px;
      padding:15px 16px;margin-bottom:16px;
      border:1.5px dashed rgba(255,206,84,.62);
      border-radius:18px;
      background:
        radial-gradient(ellipse at 85% 0,rgba(255,206,84,.16),transparent 55%),
        linear-gradient(180deg,rgba(8,14,26,.85),rgba(11,20,36,.9));
    }
    .code-copy{min-width:0;display:flex;flex-direction:column;gap:2px}
    .code-label{color:#8ea3c4;font-size:10px;font-weight:800;letter-spacing:.14em;text-transform:uppercase}
    .code-value{
      display:block;
      color:var(--gold);
      font-family:"SF Mono",ui-monospace,"Cascadia Mono","Roboto Mono",Menlo,Consolas,monospace;
      font-size:clamp(26px,8.4vw,46px);
      font-weight:900;letter-spacing:.08em;line-height:1.12;
      text-shadow:0 0 26px rgba(255,190,90,.3);
      word-break:break-word;
      user-select:all;-webkit-user-select:all;
    }
    .copy-btn{
      flex:none;
      min-height:46px;padding:11px 18px;
      border:0;border-radius:13px;
      background:linear-gradient(180deg,#ffe196,#ffbe45);
      color:#251500;font-size:13px;font-weight:900;letter-spacing:.01em;
      cursor:pointer;
      box-shadow:0 8px 22px rgba(255,170,60,.28),inset 0 1px 0 rgba(255,255,255,.55);
      transition:transform .15s ease,filter .15s ease;
    }
    .copy-btn:hover{filter:brightness(1.05)}
    .copy-btn:active{transform:translateY(1px)}
    .copy-btn:focus-visible,.cta:focus-visible,.continue:focus-visible{outline:3px solid rgba(116,231,195,.55);outline-offset:2px}
    .copy-status{min-height:16px;margin:-8px 2px 10px;color:var(--teal);font-size:11px;font-weight:700}
    .cta{
      display:flex;width:100%;min-height:56px;
      align-items:center;justify-content:center;gap:8px;
      padding:14px 16px;
      border-radius:15px;
      background:linear-gradient(100deg,#ffb347,#ff7a2f);
      color:#1f0d00;font-size:16px;font-weight:900;text-decoration:none;text-align:center;
      box-shadow:0 12px 28px rgba(255,128,50,.3),inset 0 1px 0 rgba(255,255,255,.35);
      transition:filter .15s ease,transform .15s ease;
    }
    .cta:hover{filter:brightness(1.06)}
    .cta:active{transform:translateY(1px)}
    .offer{
      display:flex;align-items:flex-start;gap:11px;
      margin:0 0 16px;padding:13px 14px;
      border:1px solid rgba(116,231,195,.36);
      border-radius:15px;
      background:linear-gradient(120deg,rgba(20,74,62,.5),rgba(12,31,44,.65));
    }
    .offer-icon{
      flex:none;display:grid;place-items:center;width:34px;height:34px;
      border-radius:11px;border:1px solid rgba(116,231,195,.32);
      background:rgba(116,231,195,.12);font-size:17px;line-height:1;
    }
    .offer-title{margin:0;color:#b9f5de;font-size:13px;font-weight:900;letter-spacing:-.005em}
    .offer-text{margin:3px 0 0;color:#c9d7ea;font-size:12px;line-height:1.45}
    .offer-text strong{
      color:var(--gold);font-weight:900;
      font-family:"SF Mono",ui-monospace,"Cascadia Mono","Roboto Mono",Menlo,Consolas,monospace;
      letter-spacing:.03em;
    }
    .steps{
      list-style:none;margin:18px 0 16px;padding:0;
      display:flex;flex-direction:column;gap:9px;
    }
    .steps li{display:flex;gap:10px;align-items:flex-start;color:#c6d4ec;font-size:13px}
    .steps b{
      flex:none;display:grid;place-items:center;width:24px;height:24px;margin-top:1px;
      border-radius:50%;background:rgba(255,206,84,.13);border:1px solid rgba(255,206,84,.35);
      color:var(--gold);font-size:11px;font-weight:900;
    }
    .steps strong{color:var(--gold);font-family:"SF Mono",ui-monospace,"Cascadia Mono","Roboto Mono",Menlo,Consolas,monospace;letter-spacing:.04em}
    .guide{
      margin:0 0 16px;padding:8px;
      border:1px solid rgba(148,170,214,.24);
      border-radius:17px;
      background:linear-gradient(180deg,rgba(255,255,255,.06),rgba(255,255,255,.02));
    }
    .guide img{
      display:block;width:100%;height:auto;
      border-radius:10px;
      background:#eef2f6;
    }
    .guide figcaption{
      display:flex;align-items:flex-start;gap:7px;
      margin:9px 3px 1px;
      color:#a9bbd6;font-size:11px;line-height:1.45;
    }
    .guide figcaption b{flex:none;color:var(--gold);font-weight:850}
    .guide figcaption strong{
      color:var(--gold);font-weight:900;
      font-family:"SF Mono",ui-monospace,"Cascadia Mono","Roboto Mono",Menlo,Consolas,monospace;
      letter-spacing:.03em;
    }
    .continue{
      display:flex;width:100%;min-height:48px;
      align-items:center;justify-content:center;gap:8px;
      padding:12px 14px;
      border:1px solid #2a4269;border-radius:14px;
      background:rgba(255,255,255,.03);
      color:#cfe0fb;font-size:13px;font-weight:800;text-decoration:none;
      transition:border-color .15s ease,color .15s ease;
    }
    .continue:hover{border-color:rgba(116,231,195,.55);color:var(--teal)}
    .foot{
      width:min(100%,560px);
      display:flex;align-items:flex-start;justify-content:center;gap:8px;
      margin-top:16px;color:#7d8fae;font-size:11px;line-height:1.5;text-align:center;
    }
    .foot p{margin:0}
    .age{
      flex:none;margin-top:1px;padding:1px 6px;
      border:1px solid #40506d;border-radius:6px;
      color:var(--gold);font-size:10px;font-weight:850;letter-spacing:.04em;
    }
    @media (max-width:400px){
      .code-box{flex-direction:column;align-items:stretch;gap:10px}
      .code-copy{align-items:center;text-align:center}
      .copy-btn{width:100%}
      .copy-status{text-align:center}
    }
  </style>
</head>
<body>
  <main class="wrap">
    <header class="brand">
      <img src="/static/assets/oracxpred-icon-2026.png" alt="ORACXPRED" width="32" height="32">
      <span>ORACXPRED</span>
      <span class="brand-sep" aria-hidden="true"></span>
      <span class="brand-tag">Offre partenaire</span>
    </header>

    <section class="card" aria-labelledby="promo-title">
      <div class="partner">
        <span class="partner-pill">Betwinner</span>
        <span>Code promo officiel</span>
      </div>
      <h1 id="promo-title">Ton code promo <span>Betwinner</span></h1>
      <p class="lead">Télécharge l'application Betwinner et saisis le code <strong>{{ promo_code }}</strong> dans le champ « Code promo » au moment de ton inscription.</p>

      <div class="code-box">
        <div class="code-copy">
          <span class="code-label">Code promo à saisir</span>
          <span class="code-value" id="promo-code">{{ promo_code }}</span>
        </div>
        <button class="copy-btn" id="copy-code" type="button" data-code="{{ promo_code }}" aria-label="Copier le code promo {{ promo_code }}">Copier</button>
      </div>
      <p class="copy-status" id="copy-status" role="status" aria-live="polite"></p>

      <div class="offer">
        <span class="offer-icon" aria-hidden="true">🎁</span>
        <div>
          <p class="offer-title">5 points de prédiction gratuits</p>
          <p class="offer-text">Toute personne inscrite avec le code promo <strong>{{ promo_code }}</strong> et qui effectue un dépôt reçoit 5 points de prédiction gratuits sur ORACXPRED.</p>
        </div>
      </div>

      <a class="cta" href="{{ betwinner_url }}" target="_blank" rel="noopener noreferrer sponsored">Télécharger l'appli Betwinner <span aria-hidden="true">↗</span></a>

      <ol class="steps">
        <li><b>1</b><span>Télécharge l'application Betwinner avec le bouton ci-dessus.</span></li>
        <li><b>2</b><span>Crée ton compte et renseigne le code <strong>{{ promo_code }}</strong>.</span></li>
        <li><b>3</b><span>Effectue un dépôt et reçois 5 points de prédiction gratuits.</span></li>
      </ol>

      <figure class="guide">
        <img src="/static/assets/promo-betwinner-code.webp" width="532" height="280" loading="lazy" decoding="async" alt="Écran d'inscription Betwinner : champ Code promo rempli avec le code SOLIT999">
        <figcaption><b>Repère</b><span>Dans l'application Betwinner, saisis le code <strong>{{ promo_code }}</strong> dans le champ « Code promo ».</span></figcaption>
      </figure>

      <a class="continue" href="{{ continue_url }}">Accéder au site ORACXPRED <span aria-hidden="true">→</span></a>
    </section>

    <footer class="foot">
      <span class="age">18+</span>
      <p>Jouez de manière responsable. Les paris comportent des risques. ORACXPRED est un service d'analyse et n'est pas un opérateur de paris.</p>
    </footer>
  </main>

  <script>
    (function () {
      var btn = document.getElementById('copy-code');
      var status = document.getElementById('copy-status');
      if (!btn || !status) return;
      var code = btn.getAttribute('data-code') || '';
      function done(ok) {
        status.textContent = ok
          ? 'Code ' + code + ' copié.'
          : 'Sélectionne le code et copie-le manuellement.';
        btn.textContent = ok ? 'Copié ✓' : 'Copier';
        window.setTimeout(function () { btn.textContent = 'Copier'; }, 2200);
      }
      function fallback() {
        var area = document.createElement('textarea');
        area.value = code;
        area.setAttribute('readonly', '');
        area.style.position = 'fixed';
        area.style.top = '-1000px';
        area.style.opacity = '0';
        document.body.appendChild(area);
        area.select();
        var ok = false;
        try { ok = document.execCommand('copy'); } catch (err) { ok = false; }
        document.body.removeChild(area);
        done(ok);
      }
      btn.addEventListener('click', function () {
        if (navigator.clipboard && window.isSecureContext) {
          navigator.clipboard.writeText(code).then(function () { done(true); }, fallback);
        } else {
          fallback();
        }
      });
    })();
  </script>
</body>
</html>
'''
