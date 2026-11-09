"""Mobile-first match prediction layout, based on aggregated real provider data."""

import html
import math


def _strength_radar(analysis, home, away):
    """Build a two-team PES-style radar from model output only."""
    market_values = analysis.get("market_probabilities") or analysis.get("recommendations") or []

    def find_probability(family, selectors, line=None):
        for pick in market_values:
            if pick.get("family") != family:
                continue
            if line is not None:
                try:
                    if float(pick.get("line")) != line:
                        continue
                except (TypeError, ValueError):
                    continue
            if str(pick.get("selection", "")).strip().lower() in selectors:
                try:
                    return max(0.0, min(100.0, float(pick.get("probability", 0)) * 100))
                except (TypeError, ValueError):
                    return None
        return None

    expected = analysis.get("expected_goals") or []
    home_xg = away_xg = None
    if expected:
        try:
            home_xg = sum(float(pair[0]) for pair in expected) / len(expected)
            away_xg = sum(float(pair[1]) for pair in expected) / len(expected)
        except (TypeError, ValueError, IndexError):
            home_xg = away_xg = None

    home_values, away_values = {}, {}
    metrics = (
        ("Victoire", find_probability("1X2", {"home", "1"}),
         find_probability("1X2", {"away", "2"})),
        ("Double chance", find_probability("Double chance", {"1x", "homeordraw", "homedraw"}),
         find_probability("Double chance", {"x2", "draworaway", "drawaway"})),
    )
    for label, home_value, away_value in metrics:
        if home_value is not None and away_value is not None:
            home_values[label], away_values[label] = home_value, away_value

    if home_xg is not None and away_xg is not None:
        home_values["Buts attendus"] = max(0.0, min(100.0, home_xg / 4 * 100))
        away_values["Buts attendus"] = max(0.0, min(100.0, away_xg / 4 * 100))
        home_values["Solidité défensive"] = max(0.0, min(100.0, 100 - away_xg / 4 * 100))
        away_values["Solidité défensive"] = max(0.0, min(100.0, 100 - home_xg / 4 * 100))

    for label, line in (("Marquer ≥1", 0.5), ("Marquer ≥2", 1.5)):
        home_value = find_probability("Total équipe domicile", {"over", "plus"}, line)
        away_value = find_probability("Total équipe extérieur", {"over", "plus"}, line)
        if home_value is not None and away_value is not None:
            home_values[label], away_values[label] = home_value, away_value

    axes = [label for label in ("Victoire", "Double chance", "Buts attendus",
                                "Marquer ≥1", "Marquer ≥2", "Solidité défensive")
            if label in home_values and label in away_values]
    if len(axes) < 3:
        return "<div class='pl-empty'>Pas assez de données modèles pour tracer le profil de force.</div>"

    cx, cy, radius = 180.0, 145.0, 88.0

    def point(index, scale):
        angle = -math.pi / 2 + 2 * math.pi * index / len(axes)
        return cx + math.cos(angle) * radius * scale, cy + math.sin(angle) * radius * scale

    grid = []
    for level in (0.25, 0.5, 0.75, 1.0):
        points = " ".join(f"{x:.1f},{y:.1f}" for x, y in
                           (point(index, level) for index in range(len(axes))))
        grid.append(f"<polygon points='{points}' class='pl-radar-grid'/>")
    spokes = []
    labels = []
    for index, label in enumerate(axes):
        x, y = point(index, 1.0)
        spokes.append(f"<line x1='{cx}' y1='{cy}' x2='{x:.1f}' y2='{y:.1f}' class='pl-radar-spoke'/>")
        lx, ly = point(index, 1.29)
        anchor = "end" if lx < cx - 8 else "start" if lx > cx + 8 else "middle"
        labels.append(f"<text x='{lx:.1f}' y='{ly + 4:.1f}' text-anchor='{anchor}' class='pl-radar-label'>{html.escape(label)}</text>")

    def values_polygon(values, class_name):
        points = " ".join(f"{x:.1f},{y:.1f}" for index, label in enumerate(axes)
                          for x, y in (point(index, values[label] / 100),))
        return f"<polygon points='{points}' class='{class_name}'/>"

    values_table = (
        "<div class='pl-radar-values'><div class='pl-radar-values-head'><span>Indicateur</span>"
        f"<b class='home'>{html.escape(str(home))}</b><b class='away'>{html.escape(str(away))}</b></div>"
        + "".join(
            f"<div><span>{html.escape(label)}</span><b class='home'>{home_values[label]:.0f}%</b>"
            f"<b class='away'>{away_values[label]:.0f}%</b></div>" for label in axes
        ) + "</div>"
    )
    return (
        "<div class='pl-radar-wrap'><svg class='pl-radar' viewBox='0 0 360 290' role='img' "
        f"aria-label='Profil comparatif {html.escape(str(home))} en rouge et {html.escape(str(away))} en bleu'>"
        f"{''.join(grid)}{''.join(spokes)}{values_polygon(home_values, 'pl-radar-home')}"
        f"{values_polygon(away_values, 'pl-radar-away')}{''.join(labels)}</svg>"
        f"<div class='pl-radar-legend'><span><i class='home'></i>{html.escape(str(home))}</span>"
        f"<span><i class='away'></i>{html.escape(str(away))}</span></div>"
        "<small class='pl-radar-scale'>Échelle commune 0–100 · indices dérivés des estimations des modèles</small>"
        f"{values_table}</div>"
    )


