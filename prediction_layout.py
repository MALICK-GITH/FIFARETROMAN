"""Mobile-first match prediction layout, based on aggregated real provider data."""

import html


def render_match_section(analysis, home, away):
    safe = html.escape
    providers = analysis.get("providers") or []
    recommendations = analysis.get("recommendations") or []
    markets = analysis.get("market_probabilities") or recommendations
    labels = {
        "home": home, "1": home, "away": away, "2": away, "draw": "Nul", "x": "Nul",
        "even": "Pair", "odd": "Impair", "yes": "Oui", "no": "Non", "over": "Plus", "under": "Moins",
    }

    def selection(value):
        raw = str(value or "").strip()
        return labels.get(raw.lower(), raw)

    def family_title(pick):
        family = str(pick.get("family") or "Marché")
        if pick.get("line") not in (None, ""):
            family += f" · {pick['line']}"
        return family

    def pct(pick):
        try:
            return max(0, min(100, float(pick.get("probability", 0)) * 100))
        except (TypeError, ValueError):
            return 0

    def provider_html(provider):
        ok = bool(provider.get("ok"))
        meta = []
        for key in ("level", "samples", "quality"):
            value = provider.get(key)
            if value:
                meta.append(f"{value} matchs" if key == "samples" else str(value))
        details = " · ".join(meta) or ("Analyse reçue" if ok else provider.get("reason", "Moteur indisponible"))
        picks = []
        for pick in (provider.get("picks") or [])[:4]:
            picks.append(
                f"<div class='pl-model-pick'><span>{safe(family_title(pick))}</span>"
                f"<b>{safe(selection(pick.get('selection')))} · {pct(pick):.0f}%</b></div>"
            )
        return (
            f"<article class='pl-model {'good' if ok else 'bad'}'><header><i></i>"
            f"<b>{safe(provider.get('name', 'Moteur IA'))}</b><span>{'ACTIF' if ok else 'INDISPONIBLE'}</span></header>"
            f"<small class='pl-meta'>{safe(str(details))}</small>"
            f"<div class='pl-model-picks'>{''.join(picks) or '<small>Aucune sélection reçue</small>'}</div></article>"
        )

    top = next((p for p in recommendations if p.get("provider_count", 0) >= 2), None)
    if top:
        fair = top.get("fair_odds")
        fair_label = f"{float(fair):.2f}" if fair is not None else "—"
        consensus = (
            "<article class='pl-consensus'><small>CHOIX DU CONSENSUS</small>"
            f"<b>{safe(selection(top.get('selection')))}</b>"
            f"<span>{safe(family_title(top))} · Accord {top.get('provider_count', 0)}/{top.get('provider_total', 0)} moteurs</span>"
            f"<em>{pct(top):.1f}% · Cote juste {safe(fair_label)}</em></article>"
        )
    else:
        consensus = "<article class='pl-consensus empty'><small>CHOIX DU CONSENSUS</small><b>Pas de choix commun</b><span>Accord entre deux moteurs minimum requis.</span></article>"

    def section(title, body, note=""):
        if not body:
            return ""
        return (f"<section class='pl-section'><header><h4>{safe(title)}</h4>"
                f"{f'<small>{safe(note)}</small>' if note else ''}</header>{body}</section>")

    expected = analysis.get("expected_goals") or []
    if expected:
        home_goals = sum(float(row[0]) for row in expected) / len(expected)
        away_goals = sum(float(row[1]) for row in expected) / len(expected)
        teams_html = (
            "<div class='pl-team-scores'><small>BUTS ATTENDUS · MOYENNE DES MODÈLES</small><div>"
            f"<span><b>{home_goals:.1f}</b>{safe(home)}</span><i>—</i>"
            f"<span><b>{away_goals:.1f}</b>{safe(away)}</span></div></div>"
        )
    else:
        teams_html = "<div class='pl-empty'>Aucune moyenne d’équipe disponible.</div>"

    outcomes = [p for p in markets if p.get("family") == "1X2"]
    outcome_rows = []
    for key, name in (("home", home), ("draw", "Match nul"), ("away", away)):
        found = [p for p in outcomes if str(p.get("selection", "")).lower() == key]
        if found:
            value = pct(max(found, key=pct))
            outcome_rows.append(
                f"<div class='pl-prob'><div><span>{safe(name)}</span><b>{value:.1f}%</b></div>"
                f"<i><u style='width:{value:.1f}%'></u></i></div>"
            )
    probability_html = "<div class='pl-probabilities'>" + "".join(outcome_rows) + "</div>" if outcome_rows else ""

    def market_table(family, title, limit=12):
        rows = [p for p in markets if p.get("family") == family]
        rows.sort(key=lambda p: (p.get("provider_count", 0), pct(p)), reverse=True)
        content = "".join(
            f"<div class='pl-pick'><div><b>{safe(selection(p.get('selection')))}"
            f"{(' · ' + safe(str(p['line']))) if p.get('line') not in (None, '') else ''}</b>"
            f"<small>Accord {p.get('provider_count', 0)}/{p.get('provider_total', 0)} · "
            f"Cote juste {f'{float(p["fair_odds"]):.2f}' if p.get('fair_odds') is not None else '—'}</small></div>"
            f"<strong>{pct(p):.1f}%</strong></div>"
            for p in rows[:limit]
        )
        return section(title, "<div class='pl-picks'>" + content + "</div>" if content else "")

    market_layout = "<div class='pl-market-grid'>" + "".join((
        market_table("Total de buts", "Over / Under", 12),
        market_table("Pair / impair", "Total buts · Pair / impair", 4),
    )) + "</div>"
    extra_markets = "".join((
        market_table("Double chance", "Double chance", 6),
        market_table("Les deux équipes marquent", "Les deux équipes marquent", 4),
        market_table("Handicap", "Handicap", 8),
        market_table("Total équipe domicile", f"Total équipe · {home}", 8),
        market_table("Total équipe extérieur", f"Total équipe · {away}", 8),
        market_table("Score exact", "Scores exacts", 8),
    ))

    playable = sorted(recommendations, key=lambda p: (p.get("provider_count", 0), pct(p)), reverse=True)
    playable_rows = "".join(
        f"<div class='pl-pick'><div><b>{safe(family_title(p))} · {safe(selection(p.get('selection')))}</b>"
        f"<small>Accord {p.get('provider_count', 0)}/{p.get('provider_total', 0)} moteurs</small></div>"
        f"<strong>{pct(p):.1f}%<small>Cote juste {f'{float(p["fair_odds"]):.2f}' if p.get('fair_odds') is not None else '—'}</small></strong></div>"
        for p in playable[:16]
    )
    playable_html = ("<div class='pl-picks'>" + playable_rows + "</div>" if playable_rows
                     else "<div class='pl-empty'>Aucune sélection jouable pour le moment.</div>")
    model_notes = "".join(
        f"<p><b>{safe(p['name'])} :</b> {safe(p['explanation'])}</p>"
        for p in providers if p.get("ok") and p.get("explanation")
    )

    return f"""
    <section class="match-prediction-layout">
      <style>
        .match-prediction-layout{{margin:20px 0;padding:18px;color:#edf4ff;border:1px solid rgba(144,190,213,.2);border-radius:18px;background:linear-gradient(145deg,#101b2d,#17283b 62%,#102b31);box-shadow:0 16px 40px #0b162533}}
        .pl-head{{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}}.pl-head small{{color:#6ee7c0;font-size:9px;font-weight:850;letter-spacing:.12em;text-transform:uppercase}}.pl-head h3{{margin:5px 0;color:#fff;font-size:20px}}.pl-head p{{margin:0;color:#a9bdd0;font-size:11px}}.pl-count{{flex:none;padding:7px 9px;border:1px solid #6ee7c055;border-radius:30px;color:#8ff0cd;font-size:10px;font-weight:800}}
        .pl-section{{margin-top:12px;padding:13px;border:1px solid #d2e6f411;border-radius:13px;background:#07101b77;min-width:0}}.pl-section>header{{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:9px}}.pl-section h4{{margin:0;color:#fff;font-size:13px}}.pl-section>header small{{color:#94aabc;font-size:9px}}
        .pl-model-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.pl-model{{min-width:0;padding:10px;border:1px solid #d2e6f411;border-radius:11px;background:#ffffff09}}.pl-model>header{{display:flex;align-items:center;gap:6px}}.pl-model>header i{{width:7px;height:7px;flex:none;border-radius:50%;background:#42dfa9;box-shadow:0 0 8px #42dfa9}}.pl-model.bad>header i{{background:#f5a65c;box-shadow:none}}.pl-model>header b{{min-width:0;color:#f4f7fb;font-size:11px;overflow-wrap:anywhere}}.pl-model>header span{{margin-left:auto;color:#6ee7c0;font-size:8px;font-weight:850}}.pl-model.bad>header span{{color:#ffbe83}}.pl-meta{{display:block;margin:5px 0 7px;color:#91a9bc;font-size:9px;overflow-wrap:anywhere}}.pl-model-picks{{display:grid;gap:4px}}.pl-model-pick{{display:flex;justify-content:space-between;gap:6px;padding:5px 6px;border-radius:7px;background:#0003}}.pl-model-pick span,.pl-model-pick b{{font-size:9px;overflow-wrap:anywhere}}.pl-model-pick span{{color:#b8c9d8}}.pl-model-pick b{{color:#fff;text-align:right}}.pl-model-picks>small{{color:#9eb1c1;font-size:9px}}
        .pl-consensus{{display:grid;gap:4px;margin-top:11px;padding:13px;border:1px solid #6ee7c055;border-radius:12px;background:linear-gradient(110deg,#1c806933,#0d1a29bb)}}.pl-consensus small{{color:#79edc6;font-size:9px;font-weight:900;letter-spacing:.11em}}.pl-consensus>b{{color:#fff;font-size:19px}}.pl-consensus>span{{color:#afc3d2;font-size:10px}}.pl-consensus>em{{color:#f1cf80;font-size:10px;font-style:normal}}.pl-consensus.empty>b{{font-size:13px}}
        .pl-team-scores{{padding:11px;border-radius:10px;background:#ffffff09}}.pl-team-scores>small{{color:#9db6c9;font-size:9px;font-weight:800;letter-spacing:.08em}}.pl-team-scores>div{{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:8px;margin-top:9px}}.pl-team-scores span{{display:flex;align-items:center;gap:7px;color:#e5edf4;font-size:10px;overflow-wrap:anywhere}}.pl-team-scores span:last-child{{justify-content:flex-end}}.pl-team-scores b{{color:#70e9c4;font-size:21px}}.pl-team-scores i{{color:#8198aa;font-style:normal}}
        .pl-probabilities{{display:grid;gap:10px}}.pl-prob>div{{display:flex;justify-content:space-between;margin-bottom:4px}}.pl-prob span,.pl-prob b{{font-size:10px}}.pl-prob span{{color:#dce7ef}}.pl-prob b{{color:#fff}}.pl-prob>i{{display:block;height:6px;overflow:hidden;border-radius:8px;background:#ffffff1a}}.pl-prob u{{display:block;height:100%;border-radius:8px;background:linear-gradient(90deg,#37c995,#80ebbd)}}
        .pl-market-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}.pl-market-grid>.pl-section{{margin-top:12px}}.pl-picks{{display:grid;gap:5px}}.pl-pick{{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px;border-radius:8px;background:#ffffff09}}.pl-pick>div{{display:grid;gap:3px;min-width:0}}.pl-pick b{{color:#eaf1f7;font-size:9px;overflow-wrap:anywhere}}.pl-pick small{{color:#91a8ba;font-size:8px}}.pl-pick>strong{{color:#75e8c4;font-size:10px;text-align:right;white-space:nowrap}}.pl-pick>strong small{{display:block;margin-top:2px;color:#f0cf83;font-weight:600}}.pl-empty{{padding:10px;color:#9eb1c1;font-size:10px}}.pl-notes{{color:#b9c9d6;font-size:10px;line-height:1.5}}.pl-notes p{{margin:5px 0}}.pl-foot{{margin-top:11px;color:#91a5b7;font-size:9px;line-height:1.5}}
        @media(max-width:640px){{.match-prediction-layout{{margin:13px 0;padding:11px;border-radius:15px}}.pl-head h3{{font-size:17px}}.pl-head p{{font-size:9px}}.pl-count{{font-size:8px;padding:6px 7px}}.pl-model-grid,.pl-market-grid{{grid-template-columns:1fr}}.pl-section,.pl-market-grid>.pl-section{{margin-top:9px;padding:11px}}}}
      </style>
      <header class="pl-head"><div><small>Conseil de prédiction · moteurs</small><h3>Prédictions du match</h3><p>Comparaison des analyses reçues.</p></div>
        <span class="pl-count">{analysis.get('providers_ok', 0)}/{analysis.get('providers_total', 0)} actifs</span></header>
      {section('Prédictions par modèle', '<div class="pl-model-grid">' + ''.join(provider_html(p) for p in providers) + '</div>')}
      {section('Parlons des équipes', teams_html)}
      {consensus}
      {section('Probabilités 1X2', probability_html)}
      <div class="pl-market-grid">{market_table('Total de buts', 'Over / Under', 12)}{market_table('Pair / impair', 'Pair / impair', 4)}</div>
      {extra_markets}
      {section('Sélections jouables', playable_html, f'Cote juste minimale : {analysis.get("minimum_odds", 1.5):.2f}')}
      {('<section class="pl-notes">' + model_notes + '</section>') if model_notes else ''}
      <footer class="pl-foot">Les probabilités sont des estimations statistiques, sans garantie de résultat.</footer>
    </section>
    """
