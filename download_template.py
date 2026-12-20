"""Public download page for the ORACXPRED Android application."""

DOWNLOAD_TEMPLATE = r'''<!doctype html>
<html lang="fr">
<head>
  <meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
  <link rel="icon" href="/static/assets/favicon-2026.png" type="image/png">
  <link rel="apple-touch-icon" href="/static/assets/apple-touch-icon-2026.png">
  <meta name="theme-color" content="#667eea">
  <title>Application Android — ORACXPRED</title>
  <meta name="description" content="Téléchargez l'application Android officielle ORACXPRED : matchs en direct, coupons Luna, suivi des prédictions, galerie intelligente, alertes push et apparences Nova, Oracle, Nexus et Compose.">
  <link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Space+Grotesk:wght@500;600;700&display=swap" rel="stylesheet">
  <style>
    :root{--bg:#f4f5fb;--card:#fff;--line:#e7e9f3;--text:#29324a;--muted:#747e96;--accent:#667eea;--accent2:#764ba2;--ok:#237449}
    *{box-sizing:border-box}body{margin:0;background:linear-gradient(135deg,#667eea 0%,#764ba2 100%);color:var(--text);font:15px/1.6 'DM Sans',sans-serif;min-height:100vh}
    a{color:inherit;text-decoration:none}img{max-width:100%}
    .wrap{max-width:980px;margin:auto;padding:22px 20px 60px}
    .top{display:flex;align-items:center;justify-content:space-between;gap:14px;flex-wrap:wrap;color:#fff;margin-bottom:22px}
    .brand{display:flex;align-items:center;gap:10px;font:700 21px 'Space Grotesk',sans-serif;letter-spacing:-.6px}
    .brand img{width:38px;height:38px;border-radius:12px;box-shadow:0 6px 18px #2b2f6b45}
    .brand small{display:block;font:800 9px 'DM Sans',sans-serif;letter-spacing:.24em;opacity:.78;margin-top:-2px}
    .nav{display:flex;gap:8px;flex-wrap:wrap}
    .nav a{padding:9px 14px;border-radius:10px;background:#ffffff1f;border:1px solid #ffffff38;color:#fff;font-size:12px;font-weight:800}
    .nav a:hover{background:#ffffff33}
    .hero{background:var(--card);border-radius:22px;box-shadow:0 18px 45px #2c256728;padding:30px;display:grid;grid-template-columns:minmax(0,1fr) 210px;gap:26px;align-items:center}
    .eyebrow{display:inline-flex;align-items:center;gap:8px;padding:6px 11px;border-radius:20px;background:#eef0ff;color:#5566cc;font-size:10px;font-weight:800;letter-spacing:.12em;text-transform:uppercase}
    .eyebrow i{width:6px;height:6px;border-radius:50%;background:#5fcf8a;box-shadow:0 0 8px #5fcf8a}
    h1{font:700 clamp(28px,4.4vw,40px)/1.1 'Space Grotesk',sans-serif;letter-spacing:-1.4px;margin:14px 0 10px;color:#232c44}
    .hero p{margin:0;color:#68728a;font-size:14px;max-width:520px}
    .meta{display:flex;gap:8px;flex-wrap:wrap;margin:16px 0 20px}
    .pill{padding:6px 11px;border-radius:20px;border:1px solid var(--line);background:#f7f8fd;color:#5f6a83;font-size:11px;font-weight:700}
    .pill.new{background:#eef0ff;border-color:#d8dcff;color:#5566cc;font-weight:800}
    .cta{display:inline-flex;align-items:center;justify-content:center;gap:10px;min-height:52px;padding:0 24px;border-radius:14px;background:linear-gradient(135deg,var(--accent),var(--accent2));color:#fff;font-weight:900;font-size:13px;letter-spacing:.03em;box-shadow:0 10px 26px #4a3f9a42;transition:transform .18s,box-shadow .18s}
    .cta:hover{transform:translateY(-2px);box-shadow:0 14px 32px #4a3f9a55}
    .cta svg{width:19px;height:19px}
    .cta-note{margin:12px 0 0;color:#8a93a7;font-size:11px}
    .cta-note a{color:#5566cc;font-weight:800}
    .phone{justify-self:center;width:190px;aspect-ratio:9/19;border-radius:26px;background:linear-gradient(160deg,#1d2340,#2c2a58);border:6px solid #171c33;box-shadow:0 22px 45px #1d1a4a55;display:grid;place-items:center;position:relative;overflow:hidden}
    .phone:before{content:'';position:absolute;inset:0;background:radial-gradient(circle at 50% 0%,#667eea55,transparent 62%)}
    .phone img{width:84px;height:84px;border-radius:22px;position:relative;background:#fff;padding:8px}
    .phone img.phone-lockup{width:100%;height:auto;border-radius:0;background:none;padding:0;display:block}
    .grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px;margin-top:18px}
    .card{background:var(--card);border:1px solid var(--line);border-radius:18px;padding:22px;box-shadow:0 10px 28px #2c256714}
    .card h2{font:700 16px 'Space Grotesk',sans-serif;letter-spacing:-.4px;margin:0 0 4px;color:#2a3350;display:flex;align-items:center;gap:9px}
    .card h2 span{display:grid;place-items:center;width:30px;height:30px;border-radius:9px;background:#eef0ff;color:#5968ce;font-size:15px}
    .card p{margin:6px 0 0;color:#727c92;font-size:13px}
    .features{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:14px}
    .feature{padding:12px 13px;border-radius:12px;background:#f7f8fd;border:1px solid #eceef6}
    .feature b{display:block;color:#333d5c;font-size:12px}
    .feature small{color:#7b8499;font-size:11px;line-height:1.45;display:block;margin-top:2px}
    ol.steps{margin:14px 0 0;padding:0;list-style:none;counter-reset:step;display:grid;gap:11px}
    ol.steps li{position:relative;padding-left:38px;color:#6c768c;font-size:12.5px;line-height:1.5}
    ol.steps li:before{counter-increment:step;content:counter(step);position:absolute;left:0;top:0;width:26px;height:26px;border-radius:9px;background:linear-gradient(135deg,var(--accent),var(--accent2));color:#fff;font:800 12px 'DM Sans',sans-serif;display:grid;place-items:center}
    ol.steps b{color:#333d5c}
    .facts{display:grid;gap:8px;margin-top:14px}
    .fact{display:flex;justify-content:space-between;gap:12px;padding:9px 0;border-bottom:1px solid #eef0f6;font-size:12px;color:#7a8398}
    .fact:last-child{border-bottom:0}
    .fact b{color:#3b4660;text-align:right}
    .status{margin-top:14px;padding:11px 13px;border-radius:11px;background:#eaf8ef;color:#237449;font-size:11.5px;font-weight:700}
    .status.warn{background:#fff4dd;color:#8a5d11}
    .foot{text-align:center;color:#ecebff;font-size:11px;margin-top:26px;opacity:.85}
    .foot a{text-decoration:underline}
    @media(max-width:760px){.hero{grid-template-columns:1fr;padding:24px}.phone{display:none}.grid{grid-template-columns:1fr}.features{grid-template-columns:1fr 1fr}.top{align-items:flex-start}}
    @media(max-width:600px){.top{flex-direction:column}.nav{width:100%}.nav a{flex:1 1 auto;text-align:center}}
    @media(max-width:430px){.wrap{padding:16px 13px 44px}.hero{padding:20px;border-radius:18px}.cta{width:100%;font-size:12px}.card{padding:18px}.features{grid-template-columns:1fr}}
    @media(prefers-reduced-motion:reduce){*{transition:none!important;animation:none!important}}
  </style>
</head>
<body>
<div class="wrap">
  <header class="top">
    <a class="brand" href="/"><img src="/static/assets/oracxpred-icon-192.webp" alt=""><span>ORACXPRED<small>METAPHORE</small></span></a>
    <nav class="nav">
      <a href="/">Matchs en direct</a>
      <a href="/coupon">Coupons Luna</a>
      <a href="/suivi">Suivi</a>
    </nav>
  </header>

  <section class="hero">
    <div>
      <div class="eyebrow"><i></i> Application officielle</div>
      <h1>ORACXPRED<br>dans votre poche.</h1>
      <p>Matchs en direct, coupons Luna, suivi des prédictions, galerie intelligente et alertes push : choisissez Nova, Oracle, Nexus — nuit ou Ivoire — ou la disposition Compose pour les matchs réels. Les anciens thèmes restent disponibles.</p>
      <div class="meta">
        <span class="pill">Version {{ app_version }}</span>
        <span class="pill new">Nouveau : Nexus, le prisme de verre</span>
        <span class="pill">Android 6.0+</span>
        {% if app_size_mb %}<span class="pill">{{ app_size_mb }} Mo</span>{% endif %}
        {% if app_updated %}<span class="pill">Mise à jour {{ app_updated }}</span>{% endif %}
      </div>
      {% if apk_available %}
      <a class="cta" href="/telecharger/oracxpred.apk" download>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12"/><path d="m7 11 5 5 5-5"/><path d="M5 21h14"/></svg>
        Télécharger l'APK
      </a>
      <p class="cta-note">Téléchargement direct de l'APK officiel · <a href="#installer">Comment installer&nbsp;?</a></p>
      {% else %}
      <div class="status warn">L'APK est momentanément indisponible. Réessayez dans quelques instants.</div>
      {% endif %}
    </div>
    <div class="phone" aria-hidden="true"><img class="phone-lockup" src="/static/assets/oracxpred-logo-2026.webp" alt="" width="320" height="320" decoding="async"></div>
  </section>

  <div class="grid">
    <section class="card">
      <h2><span>⚡</span>Ce que vous retrouvez</h2>
      <div class="features">
        <div class="feature"><b>Matchs en direct</b><small>Scores et statuts mis à jour en temps réel.</small></div>
        <div class="feature"><b>Coupons Luna</b><small>Moteur Auto, précis ou rapide, puis un code 888starz, 1xBet, Coldbet, Paripesa ou Betwinner.</small></div>
        <div class="feature"><b>Suivi et galerie</b><small>Résultats des coupons et images retrouvées par équipe, ligue ou code.</small></div>
        <div class="feature"><b>Alertes push</b><small>Coups d'envoi, résultats et crédits.</small></div>
        <div class="feature"><b>Mise à jour intégrée</b><small>Téléchargement et installation depuis l'application.</small></div>
        <div class="feature"><b>Apparences au choix</b><small>Nova par défaut, Oracle et Nexus (nuit ou Ivoire) avec leur propre accueil, Compose pour les matchs réels, et les anciens thèmes toujours disponibles.</small></div>
      </div>
      <div class="status">Version {{ app_version }} : Nexus gagne un prisme de verre — facettes 3D, rais réfractés, anneau gradué du favori, grille d’horizon et veille automatique. Nexus Ivoire rejoint Apparence. Nova reste par défaut ; Oracle et Compose restent disponibles. Les moteurs de pronostic sont inchangés.</div>
    </section>

    {% if app_notes %}
    <section class="card" id="nouveautes">
      <h2><span>✨</span>Nouveautés de la {{ app_version }}</h2>
      <ol class="steps">
        {% for note in app_notes %}<li>{{ note }}</li>{% endfor %}
      </ol>
    </section>
    {% endif %}

    <section class="card" id="installer">
      <h2><span>📲</span>Installer l'application</h2>
      <ol class="steps">
        <li>Touchez <b>Télécharger l'APK</b> depuis votre téléphone Android.</li>
        <li>Ouvrez le fichier téléchargé dans vos notifications ou via <b>Fichiers</b>.</li>
        <li>Autorisez <b>Installer des applications inconnues</b> pour votre navigateur si Android le demande.</li>
        <li>Lancez l'installation, ouvrez ORACXPRED et connectez-vous avec votre compte : le tutoriel de prise en main démarre automatiquement à la première connexion.</li>
      </ol>
      <div class="facts">
        <div class="fact"><span>Version</span><b>{{ app_version }}</b></div>
        <div class="fact"><span>Identifiant</span><b>{{ app_package }}</b></div>
        {% if app_size_mb %}<div class="fact"><span>Taille du fichier</span><b>{{ app_size_mb }} Mo</b></div>{% endif %}
        <div class="fact"><span>Système</span><b>Android 6.0 ou plus récent</b></div>
      </div>
    </section>
  </div>

  <p class="foot">ORACXPRED · Application Android officielle · <a href="/">Retour au site</a></p>
</div>
</body>
</html>
'''