def _patterno_research(context, home, away):
    """Render supplementary historical context returned by Patterno."""
    if not isinstance(context, dict):
        return ""
    safe = html.escape

    def number(value, digits=1):
        try:
            return f"{float(value):.{digits}f}"
        except (TypeError, ValueError):
            return "—"

    def percent(value):
        return f"{number(value)}%" if value is not None else "—"

    def whole(value):
        try:
            return str(int(value))
        except (TypeError, ValueError):
            return "0"

    def score_chips(items):
        if not isinstance(items, list) or not items:
            return ""
        return "<div class='pl-patterno-scores'>" + "".join(
            f"<span>{safe(str(item.get('score') or '—'))} <small>{percent(item.get('pct'))}</small></span>"
            for item in items[:5] if isinstance(item, dict)
        ) + "</div>"

    def team_card(team_data, team_name):
        if not isinstance(team_data, dict):
            return ""
        stats = (
            ("Matchs observés", str(team_data.get("matches", "—"))),
            ("Buts marqués / match", number(team_data.get("avgFor"))),
            ("Buts encaissés / match", number(team_data.get("avgAgainst"))),
            ("Buts totaux / match", number(team_data.get("avgGoals"))),
            ("Victoires · nuls · défaites", " · ".join(percent(team_data.get(key)) for key in ("win", "drawPct", "loss"))),
            ("Plus de 2,5 buts", percent(team_data.get("over25"))),
            ("Plus de 3,5 buts", percent(team_data.get("over35"))),
            ("Les deux marquent", percent(team_data.get("btts"))),
            ("Clean sheets", percent(team_data.get("cleanSheet"))),
            ("Buts marqués domicile / extérieur", f"{number(team_data.get('avgHomeFor'))} / {number(team_data.get('avgAwayFor'))}"),
            ("Matchs domicile / extérieur", f"{whole(team_data.get('homeMatches'))} / {whole(team_data.get('awayMatches'))}"),
        )
        stat_html = "".join(
            f"<div><span>{safe(label)}</span><b>{safe(value)}</b></div>" for label, value in stats
        )
        recent = team_data.get("last") or []
        recent_html = "".join(
            f"<li><span>{safe(str(item.get('date') or ''))} · {safe(str(item.get('opp') or 'Adversaire'))}</span>"
            f"<b>{safe(str(item.get('f', '—')))}–{safe(str(item.get('a', '—')))} · {safe(str(item.get('res') or '—'))}</b></li>"
            for item in recent[:4] if isinstance(item, dict)
        )
        recent_section = ("<small class='pl-patterno-caption'>Derniers matchs de l’équipe</small><ul>"
                          + recent_html + "</ul>") if recent_html else ""
        league_rows = "".join(
            f"<li>{safe(str(item.get('name') or 'Ligue'))} · {whole(item.get('matches'))} matchs</li>"
            for item in (team_data.get("leagues") or [])[:3] if isinstance(item, dict)
        )
        leagues_section = ("<small class='pl-patterno-caption'>Ligues les plus fréquentes</small><ul>"
                           + league_rows + "</ul>") if league_rows else ""
        return (
            f"<article class='pl-patterno-team'><h5>{safe(str(team_name))}</h5>"
            f"<div class='pl-patterno-statgrid'>{stat_html}</div>"
            f"{score_chips(team_data.get('topScores'))}"
            f"{recent_section}"
            f"{leagues_section}"
            "</article>"
        )

    def recent_duels(items):
        return "".join(
            f"<li><span>{safe(str(item.get('date') or ''))} · {safe(str(item.get('league') or ''))}</span>"
            f"<b>{safe(str(item.get('home') or ''))} {safe(str(item.get('h', '—')))}–{safe(str(item.get('g', '—')))} {safe(str(item.get('away') or ''))}</b></li>"
            for item in (items or [])[:4] if isinstance(item, dict)
        )

    home_team, away_team = context.get("home_team"), context.get("away_team")
    team_cards = "".join((team_card(home_team, home), team_card(away_team, away)))
    h2h = context.get("h2h")
    h2h_html = ""
    if isinstance(h2h, dict):
        h2h_recent = ("<small class='pl-patterno-caption'>Duels récents</small><ul>"
                      + recent_duels(h2h.get("recent")) + "</ul>") if h2h.get("recent") else ""
        h2h_html = (
            "<article class='pl-patterno-h2h'><h5>Confrontations directes</h5>"
            f"<p><b>{whole(h2h.get('matches'))}</b> matchs · moyenne <b>{number(h2h.get('avgGoals'))}</b> buts"
            f" · +2,5 <b>{percent(h2h.get('over25'))}</b> · BTTS <b>{percent(h2h.get('btts'))}</b></p>"
            f"<p>{safe(str(home))} : <b>{whole(h2h.get('aWin'))}</b> victoires · Nuls : <b>{whole(h2h.get('draws'))}</b> · "
            f"{safe(str(away))} : <b>{whole(h2h.get('bWin'))}</b> victoires</p>"
            f"{score_chips(h2h.get('topScores'))}"
            f"{h2h_recent}"
            "</article>"
        )
    league = context.get("league")
    league_html = ""
    if isinstance(league, dict):
        label = "Tendance globale du dataset" if context.get("league_is_global_fallback") else str(league.get("name") or context.get("league_name") or "Ligue")
        league_stats = (
            ("Matchs", str(league.get("matches", "—"))),
            ("Équipes", str(league.get("teams", "—"))),
            ("Buts / match", number(league.get("avgGoals"))),
            ("Buts domicile / extérieur", f"{number(league.get('avgHome'))} / {number(league.get('avgAway'))}"),
            ("Plus de 1,5 buts", percent(league.get("over15"))),
            ("Plus de 2,5 buts", percent(league.get("over25"))),
            ("Plus de 3,5 buts", percent(league.get("over35"))),
            ("Plus de 4,5 buts", percent(league.get("over45"))),
            ("BTTS", percent(league.get("btts"))),
            ("1 · N · 2", " · ".join(percent(league.get(key)) for key in ("homeWin", "draw", "awayWin"))),
        )
        league_stats_html = "".join(
            f"<div><span>{safe(key)}</span><b>{safe(value)}</b></div>" for key, value in league_stats
        )
        league_html = (
            f"<article class='pl-patterno-league'><h5>{safe(label)}</h5>"
            f"<div class='pl-patterno-statgrid'>{league_stats_html}</div>"
            f"{score_chips(league.get('topScores'))}</article>"
        )
    if not team_cards and not h2h_html and not league_html:
        return "<div class='pl-empty'>Les données historiques Patterno sont momentanément indisponibles pour ces équipes.</div>"
    meta = context.get("meta") or {}
    period = ""
    if meta.get("from") or meta.get("to"):
        period = f"Base Patterno · {meta.get('total', '—')} matchs · {meta.get('from', '?')} → {meta.get('to', '?')}"
    styles = ("<style>.pl-patterno-data{margin-top:12px;padding:0 12px 12px;border:1px solid #ffffff20;"
              "border-radius:13px;background:#07101b66}.pl-patterno-data>summary{padding:13px 0;color:#eaf7f1;"
              "font-size:12px;font-weight:800;cursor:pointer}.pl-patterno-teams{display:grid;grid-template-columns:"
              "repeat(2,minmax(0,1fr));gap:9px}.pl-patterno-team,.pl-patterno-h2h,.pl-patterno-league{min-width:0;"
              "margin-top:9px;padding:11px;border:1px solid #ffffff18;border-radius:11px;background:#ffffff08}"
              ".pl-patterno-data h5{margin:0 0 8px;color:#fff;font-size:12px}.pl-patterno-statgrid{display:grid;"
              "grid-template-columns:repeat(2,minmax(0,1fr));gap:5px}.pl-patterno-statgrid>div{display:grid;gap:3px;"
              "padding:6px;border-radius:7px;background:#0002}.pl-patterno-statgrid span{color:#9eb1c1;font-size:9px}"
              ".pl-patterno-statgrid b{color:#e9f6f0;font-size:10px}.pl-patterno-scores{display:flex;gap:5px;"
              "flex-wrap:wrap;margin-top:8px}.pl-patterno-scores span{padding:5px 7px;border-radius:7px;"
              "background:#ffffff10;color:#eaf7f1;font-size:10px;font-weight:800}.pl-patterno-scores small{"
              "margin-left:4px;color:#78e8c1;font-size:9px}.pl-patterno-caption{display:block;margin:8px 0 4px;"
              "color:#9eb1c1;font-size:9px}.pl-patterno-team ul,.pl-patterno-h2h ul{display:grid;gap:4px;"
              "margin:4px 0 0;padding:0;list-style:none}.pl-patterno-team li,.pl-patterno-h2h li{display:flex;"
              "justify-content:space-between;gap:8px;padding:5px 6px;border-radius:6px;background:#ffffff08;"
              "color:#b8c9d8;font-size:9px}.pl-patterno-team li b,.pl-patterno-h2h li b{color:#f1f6fa;"
              "text-align:right}.pl-patterno-h2h p{margin:5px 0;color:#b8c9d8;font-size:10px;line-height:1.5}"
              "@media(max-width:640px){.pl-patterno-teams{grid-template-columns:1fr}}</style>")
    return (
        styles +
        "<details class='pl-patterno-data'><summary>Patterno · historiques des équipes, duel et ligue</summary>"
        f"<small class='pl-patterno-caption'>{safe(period) if period else 'Statistiques historiques Patterno'}</small>"
        f"<div class='pl-patterno-teams'>{team_cards}</div>{h2h_html}{league_html}</details>"
    )


def _historical_graphs(context, home, away):
    """Render league-matched form curves and comparisons from FC Matchday Atlas."""
    if not isinstance(context, dict) or not context.get("data_available"):
        return ""
    safe = html.escape
    teams = context.get("teams") if isinstance(context.get("teams"), dict) else {}
    home_data, away_data = teams.get("home") or {}, teams.get("away") or {}
    h2h = context.get("head_to_head") if isinstance(context.get("head_to_head"), list) else []
    league = str(context.get("league") or "Compétition")
    latest = str(context.get("latest_match_at") or "")
    if "T" in latest:
        latest = latest[:16].replace("T", " · ") + " UTC"
    source_note = (f" · {int(context.get('snapshot_count') or 0)} score(s) issus d’une dernière capture"
                   if context.get("snapshot_count") else "")

    def metric_value(stats, key):
        try:
            value = float((stats or {}).get(key))
            return value if math.isfinite(value) and value >= 0 else None
        except (TypeError, ValueError):
            return None

    def display(value, suffix=""):
        return "—" if value is None else f"{value:.1f}{suffix}"

    def trend_chart(samples, name):
        if len(samples) < 2:
            return ("<div class='pl-history-empty'>Historique récent insuffisant pour tracer la courbe "
                    "dans cette compétition.</div>")
        scored = [float(row["scored"]) for row in samples]
        conceded = [float(row["conceded"]) for row in samples]
        maximum = max(scored + conceded + [1.0])
        left, right, top, bottom = 18.0, 282.0, 12.0, 83.0

        def point(index, value):
            x = left + (right - left) * index / max(1, len(samples) - 1)
            y = bottom - (bottom - top) * value / maximum
            return x, y

        def series(values, css_class):
            coords = [point(i, value) for i, value in enumerate(values)]
            path = " ".join(("M" if index == 0 else "L") + f"{x:.1f},{y:.1f}"
                            for index, (x, y) in enumerate(coords))
            circles = "".join(f"<circle cx='{x:.1f}' cy='{y:.1f}' r='2.4'/>" for x, y in coords)
            return f"<path class='{css_class}' d='{path}'/><g class='{css_class}-dots'>{circles}</g>"

        points = "".join(
            f"<i hidden class='pl-history-point' data-for='{row['scored']:.2f}' "
            f"data-against='{row['conceded']:.2f}' data-result='{safe(row.get('result') or '')}'></i>"
            for row in samples
        )
        return (
            f"<div class='pl-history-trend' aria-label='Courbe de forme de {safe(name)}'>"
            f"<svg viewBox='0 0 300 98' role='img' aria-label='Buts marqués et encaissés sur {len(samples)} matchs'>"
            f"<line class='pl-history-guideline' x1='{left}' y1='12' x2='{right}' y2='12'/>"
            f"<line class='pl-history-guideline' x1='{left}' y1='47' x2='{right}' y2='47'/>"
            f"<line class='pl-history-guideline' x1='{left}' y1='{bottom}' x2='{right}' y2='{bottom}'/>"
            f"{series(scored, 'pl-history-for')}{series(conceded, 'pl-history-against')}"
            "</svg>"
            f"<div class='pl-history-legend'><span><i class='for'></i>Buts marqués</span>"
            f"<span><i class='against'></i>Buts encaissés</span><small>{len(samples)} matchs · ancien → récent</small></div>"
            f"{points}</div>"
        )

    team_cards = []
    for side, data, fallback_name in (("home", home_data, home), ("away", away_data, away)):
        stats = data.get("stats") if isinstance(data.get("stats"), dict) else None
        samples = data.get("matches") if isinstance(data.get("matches"), list) else []
        name = str(data.get("name") or fallback_name)
        form = " ".join(
            f"<span class='pl-history-result {safe(row.get('result') or '')}' "
            f"aria-label='{safe(row.get('result') or 'résultat')}'>{safe(row.get('result') or '·')}</span>"
            for row in samples
        )
        stats_line = (
            f"<div class='pl-history-team-stats'><span>{int(metric_value(stats, 'played') or 0)} matchs dans la ligue</span>"
            f"<b>{display(metric_value(stats, 'win_pct'), '%')} de victoires</b></div>"
            if stats else "<div class='pl-history-empty'>Pas de bilan de ligue disponible pour cette équipe.</div>"
        )
        team_cards.append(
            f"<article class='pl-history-team'><h5>{safe(name)}</h5>{stats_line}"
            f"{trend_chart(samples, name)}"
            f"<div class='pl-history-form' aria-label='Résultats récents, ancien vers récent'>{form}</div></article>"
        )

    comparisons = []
    metrics = (("Victoires", "win_pct", "%"), ("Buts marqués / match", "avg_goals_for", ""),
               ("Buts encaissés / match", "avg_goals_against", ""))
    home_stats, away_stats = home_data.get("stats") or {}, away_data.get("stats") or {}
    for label, key, suffix in metrics:
        left_value, right_value = metric_value(home_stats, key), metric_value(away_stats, key)
        if left_value is None and right_value is None:
            continue
        scale = max(left_value or 0, right_value or 0, 1)
        left_width = 100 * (left_value or 0) / scale
        right_width = 100 * (right_value or 0) / scale
        comparisons.append(
            f"<div class='pl-history-metric'><div><span>{safe(label)}</span>"
            f"<b>{display(left_value, suffix)} <i>·</i> {display(right_value, suffix)}</b></div>"
            f"<div class='pl-history-dual'><span class='home' style='--bar:{left_width:.1f}%'></span>"
            f"<span class='away' style='--bar:{right_width:.1f}%'></span></div></div>"
        )
    comparison_body = "".join(comparisons) if comparisons else (
        "<div class='pl-history-empty'>Statistiques comparables indisponibles.</div>")
    comparison_html = (
        f"<article class='pl-history-comparison'><h5>Comparaison dans cette ligue</h5>"
        f"<div class='pl-history-legend'><span><i class='for'></i>{safe(home)}</span>"
        f"<span><i class='against'></i>{safe(away)}</span></div>"
        f"{comparison_body}"
        "</article>"
    )

    duel_html = ""
    if h2h:
        counts = {"V": 0, "N": 0, "D": 0}
        for row in h2h:
            if row.get("result") in counts:
                counts[row["result"]] += 1
        total = len(h2h)
        segments = "".join(
            f"<i class='{kind}' style='--share:{100 * count / total:.1f}%' title='{label} : {count}'></i>"
            for kind, label, count in (("home", home, counts["V"]), ("draw", "Nuls", counts["N"]),
                                       ("away", away, counts["D"])) if count
        )
        duel_rows = "".join(
            f"<span>{safe(str(row['home_goals']))}–{safe(str(row['away_goals']))}</span>" for row in h2h[-5:]
        )
        duel_html = (
            f"<article class='pl-history-duels'><h5>Confrontations directes récentes</h5>"
            f"<p>{total} duel(s) retrouvé(s) dans cette compétition · {counts['V']} V · {counts['N']} N · {counts['D']} D</p>"
            f"<div class='pl-history-stack' aria-label='Résultats des confrontations'>{segments}</div>"
            f"<div class='pl-history-scores'>{duel_rows}</div></article>"
        )
    else:
        duel_html = ("<article class='pl-history-duels'><h5>Confrontations directes</h5>"
                     "<div class='pl-history-empty'>Aucun duel récent commun trouvé dans cette compétition.</div></article>")

    has_team_history = any(data.get("matches") or data.get("stats") for data in (home_data, away_data))
    if not has_team_history:
        return ""
    styles = (
        "<style>.pl-history{margin:12px 0;padding:0 12px 12px;border:1px solid #ffffff20;border-radius:14px;"
        "background:linear-gradient(145deg,#0c1725,#111f30)}.pl-history>summary{padding:14px 0;color:#edf7ff;"
        "font-size:13px;font-weight:850;cursor:pointer}.pl-history-caption{display:block;color:#98a9bd;font-size:10px;"
        "margin:0 0 7px}.pl-history-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}"
        ".pl-history-team,.pl-history-comparison,.pl-history-duels{min-width:0;padding:11px;border-radius:11px;"
        "background:#ffffff08;border:1px solid #ffffff12}.pl-history h5{margin:0 0 7px;color:#f5f8ff;font-size:12px}"
        ".pl-history-team-stats{display:flex;justify-content:space-between;gap:5px;color:#a8b9ca;font-size:9px}"
        ".pl-history-team-stats b{color:#e8f5ff}.pl-history-trend{margin-top:7px}.pl-history-trend svg{display:block;"
        "width:100%;height:auto;overflow:visible}.pl-history-guideline{stroke:#ffffff18;stroke-width:1}.pl-history-for,.pl-history-against{"
        "fill:none;stroke-width:2.4;stroke-linecap:round;stroke-linejoin:round}.pl-history-for{stroke:#ff7285}.pl-history-against{"
        "stroke:#69c8ff;stroke-dasharray:4 3}.pl-history-for-dots circle{fill:#ff7285}.pl-history-against-dots circle{"
        "fill:#69c8ff}.pl-history-legend{display:flex;align-items:center;flex-wrap:wrap;gap:10px;color:#aab9c9;font-size:9px}"
        ".pl-history-legend>span{display:inline-flex;align-items:center;gap:4px}.pl-history-legend i{display:inline-block;"
        "width:13px;height:2px;border-radius:2px}.pl-history-legend i.for{background:#ff7285}.pl-history-legend i.against{"
        "background:#69c8ff}.pl-history-legend small{margin-left:auto;color:#8293a7}.pl-history-form{display:flex;gap:4px;"
        "margin-top:8px}.pl-history-result{display:grid;place-items:center;width:18px;height:18px;border-radius:5px;"
        "background:#ffffff12;color:#aab9c9;font-size:9px;font-weight:800}.pl-history-result.V{color:#81efc2;background:#124b42}"
        ".pl-history-result.N{color:#f2d38a;background:#4b3b16}.pl-history-metric{margin-top:10px}.pl-history-metric>div:first-child{"
        "display:flex;justify-content:space-between;gap:8px;color:#a9bacb;font-size:10px}.pl-history-metric b{color:#fff;white-space:nowrap}"
        ".pl-history-metric b i{color:#8495aa;font-style:normal}.pl-history-dual{display:flex;gap:3px;margin-top:5px;height:6px}"
        ".pl-history-dual span{width:var(--bar);border-radius:5px}.pl-history-dual .home{background:#ff7285}.pl-history-dual .away{"
        "background:#69c8ff}.pl-history-stack{display:flex;height:9px;overflow:hidden;gap:2px;border-radius:8px;background:#ffffff10}"
        ".pl-history-stack i{width:var(--share);background:#ff7285}.pl-history-stack i.draw{background:#f2d38a}.pl-history-stack i.away{"
        "background:#69c8ff}.pl-history-duels p{margin:0 0 8px;color:#aab9c9;font-size:10px}.pl-history-scores{display:flex;"
        "flex-wrap:wrap;gap:5px;margin-top:9px}.pl-history-scores span{padding:4px 7px;border-radius:6px;background:#ffffff10;"
        "color:#ecf4ff;font-size:10px;font-weight:800}.pl-history-empty{padding:9px 0;color:#9aabba;font-size:10px}"
        "@media(max-width:640px){.pl-history-grid{grid-template-columns:1fr}.pl-history-legend small{margin-left:0}}</style>"
    )
    return (
        styles + "<details class='pl-history' open><summary>Courbes de forme · historique FC</summary>"
        f"<small class='pl-history-caption'>{safe(league)} · statistiques séparées par compétition"
        f"{(' · données observées jusqu’au ' + safe(latest)) if latest else ''}{safe(source_note)}"
        " · données historiques, pas une garantie de résultat</small>"
        f"<div class='pl-history-grid'>{''.join(team_cards)}</div>{comparison_html}{duel_html}</details>"
    )


def _recent_form_check(context, model_total, family=None, selection=None, line=None):
    """Oppose la forme récente au conseil affiché, pas seulement au modèle.

    C'est un garde-fou, pas un décor : la ligne dit si les derniers matchs des
    deux équipes vont dans le sens du pari (vert), restent proches (gris), ou
    le contredisent (ambre), avant que le parieur mise.
    """
    if not isinstance(context, dict) or not context.get("data_available"):
        return ""
    teams = context.get("teams") if isinstance(context.get("teams"), dict) else {}
    samples = {}
    for side in ("home", "away"):
        rows = (teams.get(side) or {}).get("matches")
        samples[side] = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    window = min(len(samples["home"]), len(samples["away"]))
    if window < 3:
        return ""
    totals = []
    for side in ("home", "away"):
        rows = samples[side][-window:]
        try:
            totals.append(sum(float(row.get("scored", 0)) + float(row.get("conceded", 0))
                              for row in rows) / window)
        except (TypeError, ValueError):
            return ""
    average = sum(totals) / len(totals)
    average_text = f"{average:.1f}".replace(".", ",")

    model_value = None
    try:
        if model_total is not None:
            model_value = float(model_total)
    except (TypeError, ValueError):
        model_value = None

    direction = None
    line_value = None
    try:
        if line not in (None, ""):
            line_value = float(line)
    except (TypeError, ValueError):
        line_value = None
    raw_family = str(family or "").lower()
    raw_selection = str(selection or "").strip().lower()
    goals_market = "total de buts" in raw_family or "marquent" in raw_family
    # Un conseil 1X2, score exact ou total d'une seule équipe ne se vérifie pas
    # avec une moyenne de buts du match : la ligne reste sur les marchés
    # qu'elle peut réellement juger.
    if not goals_market:
        return ""
    if line_value is not None and "total de buts" in raw_family:
        if raw_selection in ("under", "moins"):
            direction = "under"
        elif raw_selection in ("over", "plus"):
            direction = "over"

    tone = "neutral"
    parts = [f"Forme récente : <b>{average_text} buts par match</b> "
             f"sur les {window} derniers de chaque équipe"]
    if direction is not None:
        line_text = f"{line_value:g}".replace(".", ",")
        gap = average - line_value
        if direction == "under":
            if gap > 1.0:
                tone, verdict = "warn", f"au-dessus du « moins de {line_text} » conseillé"
            elif gap < -1.0:
                tone, verdict = "good", f"nettement sous le « moins de {line_text} » conseillé"
            else:
                verdict = f"proche de la ligne du « moins de {line_text} »"
        else:
            if gap < -1.0:
                tone, verdict = "warn", f"sous le « plus de {line_text} » conseillé"
            elif gap > 1.0:
                tone, verdict = "good", f"nettement au-dessus du « plus de {line_text} » conseillé"
            else:
                verdict = f"proche de la ligne du « plus de {line_text} »"
        parts.append(verdict)
    if model_value is not None:
        model_text = f"{model_value:.1f}".replace(".", ",")
        parts.append(f"le modèle attend <b>{model_text}</b>")
        if direction is None and abs(average - model_value) >= 1.5:
            tone = "warn"
            parts.append("écart à vérifier avant de miser")
    model_attr = f" data-model='{model_value:.1f}'" if model_value is not None else ""
    return (
        f"<div class='pl-form-check {tone}' data-tone='{tone}' "
        f"data-average='{average_text}'{model_attr}>"
        + " · ".join(parts) + "</div>"
    )


def _pitch_oracle_detail(block, home, away):
    """Render the whole Pitch Oracle answer: distributions, prices, and its proof.

    The service is consulted for everything it can give, so everything it gives
    is shown here — including the markets it declares unreliable, which stay
    visible and labelled rather than hidden.
    """
    if not isinstance(block, dict):
        return ""
    safe = html.escape
    markets = block.get("markets") if isinstance(block.get("markets"), dict) else {}
    reliability = block.get("reliability") if isinstance(block.get("reliability"), dict) else {}
    if not markets:
        return ""

    def pct(value):
        try:
            return f"{max(0.0, min(100.0, float(value) * 100)):.1f} %"
        except (TypeError, ValueError):
            return "—"

    def num(value, digits=2):
        try:
            return f"{float(value):.{digits}f}"
        except (TypeError, ValueError):
            return "—"

    def badge(state):
        if not isinstance(state, dict) or not state.get("available"):
            return "<i class='po-badge off'>non fourni</i>"
        if state.get("reliable"):
            return "<i class='po-badge good'>fiable · backtest</i>"
        return "<i class='po-badge warn'>non garanti</i>"

    def state_of(market):
        entry = (reliability.get("markets") or {}).get(market)
        if not isinstance(entry, dict):
            entry = markets.get(market)
        return entry if isinstance(entry, dict) else {}

    def edge_rows(rows, market_name):
        html_rows = []
        for item in rows or []:
            if not isinstance(item, dict):
                continue
            try:
                edge = float(item.get("edge"))
            except (TypeError, ValueError):
                continue
            odds = item.get("book_odds")
            if odds is None:
                continue
            cls = "good" if edge > 0 else "bad"
            html_rows.append(
                "<div class='po-edge'>"
                f"<span>{safe(str(item.get('label') or item.get('side') or market_name))}</span>"
                f"<b>cote {num(odds)}</b>"
                f"<span>{pct(item.get('probability'))}</span>"
                f"<em class='{cls}'>{'+' if edge > 0 else ''}{edge * 100:.1f} pts</em>"
                "</div>")
        return "".join(html_rows)

    cards = []

    winner = markets.get("1x2") or {}
    if winner.get("available"):
        names = (("1", safe(str(home))), ("X", "Match nul"), ("2", safe(str(away))))
        bars = "".join(
            "<div class='po-bar'><span>{}</span><i><u style='width:{:.1f}%'></u></i><b>{}</b></div>".format(
                label, min(100.0, float((winner.get("probabilities") or {}).get(key) or 0) * 100),
                pct((winner.get("probabilities") or {}).get(key)))
            for key, label in names)
        cards.append(
            "<article class='po-card'><header><h5>1X2</h5>"
            + badge(state_of("1x2")) + "</header>"
            + f"<p class='po-source'>Source du calcul · {safe(str(winner.get('source') or 'modèle'))}</p>"
            + bars + edge_rows(winner.get("edges"), "1X2") + "</article>")

    total = markets.get("total") or {}
    if total.get("available"):
        playable = total.get("playable") or []
        rows = "".join(
            "<div class='po-line'><span>{}</span><b>+</b><em>{}</em><b>−</b><em>{}</em></div>".format(
                num(row.get("line"), 1), pct(row.get("over")), pct(row.get("under")))
            for row in playable if isinstance(row, dict))
        cards.append(
            "<article class='po-card'><header><h5>Total de buts</h5>"
            + badge(state_of("total")) + "</header>"
            + f"<p class='po-source'>But total attendu · <b>{num(total.get('expected'), 2)}</b>"
              f" · {len(total.get('lines') or [])} lignes publiées, "
              f"{len(playable)} jouables · source {safe(str(total.get('source') or 'modèle'))}</p>"
            + rows + "<small class='po-caption'>Comparé aux prix réellement proposés</small>"
            + edge_rows(total.get("edges"), "Total") + "</article>")

    parity = markets.get("odd_even") or {}
    if parity.get("available"):
        probabilities = parity.get("probabilities") or {}
        rows = "".join(
            "<div class='po-bar'><span>{}</span><i><u style='width:{:.1f}%'></u></i><b>{}</b></div>".format(
                label, min(100.0, float(probabilities.get(key) or 0) * 100), pct(probabilities.get(key)))
            for key, label in (("pair", "Pair"), ("impair", "Impair"),
                               ("even", "Pair"), ("odd", "Impair"))
            if probabilities.get(key) is not None)
        cards.append(
            "<article class='po-card'><header><h5>Pair / impair</h5>"
            + badge(state_of("odd_even")) + "</header>"
            + f"<p class='po-source'>Source du calcul · {safe(str(parity.get('source') or 'modèle'))}</p>"
            + rows + "</article>")

    exact = markets.get("exact_score") or {}
    if exact.get("available"):
        scores = "".join(
            f"<span class='po-score'>{safe(str(row.get('score')))}<small>{pct(row.get('probability'))}</small></span>"
            for row in (exact.get("top_scores") or [])[:5] if isinstance(row, dict))
        cards.append(
            "<article class='po-card'><header><h5>Score exact</h5>"
            + badge(state_of("exact_score")) + "</header>"
            + f"<p class='po-source'>Méthode · {safe(str(exact.get('method') or 'modèle'))}</p>"
            + f"<div class='po-scores'>{scores}</div>" + edge_rows(exact.get("edges"), "Score exact")
            + "</article>")

    history = block.get("history") if isinstance(block.get("history"), dict) else {}
    try:
        history_line = (f"{int(history.get('home_matches') or 0)} matchs pour {safe(str(home))} · "
                        f"{int(history.get('away_matches') or 0)} matchs pour {safe(str(away))}")
    except (TypeError, ValueError):
        history_line = "Historique non communiqué"
    proof = reliability.get("markets") or {}
    proven = []
    for market, label in (("1x2", "1X2"), ("total", "total"), ("odd_even", "pair / impair"),
                          ("exact_score", "score exact")):
        backtest = (proof.get(market) or {}).get("backtest") or {}
        if not backtest:
            continue
        if backtest.get("p_value") is not None:
            # Le score exact se mesure sur son premier choix, les autres marchés
            # sur leur issue la plus probable : mêmes colonnes, clés différentes.
            model_rate = backtest.get("model_acc", backtest.get("model_top1_acc"))
            base_rate = backtest.get("baseline_acc", backtest.get("baseline_top1_acc"))
            if model_rate is None or base_rate is None:
                continue
            proven.append(
                f"{label} · précision {pct(model_rate)} contre {pct(base_rate)} pour la référence "
                f"· p = {float(backtest['p_value']):.2g}")
        elif backtest.get("model_mae") is not None:
            proven.append(
                f"{label} · erreur moyenne {num(backtest.get('model_mae'))} contre "
                f"{num(backtest.get('baseline_mae'))} pour la référence")
    styles = (
        "<style>.pl-pitch-oracle{margin-top:12px;padding:0 12px 12px;border:1px solid #6ee7c044;"
        "border-radius:13px;background:#07101b66}.pl-pitch-oracle>summary{padding:13px 0;color:#eaf7f1;"
        "font-size:12px;font-weight:800;cursor:pointer;list-style:none}.pl-pitch-oracle>summary::-webkit-details-marker{display:none}"
        ".pl-pitch-oracle>summary::after{content:'＋';float:right;color:#79edc6}.pl-pitch-oracle[open]>summary::after{content:'−'}"
        ".po-head{display:flex;flex-wrap:wrap;gap:6px;color:#9eb1c1;font-size:9px;margin:0 0 10px}"
        ".po-cards{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}"
        ".po-card{min-width:0;padding:11px;border:1px solid #ffffff18;border-radius:11px;background:#ffffff08}"
        ".po-card>header{display:flex;align-items:center;justify-content:space-between;gap:6px;margin-bottom:6px}"
        ".po-card h5{margin:0;color:#fff;font-size:11px}.po-badge{font-style:normal;font-size:8px;font-weight:850;"
        "padding:3px 6px;border-radius:99px;background:#ffffff14;color:#b8c9d8;white-space:nowrap}"
        ".po-badge.good{background:#1c806944;color:#8cf0ce}.po-badge.warn{background:#8a6d2b33;color:#f1cf80}"
        ".po-badge.off{background:#ffffff10;color:#8793a9}"
        ".po-source{margin:0 0 7px;color:#9eb1c1;font-size:9px;line-height:1.4}.po-source b{color:#e9f6f0}"
        ".po-bar{display:grid;grid-template-columns:minmax(0,1fr) 84px auto;gap:7px;align-items:center;"
        "padding:5px 0;border-top:1px solid #ffffff10}.po-bar span{color:#e5edf4;font-size:10px;"
        "overflow-wrap:anywhere}.po-bar b{color:#78e8c1;font-size:10px}.po-bar i{display:block;height:6px;"
        "border-radius:8px;background:#ffffff1a;overflow:hidden}.po-bar u{display:block;height:100%;"
        "border-radius:8px;background:linear-gradient(90deg,#37c995,#80ebbd)}"
        ".po-line{display:flex;align-items:center;gap:6px;padding:5px 6px;margin-top:4px;border-radius:7px;"
        "background:#0003;color:#e5edf4;font-size:9px}.po-line span{flex:1;font-weight:800}"
        ".po-line b{color:#9eb1c1}.po-line em{font-style:normal;color:#78e8c1;margin-right:4px}"
        ".po-edge{display:grid;grid-template-columns:minmax(0,1fr) auto auto auto;gap:7px;align-items:center;"
        "padding:5px 6px;margin-top:4px;border-radius:7px;background:#ffffff08;font-size:9px}"
        ".po-edge span{color:#c4d1dc;overflow-wrap:anywhere}.po-edge b{color:#e9f6f0}"
        ".po-edge em{font-style:normal;font-weight:850}.po-edge em.good{color:#8cf0ce}.po-edge em.bad{color:#ff9d7a}"
        ".po-caption{display:block;margin:9px 0 2px;color:#9eb1c1;font-size:9px}"
        ".po-scores{display:flex;flex-wrap:wrap;gap:5px}.po-score{padding:5px 7px;border-radius:7px;"
        "background:#ffffff10;color:#eaf7f1;font-size:10px;font-weight:800}.po-score small{margin-left:4px;"
        "color:#78e8c1;font-size:9px}.po-proof{margin:10px 0 0;color:#9eb1c1;font-size:9px;line-height:1.5}"
        "@media(max-width:640px){.po-cards{grid-template-columns:1fr}.po-bar{grid-template-columns:minmax(0,1fr) 60px auto}}</style>")
    odds_used = block.get("odds_used") or {}
    odds_note = ""
    if odds_used.get("1x2"):
        odds_note = ("cotes 1X2 transmises · "
                     + " · ".join(f"{key} {num(value)}" for key, value in odds_used["1x2"].items()))
    return (
        styles +
        "<details class='pl-pitch-oracle'><summary>Pitch Oracle · modèle propre à cette ligue, "
        "distributions complètes et comparaison aux cotes</summary>"
        "<div class='po-head'><span>Modèle " + safe(str(block.get('model_version') or '—'))
        + "</span><span>Famille " + safe(str(block.get('family') or '—')) + "</span>"
        + "<span>" + safe(str(reliability.get('n_matches') or '—')) + " matchs de la ligue</span>"
        + "<span>" + safe(history_line) + "</span>"
        + ("<span>" + safe(odds_note) + "</span>" if odds_note else "") + "</div>"
        "<div class='po-cards'>" + "".join(cards) + "</div>"
        + (("<p class='po-proof'>Backtest publié par le service — " + safe(" · ".join(proven))
            + ". « fiable » signifie que le modèle bat la référence sur ce marché, pas que le pari est gagné.</p>")
           if proven else "")
        + "</details>"
    )


def render_match_section(analysis, home, away, match_id=None):
    safe = html.escape
    providers = analysis.get("providers") or []
    recommendations = analysis.get("recommendations") or []
    markets = analysis.get("market_probabilities") or recommendations
    provenance = analysis.get("provenance") or {}
    feed = provenance.get("feed") or {}
    source_name = feed.get("source") or provenance.get("source") or "Source non précisée"
    feed_time = feed.get("updated_at") or "heure indisponible"
    analysis_time = provenance.get("calculated_at") or "heure indisponible"
    source_age = " · cache" if feed.get("stale") else " · flux courant"
    context = provenance.get("input") or {}
    odds = context.get("odds_1x2") or {}
    odds_summary = " · ".join(
        f"{label} {odds.get(key)}" for key, label in
        (("home_1", "1"), ("draw_N", "N"), ("away_2", "2")) if odds.get(key) is not None
    ) or "cotes 1X2 indisponibles"
    provenance_html = (
        "<aside class='pl-provenance' aria-label='Origine et date de l’analyse'>"
        f"<div><b>DONNÉES DU MATCH</b><span>{safe(str(source_name))}{safe(source_age)} · mise à jour {safe(str(feed_time))}</span>"
        f"<small>{safe(str(context.get('league') or 'Compétition inconnue'))} · {safe(str(context.get('home') or home))} vs {safe(str(context.get('away') or away))} · {safe(odds_summary)}</small></div>"
        f"<div><b>ESTIMATION DES MODÈLES</b><span>Calculée {safe(str(analysis_time))}{' · résultat en cache' if analysis.get('cache_hit') else ''}</span>"
        f"<small>{analysis.get('providers_ok', 0)}/{analysis.get('providers_total', 0)} moteurs actifs. Les probabilités affichées sont leurs estimations agrégées.</small></div>"
        "</aside>"
    )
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
        guru_details = []
        value_rows = (provider.get("value_bets") or []) if ok else []
        for item in value_rows[:4]:
            try:
                line = f" · ligne {float(item['line']):g}" if item.get("line") is not None else ""
                guru_details.append(
                    "<div class='pl-model-pick'><span>Value bet · "
                    + safe(str(item.get("market") or "Marché")) + line + "</span><b>"
                    + f"{float(item['probability']) * 100:.1f}% · cote "
                    + f"{float(item['offered_odds']):.2f} · edge {float(item['edge']) * 100:.1f}%"
                    + "</b></div>"
                )
            except (KeyError, TypeError, ValueError):
                continue
        if provider.get("name") == "FIFA Guru" and ok:
            h2h = provider.get("head_to_head")
            if isinstance(h2h, dict) and h2h.get("matches"):
                guru_details.append(
                    "<small>Confrontations directes · "
                    + f"{int(h2h.get('matches', 0))} matchs · "
                    + f"{int(h2h.get('home_wins', 0))} domicile · {int(h2h.get('draws', 0))} nuls · "
                    + f"{int(h2h.get('away_wins', 0))} extérieur · moyenne {float(h2h.get('avg_goals', 0)):.1f} buts"
                    + "</small>"
                )
            confidence_score = provider.get("confidence_score")
            try:
                confidence_text = f"Confiance du modèle · {float(confidence_score) * 100:.0f}%"
            except (TypeError, ValueError):
                confidence_text = ""
            if confidence_text:
                guru_details.insert(0, "<small>" + confidence_text + "</small>")
            if not provider.get("value_bets"):
                guru_details.append("<small>Aucun pari à valeur détecté pour les cotes reçues.</small>")
        return (
            f"<article class='pl-model {'good' if ok else 'bad'}'><header><i></i>"
            f"<b>{safe(provider.get('name', 'Moteur IA'))}</b><span>{'ACTIF' if ok else 'INDISPONIBLE'}</span></header>"
            f"<small class='pl-meta'>{safe(str(details))}</small>"
            f"<div class='pl-model-picks'>{''.join(picks) or '<small>Aucune sélection reçue</small>'}"
            f"{''.join(guru_details)}</div></article>"
        )

    consensus_candidates = [p for p in recommendations if p.get("provider_count", 0) >= 2]
    top = max(consensus_candidates, key=lambda p: (p.get("provider_count", 0), pct(p))) if consensus_candidates else None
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

    def plain_bet(pick):
        """Traduit un choix technique en une phrase comprise par tous."""
        family = str(pick.get("family") or "")
        raw = str(pick.get("selection") or "").strip().lower()
        shown = selection(pick.get("selection"))
        line = pick.get("line")
        try:
            line_value = float(line) if line not in (None, "") else None
        except (TypeError, ValueError):
            line_value = None
        goals = None
        if line_value is not None and raw in ("over", "plus", "under", "moins"):
            goals = math.ceil(line_value) if raw in ("over", "plus") else math.floor(line_value)
        if family == "1X2":
            if raw in ("home", "1"):
                return f"victoire de {home}"
            if raw in ("away", "2"):
                return f"victoire de {away}"
            if raw in ("draw", "x"):
                return "match nul"
        if family == "Double chance":
            if raw in ("1x", "homeordraw", "homedraw"):
                return f"{home} ne perd pas (victoire ou nul)"
            if raw in ("x2", "draworaway", "drawaway"):
                return f"{away} ne perd pas (victoire ou nul)"
            if raw == "12":
                return "aucun match nul"
        if family == "Total de buts" and goals is not None:
            if raw in ("over", "plus"):
                return f"au moins {goals} buts dans le match"
            if raw in ("under", "moins"):
                return f"au plus {goals} buts dans le match"
        if family == "Les deux équipes marquent":
            if raw in ("yes", "oui", "o", "1"):
                return "les deux équipes marquent"
            if raw in ("no", "non", "n", "2"):
                return "au moins une équipe ne marque pas"
        if family.startswith("Total équipe") and goals is not None and raw in ("over", "plus"):
            team = away if "extérieur" in family else home
            return f"{team} marque au moins {goals} but{'s' if goals > 1 else ''}"
        if family == "Pair / impair":
            if raw in ("even", "pair"):
                return "un nombre total de buts pair"
            if raw in ("odd", "impair"):
                return "un nombre total de buts impair"
        if family == "Score exact":
            return f"un score exact de {shown}"
        if family == "Handicap" and line_value is not None:
            return f"{shown} avec un handicap de {line_value:g}"
        return f"{shown} ({family_title(pick)})" if shown else family_title(pick)

    def confidence_words(value):
        if value >= 70:
            return "très probable"
        if value >= 55:
            return "probable"
        if value >= 45:
            return "match serré, issue incertaine"
        return "peu probable"

    # Le total attendu sert de repère à la ligne de forme récente ; il est
    # recalculé plus bas pour les tuiles, sans effet sur celui-ci.
    model_total = None
    expected_rows = analysis.get("expected_goals") or []
    if expected_rows:
        try:
            model_total = sum(float(row[0]) + float(row[1]) for row in expected_rows) / len(expected_rows)
        except (TypeError, ValueError, IndexError):
            model_total = None
    form_check_html = _recent_form_check(
        analysis.get("historical_context"), model_total,
        (top or {}).get("family"), (top or {}).get("selection"), (top or {}).get("line")
    )

    if top:
        confidence = pct(top)
        bet = plain_bet(top)
        agreed = int(top.get("provider_count", 0) or 0)
        available = int(top.get("provider_total", 0) or 0)
        chances = max(1, min(9, int(round(confidence / 10))))
        reading = (
            "<article class='pl-reading'>"
            "<small>LECTURE EN CLAIR</small>"
            f"<p class='pl-reading-verdict'>Notre lecture : <b>{safe(bet)}</b>.</p>"
            "<div class='pl-reading-facts'>"
            f"<span><b>{chances} chances sur 10</b> · {safe(confidence_words(confidence))} ({confidence:.0f}%)</span>"
            f"<span><b>{agreed} moteur{'s' if agreed > 1 else ''} sur {available}</b> vont dans ce sens</span>"
            f"<span>Le pari « {safe(family_title(top))} · {safe(selection(top.get('selection')))} » se lit : <b>{safe(bet)}</b></span>"
            f"{form_check_html}"
            "</div>"
            "<p class='pl-reading-note'>Une probabilité n’est pas une certitude : même le scénario le plus probable "
            "peut ne pas se produire. Ne misez que ce que vous pouvez perdre.</p>"
            "</article>"
        )
    else:
        reading = (
            "<article class='pl-reading empty'>"
            "<small>LECTURE EN CLAIR</small>"
            "<p class='pl-reading-verdict'>Les moteurs ne s’accordent pas sur ce match.</p>"
            "<p class='pl-reading-note'>Sans choix commun à au moins deux moteurs, il n’y a pas de pronostic fiable "
            "à lire. Les estimations restent consultables plus bas, à titre indicatif. Ne misez pas en espérant une certitude.</p>"
            "</article>"
        )

    glossary = (
        "<details class='pl-glossary'><summary>Comment lire ce pronostic ?</summary><dl>"
        "<dt>Moteur</dt><dd>Un modèle d’intelligence artificielle qui analyse le match. "
        "« 3 moteurs sur 4 » signifie que 3 des 4 modèles disponibles vont dans le même sens.</dd>"
        "<dt>Chances sur 10</dt><dd>Une probabilité ramenée à 10 : « 6 chances sur 10 » correspond à 60 %. "
        "Sur des dizaines de matchs similaires, ce scénario arrive environ 6 fois sur 10, pas à chaque fois.</dd>"
        "<dt>Cote juste</dt><dd>La cote qui correspond exactement à la probabilité estimée, sans marge du bookmaker. "
        "Une cote proposée plus élevée est plus intéressante.</dd>"
        "<dt>Buts attendus</dt><dd>Le nombre de buts que les modèles prévoient en moyenne pour chaque équipe.</dd>"
        "</dl></details>"
    )

    def section(title, body, note="", collapsible=False, open_by_default=False):
        if not body:
            return ""
        if collapsible:
            opened = " open" if open_by_default else ""
            return (f"<details class='pl-section pl-collapsible'{opened}><summary><h4>{safe(title)}</h4>"
                    f"{f'<small>{safe(note)}</small>' if note else ''}</summary>{body}</details>")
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
    radar_html = _strength_radar(analysis, home, away)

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

    def graph_category(pick):
        family = str(pick.get("family") or "").lower()
        if family == "1x2":
            return "1x2"
        if "score exact" in family:
            return "score"
        if "pair" in family or "impair" in family or "parity" in family:
            return "parity"
        if "total" in family or "over" in family or "under" in family or "marquent" in family:
            return "goals"
        return "other"

    supported_graph_candidates = [
        pick for pick in markets if isinstance(pick, dict)
        and int(pick.get("provider_count", 0) or 0) >= 2
    ]
    graph_candidates = sorted(
        supported_graph_candidates or (pick for pick in markets if isinstance(pick, dict)),
        key=lambda pick: (int(pick.get("provider_count", 0) or 0), pct(pick)),
        reverse=True,
    )[:32]
    graph_rows = []
    for pick in graph_candidates:
        try:
            probability = pct(pick)
            agreement = int(pick.get("provider_count", 0) or 0)
            provider_total = max(0, int(pick.get("provider_total", 0) or 0))
            agreement_pct = min(100.0, agreement / provider_total * 100) if provider_total else 0
        except (TypeError, ValueError):
            continue
        label = family_title(pick) + " · " + selection(pick.get("selection"))
        fair = pick.get("fair_odds")
        try:
            fair_label = f"{float(fair):.2f}" if fair is not None else "—"
        except (TypeError, ValueError):
            fair_label = "—"
        graph_rows.append(
            f"<div class='pl-graph-row' data-category='{graph_category(pick)}' "
            f"data-probability='{probability:.1f}' data-agreement='{agreement_pct:.1f}' "
            f"data-agreement-label='{agreement}/{provider_total} moteurs'>"
            f"<div class='pl-graph-label'><span>{safe(label)}</span><b class='pl-graph-value'>{probability:.1f}%</b></div>"
            f"<div class='pl-graph-track' role='img' aria-label='Probabilité estimée {probability:.1f}%'>"
            f"<i style='width:{probability:.1f}%'></i></div>"
            f"<small>Accord {agreement}/{provider_total} · Cote juste {safe(fair_label)}</small></div>"
        )
    advanced_graph_html = (
        "<details class='pl-advanced-chart'><summary>Graphiques avancés · comparer les marchés</summary>"
        "<p>Compare les estimations réelles des moteurs. Le mode accord montre la part des moteurs qui soutiennent chaque choix.</p>"
        "<div class='pl-graph-controls' role='group' aria-label='Filtrer les marchés'>"
        "<button type='button' data-filter='all' aria-pressed='true'>Tous</button>"
        "<button type='button' data-filter='1x2' aria-pressed='false'>1X2</button>"
        "<button type='button' data-filter='goals' aria-pressed='false'>Buts</button>"
        "<button type='button' data-filter='parity' aria-pressed='false'>Pair / impair</button>"
        "<button type='button' data-filter='score' aria-pressed='false'>Score exact</button></div>"
        "<div class='pl-graph-controls pl-graph-modes' role='group' aria-label='Mesure du graphique'>"
        "<button type='button' data-mode='probability' aria-pressed='true'>Probabilité</button>"
        "<button type='button' data-mode='agreement' aria-pressed='false'>Accord des moteurs</button></div>"
        f"<div class='pl-graph-rows'>{''.join(graph_rows) or '<div class=\"pl-empty\">Aucune estimation disponible pour tracer le graphique.</div>'}</div>"
        "</details>"
    )

    def market_table(family, title, limit=12, show_unavailable=False):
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
        if content:
            body = "<div class='pl-picks'>" + content + "</div>"
            note = f"{len(rows)} estimation(s)"
        elif show_unavailable:
            body = "<div class='pl-empty'>Aucune estimation de modèle disponible pour ce marché.</div>"
            note = "Non estimé"
        else:
            return ""
        return section(title, body, note, collapsible=True)

    def quick_market(family, title, limit=3):
        rows = sorted(
            (pick for pick in markets if pick.get("family") == family),
            key=lambda pick: (pick.get("provider_count", 0), pct(pick)), reverse=True,
        )[:limit]
        if not rows:
            body = "<p class='pl-quick-unavailable'>Non estimé par les modèles</p>"
        else:
            body = "".join(
                "<div class='pl-quick-pick'><span>"
                + safe(selection(pick.get("selection")))
                + (f" · {safe(str(pick['line']))}" if pick.get("line") not in (None, "") else "")
                + "</span><b>"
                + f"{pct(pick):.1f}%"
                + "</b><small>Accord "
                + f"{pick.get('provider_count', 0)}/{pick.get('provider_total', 0)}"
                + " · Cote juste "
                + (f"{float(pick['fair_odds']):.2f}" if pick.get("fair_odds") is not None else "—")
                + "</small></div>"
                for pick in rows
            )
        return f"<article class='pl-quick-market'><h4>{safe(title)}</h4>{body}</article>"

    market_layout = "<div class='pl-market-grid'>" + "".join((
        market_table("Total de buts", "Over / Under", 12),
        market_table("Pair / impair", "Pair / impair", 4, show_unavailable=True),
    )) + "</div>"
    extra_markets = "".join((
        market_table("Double chance", "Double chance", 6),
        market_table("Les deux équipes marquent", "Les deux équipes marquent", 4),
        market_table("Handicap", "Handicap", 8),
        market_table("Total équipe domicile", f"Total équipe · {home}", 8),
        market_table("Total équipe extérieur", f"Total équipe · {away}", 8),
        market_table("Score exact", "Score exact", 8, show_unavailable=True),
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
    patterno_research_html = _patterno_research(analysis.get("patterno_context"), home, away)
    historical_graphs_html = _historical_graphs(analysis.get("historical_context"), home, away)
    pitch_oracle_html = _pitch_oracle_detail(analysis.get("pitch_oracle"), home, away)
    explain_widget = ""
    if match_id is not None:
        explain_widget = f"""
        <details class="pl-explain" data-match-id="{safe(str(match_id))}">
          <summary>Comprendre le pronostic · explication Patterno</summary>
          <form class="pl-explain-form">
            <label for="pl-explain-question-{safe(str(match_id))}">Votre question (facultative)</label>
            <textarea id="pl-explain-question-{safe(str(match_id))}" name="question" maxlength="600" rows="2" placeholder="Pourquoi ce score ou cette tendance ?"></textarea>
            <button type="submit">Générer l’explication</button>
          </form>
          <div class="pl-explain-result" aria-live="polite"></div>
        </details>
        <script>(function(){{const box=document.currentScript.previousElementSibling;if(!box||!box.matches('.pl-explain'))return;const form=box.querySelector('form'),button=form.querySelector('button'),result=box.querySelector('.pl-explain-result');form.addEventListener('submit',async event=>{{event.preventDefault();button.disabled=true;result.textContent='Patterno prépare son explication…';try{{const response=await fetch('/api/match/'+encodeURIComponent(box.dataset.matchId)+'/patterno-explain',{{method:'POST',headers:{{'Content-Type':'application/json','Accept':'application/json'}},body:JSON.stringify({{question:form.elements.question.value}})}});const data=await response.json();if(!response.ok)throw new Error(data.error||'Explication indisponible');result.textContent=data.explanation}}catch(error){{result.textContent=error.message||'Explication indisponible'}}finally{{button.disabled=false}}}})}})();</script>
        """

    return f"""
    <section class="match-prediction-layout">
      <style>
        .match-prediction-layout{{margin:20px 0;padding:18px;color:#edf4ff;border:1px solid rgba(144,190,213,.2);border-radius:18px;background:linear-gradient(145deg,#101b2d,#17283b 62%,#102b31);box-shadow:0 16px 40px #0b162533}}
        .pl-head{{display:flex;justify-content:space-between;align-items:center;gap:10px;margin-bottom:14px}}.pl-head small{{color:#6ee7c0;font-size:9px;font-weight:850;letter-spacing:.12em;text-transform:uppercase}}.pl-head h3{{margin:5px 0;color:#fff;font-size:20px}}.pl-head p{{margin:0;color:#a9bdd0;font-size:11px}}.pl-count{{flex:none;padding:7px 9px;border:1px solid #6ee7c055;border-radius:30px;color:#8ff0cd;font-size:10px;font-weight:800}}.pl-provenance-fold{{margin:8px 0;border:1px solid #ffffff18;border-radius:10px;background:#ffffff06}}.pl-provenance-fold>summary{{display:flex;justify-content:space-between;gap:8px;padding:10px 12px;cursor:pointer;color:#c7d5e0;font-size:10px;list-style:none}}.pl-provenance-fold>summary::-webkit-details-marker{{display:none}}.pl-provenance-fold>summary span{{color:#8fa9bd;text-align:right}}.pl-provenance-fold[open]>.pl-provenance{{margin:0 8px 8px}}
        .pl-section{{margin-top:12px;padding:13px;border:1px solid #d2e6f411;border-radius:13px;background:#07101b77;min-width:0}}.pl-section>header{{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:9px}}.pl-section h4{{margin:0;color:#fff;font-size:13px}}.pl-section>header small{{color:#94aabc;font-size:9px}}.pl-collapsible{{padding:0;overflow:hidden}}.pl-collapsible>summary{{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:13px;cursor:pointer;list-style:none}}.pl-collapsible>summary::-webkit-details-marker{{display:none}}.pl-collapsible>summary::after{{content:'＋';color:#79edc6;font-weight:800}}.pl-collapsible[open]>summary::after{{content:'−'}}.pl-collapsible>summary h4{{font-size:12px}}.pl-collapsible>summary small{{color:#94aabc;font-size:9px;white-space:nowrap}}.pl-collapsible[open]>:not(summary){{margin:0 13px 13px}}
        .pl-provenance{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin:12px 0;padding:11px;border:1px solid #ffffff18;border-radius:12px;background:#ffffff08}}.pl-provenance>div{{display:grid;gap:4px;min-width:0}}.pl-provenance b{{color:#82e8c2;font-size:9px;letter-spacing:.08em}}.pl-provenance span{{color:#e5edf4;font-size:10px;overflow-wrap:anywhere}}.pl-provenance small{{color:#9eb1c1;font-size:9px;line-height:1.4;overflow-wrap:anywhere}}
        .pl-model-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}}.pl-model{{min-width:0;padding:10px;border:1px solid #d2e6f411;border-radius:11px;background:#ffffff09}}.pl-model>header{{display:flex;align-items:center;gap:6px}}.pl-model>header i{{width:7px;height:7px;flex:none;border-radius:50%;background:#42dfa9;box-shadow:0 0 8px #42dfa9}}.pl-model.bad>header i{{background:#f5a65c;box-shadow:none}}.pl-model>header b{{min-width:0;color:#f4f7fb;font-size:11px;overflow-wrap:anywhere}}.pl-model>header span{{margin-left:auto;color:#6ee7c0;font-size:8px;font-weight:850}}.pl-model.bad>header span{{color:#ffbe83}}.pl-meta{{display:block;margin:5px 0 7px;color:#91a9bc;font-size:9px;overflow-wrap:anywhere}}.pl-model-picks{{display:grid;gap:4px}}.pl-model-pick{{display:flex;justify-content:space-between;gap:6px;padding:5px 6px;border-radius:7px;background:#0003}}.pl-model-pick span,.pl-model-pick b{{font-size:9px;overflow-wrap:anywhere}}.pl-model-pick span{{color:#b8c9d8}}.pl-model-pick b{{color:#fff;text-align:right}}.pl-model-picks>small{{color:#9eb1c1;font-size:9px}}
        .pl-consensus{{display:grid;gap:4px;margin-top:11px;padding:13px;border:1px solid #6ee7c055;border-radius:12px;background:linear-gradient(110deg,#1c806933,#0d1a29bb)}}.pl-consensus small{{color:#79edc6;font-size:9px;font-weight:900;letter-spacing:.11em}}.pl-consensus>b{{color:#fff;font-size:19px}}.pl-consensus>span{{color:#afc3d2;font-size:10px}}.pl-consensus>em{{color:#f1cf80;font-size:10px;font-style:normal}}.pl-consensus.empty>b{{font-size:13px}}
        .pl-reading{{display:grid;gap:7px;margin-top:11px;padding:14px;border:1px solid #6ee7c077;border-radius:13px;background:linear-gradient(115deg,#15324a,#122236 58%,#123528)}}.pl-reading>small{{color:#79edc6;font-size:9px;font-weight:900;letter-spacing:.12em}}.pl-reading-verdict{{margin:0;color:#fff;font-size:15px;line-height:1.45}}.pl-reading-verdict b{{color:#8cf0ce}}.pl-reading-facts{{display:grid;gap:5px}}.pl-reading-facts span{{color:#b9cad8;font-size:10px;line-height:1.45}}.pl-reading-facts b{{color:#eaf7f1}}.pl-reading-note{{margin:2px 0 0;color:#9eb1c1;font-size:9px;line-height:1.5}}.pl-reading.empty{{background:#ffffff08;border-color:#ffffff18}}.pl-form-check{{padding:7px 9px;border:1px solid #ffffff14;border-radius:8px;background:#ffffff08;color:#b9cad8;font-size:10px;line-height:1.45}}.pl-form-check b{{color:#eaf7f1}}.pl-form-check.warn{{border-color:#f2b45066;background:#f2b45014;color:#f4d9a0}}.pl-form-check.warn b{{color:#ffe0a6}}.pl-form-check.good{{border-color:#6ee7c055;background:#6ee7c011;color:#a9e8cd}}.pl-form-check.good b{{color:#8cf0ce}}
        .pl-glossary{{margin-top:10px;border:1px solid #ffffff18;border-radius:12px;background:#ffffff06}}.pl-glossary>summary{{padding:11px 12px;color:#c7d5e0;font-size:10px;font-weight:750;cursor:pointer;list-style:none}}.pl-glossary>summary::-webkit-details-marker{{display:none}}.pl-glossary>summary::after{{content:'＋';float:right;color:#79edc6}}.pl-glossary[open]>summary::after{{content:'−'}}.pl-glossary dl{{margin:0;padding:0 12px 12px;display:grid;gap:7px}}.pl-glossary dt{{color:#8cf0ce;font-size:10px;font-weight:800}}.pl-glossary dd{{margin:2px 0 0;color:#b9c9d6;font-size:10px;line-height:1.45}}
        .pl-team-scores{{padding:11px;border-radius:10px;background:#ffffff09}}.pl-team-scores>small{{color:#9db6c9;font-size:9px;font-weight:800;letter-spacing:.08em}}.pl-team-scores>div{{display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:8px;margin-top:9px}}.pl-team-scores span{{display:flex;align-items:center;gap:7px;color:#e5edf4;font-size:10px;overflow-wrap:anywhere}}.pl-team-scores span:last-child{{justify-content:flex-end}}.pl-team-scores b{{color:#70e9c4;font-size:21px}}.pl-team-scores i{{color:#8198aa;font-style:normal}}
        .pl-radar-wrap{{width:min(100%,440px);margin:0 auto}}.pl-radar{{display:block;width:100%;height:auto;overflow:visible}}.pl-radar-grid{{fill:none;stroke:#ffffff20;stroke-width:1}}.pl-radar-spoke{{stroke:#ffffff1c;stroke-width:1}}.pl-radar-label{{fill:#c4d1dc;font:9px Arial,sans-serif}}.pl-radar-home{{fill:#ef535033;stroke:#ef5350;stroke-width:2.5}}.pl-radar-away{{fill:#4c9aff33;stroke:#4c9aff;stroke-width:2.5}}.pl-radar-legend{{display:flex;justify-content:center;gap:16px;flex-wrap:wrap;color:#e2eaf1;font-size:10px}}.pl-radar-legend span{{display:inline-flex;align-items:center;gap:6px;max-width:45%;overflow-wrap:anywhere}}.pl-radar-legend i{{width:9px;height:9px;flex:none;border-radius:50%}}.pl-radar-legend i.home{{background:#ef5350}}.pl-radar-legend i.away{{background:#4c9aff}}.pl-radar-scale{{display:block;margin:8px 0;color:#9eb1c1;text-align:center;font-size:9px}}.pl-radar-values{{display:grid;gap:3px;margin:10px auto 0;max-width:380px}}.pl-radar-values>div{{display:grid;grid-template-columns:minmax(0,1fr) 72px 72px;gap:8px;align-items:center;padding:6px 8px;border-radius:7px;background:#ffffff08;font-size:9px}}.pl-radar-values>div>span{{color:#c4d1dc}}.pl-radar-values b{{text-align:right}}.pl-radar-values .home{{color:#ff7777}}.pl-radar-values .away{{color:#78b5ff}}.pl-radar-values-head{{background:#ffffff12!important;font-weight:800}}
        .pl-probabilities{{display:grid;gap:10px}}.pl-prob>div{{display:flex;justify-content:space-between;margin-bottom:4px}}.pl-prob span,.pl-prob b{{font-size:10px}}.pl-prob span{{color:#dce7ef}}.pl-prob b{{color:#fff}}.pl-prob>i{{display:block;height:6px;overflow:hidden;border-radius:8px;background:#ffffff1a}}.pl-prob u{{display:block;height:100%;border-radius:8px;background:linear-gradient(90deg,#37c995,#80ebbd)}}
        .pl-advanced-chart{{margin-top:12px;border:1px solid #6ee7c044;border-radius:13px;background:#07101b66;overflow:hidden}}.pl-advanced-chart>summary{{padding:13px;color:#f4f7fb;font-size:12px;font-weight:850;cursor:pointer;list-style:none}}.pl-advanced-chart>summary::-webkit-details-marker{{display:none}}.pl-advanced-chart>summary::after{{content:'＋';float:right;color:#79edc6;font-size:16px}}.pl-advanced-chart[open]>summary::after{{content:'−'}}.pl-advanced-chart>p{{margin:0 13px 10px;color:#9eb1c1;font-size:10px;line-height:1.45}}.pl-graph-controls{{display:flex;gap:6px;flex-wrap:wrap;padding:0 13px 9px}}.pl-graph-controls button{{min-height:32px;padding:6px 10px;border:1px solid #ffffff1c;border-radius:999px;background:#ffffff08;color:#b9c9d6;font:700 9px Arial,sans-serif;cursor:pointer}}.pl-graph-controls button[aria-pressed='true']{{border-color:#6ee7c077;background:#1e806933;color:#8cf0ce}}.pl-graph-rows{{display:grid;gap:8px;padding:2px 13px 14px}}.pl-graph-row{{padding:8px 9px;border:1px solid #ffffff10;border-radius:9px;background:#ffffff06}}.pl-graph-row[hidden]{{display:none}}.pl-graph-label{{display:flex;justify-content:space-between;align-items:baseline;gap:8px;margin-bottom:5px}}.pl-graph-label span{{min-width:0;color:#e8eff5;font-size:10px;overflow-wrap:anywhere}}.pl-graph-value{{flex:none;color:#79edc6;font-size:10px}}.pl-graph-track{{height:7px;overflow:hidden;border-radius:99px;background:#ffffff16}}.pl-graph-track i{{display:block;height:100%;border-radius:inherit;background:linear-gradient(90deg,#37c995,#80ebbd);transition:width .24s ease}}.pl-graph-row small{{display:block;margin-top:5px;color:#91a8ba;font-size:8px}}
        .pl-market-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}}.pl-market-grid>.pl-section{{margin-top:12px}}.pl-picks{{display:grid;gap:5px}}.pl-pick{{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:8px;border-radius:8px;background:#ffffff09}}.pl-pick>div{{display:grid;gap:3px;min-width:0}}.pl-pick b{{color:#eaf1f7;font-size:9px;overflow-wrap:anywhere}}.pl-pick small{{color:#91a8ba;font-size:8px}}.pl-pick>strong{{color:#75e8c4;font-size:10px;text-align:right;white-space:nowrap}}.pl-pick>strong small{{display:block;margin-top:2px;color:#f0cf83;font-weight:600}}.pl-empty{{padding:10px;color:#9eb1c1;font-size:10px}}.pl-notes{{color:#b9c9d6;font-size:10px;line-height:1.5}}.pl-notes p{{margin:5px 0}}.pl-foot{{margin-top:11px;color:#91a5b7;font-size:9px;line-height:1.5}}
        @media(max-width:640px){{.match-prediction-layout{{margin:13px 0;padding:11px;border-radius:15px}}.pl-head h3{{font-size:17px}}.pl-head p{{font-size:9px}}.pl-count{{font-size:8px;padding:6px 7px}}.pl-model-grid,.pl-market-grid,.pl-provenance{{grid-template-columns:1fr}}.pl-section,.pl-market-grid>.pl-section{{margin-top:9px;padding:11px}}.pl-reading{{padding:12px}}.pl-reading-verdict{{font-size:14px}}}}
        .pl-quick-markets{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:12px}}.pl-quick-title{{grid-column:1/-1;margin:0;color:#dce8f1;font-size:11px}}.pl-quick-market{{min-width:0;padding:12px;border:1px solid #ffffff20;border-radius:13px;background:#ffffff0b}}.pl-quick-market h4{{margin:0 0 9px;color:#dce8f1;font-size:11px}}.pl-quick-pick{{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 8px;padding:7px 0;border-top:1px solid #ffffff12}}.pl-quick-pick span{{color:#f4f7fb;font-size:10px;font-weight:750;overflow-wrap:anywhere}}.pl-quick-pick>b{{color:#78e8c1;font-size:11px}}.pl-quick-pick small{{grid-column:1/-1;color:#9eb1c1;font-size:9px}}.pl-quick-unavailable{{margin:0;color:#abb8c8;font-size:10px}}.pl-explain{{margin-top:12px;border:1px solid #6ee7c044;border-radius:13px;background:#ffffff08;overflow:hidden}}.pl-explain>summary{{padding:12px;color:#dff8ee;font-size:11px;font-weight:800;cursor:pointer}}.pl-explain-form{{display:grid;gap:8px;padding:0 12px 12px}}.pl-explain-form label{{color:#a9bdd0;font-size:10px}}.pl-explain-form textarea{{width:100%;resize:vertical;padding:10px;border:1px solid #ffffff24;border-radius:9px;background:#07101b;color:#edf4ff;font:inherit;font-size:11px}}.pl-explain-form button{{justify-self:start;min-height:36px;padding:8px 12px;border:0;border-radius:9px;background:#37c995;color:#071b16;font-weight:800;cursor:pointer}}.pl-explain-form button:disabled{{opacity:.6;cursor:wait}}.pl-explain-result{{padding:0 12px 12px;color:#c6d6e3;font-size:11px;line-height:1.55;white-space:pre-wrap;overflow-wrap:anywhere}}.pl-deep-dive{{margin-top:12px;border:1px solid #ffffff20;border-radius:13px;background:#ffffff08;overflow:hidden}}.pl-deep-dive>summary{{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px;color:#f4f7fb;font-size:12px;font-weight:800;cursor:pointer;list-style:none}}.pl-deep-dive>summary::-webkit-details-marker{{display:none}}.pl-deep-dive>summary::after{{content:'＋';color:#79edc6;font-size:17px}}.pl-deep-dive[open]>summary::after{{content:'−'}}.pl-deep-dive[open]>:not(summary){{margin-left:12px;margin-right:12px}}@media(max-width:640px){{.pl-quick-markets{{grid-template-columns:1fr}}.pl-deep-dive>summary{{padding:12px}}}}
      </style>
      <header class="pl-head"><div><small>Conseil de prédiction · moteurs</small><h3>Prédictions du match</h3><p>Le verdict des moteurs, expliqué simplement.</p></div>
        <span class="pl-count">{analysis.get('providers_ok', 0)}/{analysis.get('providers_total', 0)} actifs</span></header>
      {reading}
      {consensus}
      {glossary}
      <div class="pl-quick-markets"><h4 class="pl-quick-title">Marchés clés</h4>{quick_market('Pair / impair', 'Pair / impair', 2)}{quick_market('Score exact', 'Score exact', 3)}</div>
      {explain_widget}
      {advanced_graph_html}
      <script>(function(){{const root=document.currentScript.previousElementSibling;if(!root||!root.matches('.pl-advanced-chart'))return;let filter='all',mode='probability';const rows=[...root.querySelectorAll('.pl-graph-row')],filters=root.querySelectorAll('[data-filter]'),modes=root.querySelectorAll('[data-mode]');function render(){{rows.forEach(row=>{{const visible=filter==='all'||row.dataset.category===filter;row.hidden=!visible;if(!visible)return;const value=Number(row.dataset[mode])||0,fill=row.querySelector('.pl-graph-track i'),label=row.querySelector('.pl-graph-value'),track=row.querySelector('.pl-graph-track');fill.style.width=Math.max(0,Math.min(100,value))+'%';label.textContent=mode==='probability'?value.toFixed(1)+'%':row.dataset.agreementLabel+' · '+value.toFixed(0)+'%';track.setAttribute('aria-label',mode==='probability'?'Probabilité estimée '+value.toFixed(1)+'%':'Accord '+row.dataset.agreementLabel)}})}}filters.forEach(button=>button.addEventListener('click',()=>{{filter=button.dataset.filter;filters.forEach(item=>item.setAttribute('aria-pressed',String(item===button)));render()}}));modes.forEach(button=>button.addEventListener('click',()=>{{mode=button.dataset.mode;modes.forEach(item=>item.setAttribute('aria-pressed',String(item===button)));render()}}));render()}})();</script>
      <details class="pl-provenance-fold"><summary>Sources et actualisation <span>{safe(str(source_name))} · {safe(str(feed_time))}</span></summary>{provenance_html}</details>
      <details class="pl-deep-dive"><summary>Analyses détaillées · modèles, radar et marchés</summary>
        {section('Prédictions par modèle', '<div class="pl-model-grid">' + ''.join(provider_html(p) for p in providers) + '</div>', collapsible=True)}
        {section('Parlons des équipes', teams_html, collapsible=True)}
        {historical_graphs_html}
        {patterno_research_html}
        {pitch_oracle_html}
        {section('Force des équipes · style PES', radar_html, 'Échelle commune 0–100 · rouge domicile · bleu extérieur', collapsible=True)}
        {section('Qui va gagner ?', probability_html, f'1 = {home} · N = match nul · 2 = {away}', collapsible=True)}
        <div class="pl-market-grid">{market_table('Total de buts', 'Over / Under', 12)}{market_table('Pair / impair', 'Pair / impair', 4, show_unavailable=True)}</div>
        {extra_markets}
        {section('Sélections jouables', playable_html, f'Cote juste minimale : {analysis.get("minimum_odds", 1.5):.2f}', collapsible=True)}
        {('<section class="pl-notes">' + model_notes + '</section>') if model_notes else ''}
      </details>
      <footer class="pl-foot">Les probabilités sont des estimations statistiques, sans garantie de résultat.</footer>
    </section>
    """
