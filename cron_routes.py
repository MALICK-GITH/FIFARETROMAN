"""
🕐 CRON JOB ENDPOINTS - Suivi automatique des matchs
===================================================

Endpoints HTTP sécurisés pour les tâches planifiées (cron jobs).
Permet le suivi des matchs et la mise à jour des résultats en arrière-plan,
même quand aucun utilisateur n'est connecté.

Services de cron compatibles :
- cron-job.org (gratuit)
- EasyCron
- SetCronJob
- Cron de votre serveur (Linux crontab)
"""

import os
import hmac
import requests
from datetime import datetime
from flask import request, jsonify

from models import (db, TrackingMatchResult, TrackedPrediction, TrackingCoupon,
                    VeritasReviewQueue, VeritasSettlement)
from tracking_service import (sync_tracking, refresh_saved_results,
                              record_external_results, fast_poll_candidates,
                              open_match_ids, open_match_refs)
from match_prediction_consensus import analyze_match
from engine_reconciliation import EngineReconciliationService
from veritas import fc_arena, results_api, starz_results, store as veritas_store
import sega_feed
import sega_tracking

DEFAULT_FEED_URL = (
    "https://starz-relay-dash.lovable.app/api/888/live"
    "?sports=85&count=200&lng=fr&country=96"
)

MATCH_API_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/139.0.0.0 Mobile Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "fr-FR,fr;q=0.9,en-US;q=0.8,en;q=0.7",
    "Cache-Control": "public, max-age=5",
}

# Source de règlement prioritaire. « starz » interroge le bookmaker qui émet le
# coupon avant les bases tierces ; « legacy » rétablit l'ordre précédent sans
# redéploiement. Les sources secondaires ne reçoivent alors que les matchs que
# le bookmaker n'a pas déjà tranchés.
SETTLEMENT_PRIMARY_STARZ = "starz"
SETTLEMENT_PRIMARY_LEGACY = "legacy"
STARZ_SETTLEMENT_BUDGET = 12.0
STARZ_FAST_BUDGET = 5.0


def _settlement_primary():
    value = (os.getenv("SETTLEMENT_PRIMARY", "") or "").strip().casefold()
    return (SETTLEMENT_PRIMARY_LEGACY if value == SETTLEMENT_PRIMARY_LEGACY
            else SETTLEMENT_PRIMARY_STARZ)


def _matches_from_feed(payload):
    """Validate and unwrap the compact 888Starz/relay response envelope."""
    if isinstance(payload, list):
        # Keep compatibility with relays configured to return the Value array directly.
        return [match for match in payload if isinstance(match, dict)]
    if not isinstance(payload, dict) or payload.get("Success") is not True:
        raise ValueError("Le flux 888Starz a renvoyé une réponse invalide.")
    matches = payload.get("Value")
    if not isinstance(matches, list):
        raise ValueError("Le flux 888Starz ne contient pas de liste Value valide.")
    return [match for match in matches if isinstance(match, dict)]


def _fetch_feed_matches():
    """Télécharge le flux 888Starz et renvoie ses matchs validés."""
    url = os.getenv("MATCH_API_URL", DEFAULT_FEED_URL).strip()
    response = requests.get(url, headers=MATCH_API_HEADERS, timeout=30)
    if response.status_code != 200:
        raise ValueError(f"Le flux 888Starz a répondu HTTP {response.status_code}.")
    return _matches_from_feed(response.json())


# Clé secrète pour sécuriser les endpoints cron
CRON_SECRET_KEY = os.getenv("TRACKING_CRON_SECRET", os.getenv("CRON_SECRET_KEY", "")).strip()


def verify_cron_secret():
    """Vérifie que la requête vient d'un cron autorisé"""
    secret = request.headers.get("X-Cron-Secret") or request.args.get("secret")
    if len(CRON_SECRET_KEY) < 32 or any(
        marker in CRON_SECRET_KEY.lower()
        for marker in ("change-this", "replace-me", "your-secret", "placeholder")
    ):
        return False
    return bool(secret and
                hmac.compare_digest(str(secret), CRON_SECRET_KEY))


def register_cron_routes(app):
    """Enregistre tous les endpoints cron"""

    @app.route("/cron/health", methods=["GET"])
    def cron_health():
        """
        Endpoint de santé pour vérifier que le cron fonctionne.
        À appeler toutes les 5-10 minutes.
        
        Exemple: https://votre-site.com/cron/health?secret=VOTRE_SECRET
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        return jsonify({
            "status": "ok",
            "timestamp": datetime.utcnow().isoformat(),
            "message": "Cron endpoint is working"
        })


    @app.route("/cron/sync-matches", methods=["POST", "GET"])
    def cron_sync_matches():
        """
        Synchronise les matchs en cours et génère des prédictions automatiques.
        
        À appeler toutes les 5-10 minutes pendant les heures de matchs.
        
        Exemple: https://votre-site.com/cron/sync-matches?secret=VOTRE_SECRET
        
        Ce cron:
        - Récupère les matchs en cours depuis l'API
        - Enregistre les observations de scores
        - Génère des prédictions automatiques pour les matchs à venir
        - Met à jour le curseur de synchronisation
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            try:
                matches = _fetch_feed_matches()
            except Exception as e:
                return jsonify({
                    "success": False,
                    "error": f"Failed to fetch matches: {str(e)}"
                }), 500
            
            sega_matches, sega_stale, sega_updated_at = [], True, None
            try:
                with app.app_context():
                    if sega_tracking.open_sega_picks():
                        sega_matches, sega_stale, sega_updated_at, _ = sega_feed.fetch_fresh(
                            with_metadata=True)
            except Exception:
                sega_matches, sega_stale, sega_updated_at = [], True, None

            # Synchroniser avec le système de tracking
            with app.app_context():
                owner = veritas_store.acquire_lock(db.session, veritas_store.LOCK_NAME, 240)
                if not owner:
                    return jsonify({"success": True, "skipped": "un autre passage travaille déjà"}), 202
                try:
                    result = sync_tracking(
                        matches=matches,
                        analyzer=analyze_match,
                        analyze_limit=3,  # Analyser 3 matchs par exécution
                        stale=False
                    )
                    if sega_matches and not sega_stale:
                        sega_result = refresh_saved_results(
                            sega_matches, stale=False, observed_at=sega_updated_at,
                            source=sega_feed.SOURCE_NAME)
                        result["settled"] = (int(result.get("settled") or 0)
                                             + int(sega_result.get("settled") or 0))
                finally:
                    veritas_store.release_lock(db.session, veritas_store.LOCK_NAME, owner)
                
                return jsonify({
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "matches_processed": len(matches),
                    "predictions_saved": result.get("saved", 0),
                    "cursor_updated": True,
                    "predictions_settled": result.get("settled", 0),
                    "sega_matches_processed": len(sega_matches) if not sega_stale else 0
                })
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/update-results", methods=["POST", "GET"])
    def cron_update_results():
        """
        Met à jour les résultats des matchs terminés.
        
        À appeler toutes les 2-5 minutes pendant les heures de matchs.
        
        Exemple: https://votre-site.com/cron/update-results?secret=VOTRE_SECRET
        
        Ce cron:
        - Récupère les scores finaux des matchs
        - Complète les résultats avec la base de résultats externe (si configurée)
        - Met à jour les prédictions avec les résultats (won/lost/void)
        - Met à jour le statut des coupons
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            try:
                matches = _fetch_feed_matches()
            except Exception as e:
                return jsonify({
                    "success": False,
                    "error": f"Failed to fetch matches: {str(e)}"
                }), 500

            # Source complémentaire : interrogée avant le verrou, appliquée dedans.
            # Une panne de cette API ne doit jamais interrompre la boucle du flux.
            # Deux lectures, dans cet ordre :
            # - par identifiant, pour les sélections ouvertes, sans fenêtre de date :
            #   c'est le chemin court qui règle une sélection dès que la fin est
            #   sauvegardée, même des heures après le coup d'envoi ;
            # - par fenêtre, comme rattrapage large de tout ce que la liste ne couvre pas.
            external_report = None
            external_error = None
            id_report = None
            arena_report = None
            starz_report = None
            starz_observations = []
            starz_error = None
            starz_refs = []
            arena_refs = []
            open_ids = []
            configured = results_api.configured()
            primary = _settlement_primary()
            with app.app_context():
                open_ids = open_match_ids() if configured else []
                arena_refs = open_match_refs()
            if primary == SETTLEMENT_PRIMARY_STARZ:
                starz_refs = arena_refs
                try:
                    starz_report = starz_results.collect_refs(
                        starz_refs, budget=STARZ_SETTLEMENT_BUDGET)
                except Exception as exc:
                    starz_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                if starz_report is not None:
                    starz_observations = starz_results.observations_from_rows(
                        starz_report.rows, starz_refs)
                resolved = {str(item.match_id) for item in starz_observations}
                # Les sources secondaires ne voient que ce que le bookmaker n'a
                # pas tranché : c'est ce qui les rend « secours » et non second
                # avis sur les mêmes matchs.
                arena_refs = [ref for ref in arena_refs
                              if str(ref.get("match_id")) not in resolved]
                open_ids = [match_id for match_id in open_ids
                            if str(match_id) not in resolved]
            if configured:
                id_report = results_api.collect_by_ids(open_ids)
                try:
                    external_report = results_api.collect()
                except Exception as exc:
                    external_error = str(exc)[:200]
            # FC Arena passe par date + équipe : ses références sont plus
            # larges que les identifiants, d'où la lecture séparée.
            arena_report = fc_arena.collect_refs(arena_refs)
            sega_matches, sega_stale, sega_updated_at = [], True, None
            try:
                with app.app_context():
                    if sega_tracking.open_sega_picks():
                        sega_matches, sega_stale, sega_updated_at, _ = sega_feed.fetch_fresh(
                            with_metadata=True)
            except Exception:
                sega_matches, sega_stale, sega_updated_at = [], True, None

            with app.app_context():
                owner = veritas_store.acquire_lock(db.session, veritas_store.LOCK_NAME, 240)
                if not owner:
                    return jsonify({"success": True, "skipped": "un autre passage règle déjà les sélections"}), 202
                try:
                    imported = 0
                    starz_imported = 0
                    arena_imported = 0
                    results_imported = 0
                    # Le bookmaker passe en premier : sa preuve est posée avant
                    # que quiconque puisse la contredire dans le même passage.
                    if starz_observations:
                        try:
                            with db.session.begin_nested():
                                starz_imported = record_external_results(
                                    starz_observations,
                                    source=starz_results.SOURCE_NAME,
                                    label=starz_results.LABEL)
                            imported += starz_imported
                        except Exception as exc:
                            starz_imported = 0
                            starz_error = (f"import 888Starz: {type(exc).__name__}: "
                                           f"{str(exc)[:200]}")
                    observations = ((id_report.observations if id_report else []) +
                                    (external_report.observations if external_report else []))
                    if observations:
                        try:
                            with db.session.begin_nested():
                                results_imported = record_external_results(observations)
                            imported += results_imported
                            db.session.flush()
                        except Exception as exc:
                            results_imported = 0
                            external_report = None
                            id_report = None
                            external_error = f"import: {type(exc).__name__}: {str(exc)[:200]}"
                    # Seconde source, dans son propre point de reprise : un échec
                    # FC Arena ne doit pas annuler ce que Patterno vient d'apporter.
                    if arena_report and arena_report.observations:
                        try:
                            with db.session.begin_nested():
                                arena_imported = record_external_results(
                                    arena_report.observations,
                                    source=fc_arena.LABEL, label=fc_arena.LABEL)
                            imported += arena_imported
                        except Exception as exc:
                            arena_report = None
                            arena_imported = 0
                            external_error = (f"import FC Arena: {type(exc).__name__}: "
                                              f"{str(exc)[:200]}")
                    # Rafraîchir les résultats sauvegardés
                    result = refresh_saved_results(matches)
                    if sega_matches and not sega_stale:
                        sega_result = refresh_saved_results(
                            sega_matches, stale=False, observed_at=sega_updated_at,
                            source=sega_feed.SOURCE_NAME)
                        result["settled"] = (int(result.get("settled") or 0)
                                             + int(sega_result.get("settled") or 0))
                finally:
                    veritas_store.release_lock(db.session, veritas_store.LOCK_NAME, owner)

                payload = {
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "matches_updated": len(matches),
                    "predictions_settled": result.get("settled", 0),
                    "coupons_updated": result.get("reconciled", 0),
                    "sega_matches_updated": len(sega_matches) if not sega_stale else 0,
                }
                payload["primary_source"] = primary
                payload["settled_by_source"] = {
                    starz_results.SOURCE_NAME: starz_imported,
                    fc_arena.SOURCE_NAME: arena_imported,
                    results_api.SOURCE_NAME: results_imported,
                }
                # Le bloc est toujours présent : « disabled » dit que
                # l'interrupteur a changé d'ordre, pas que la source a échoué.
                payload["starz_results"] = {
                    "status": ("disabled" if primary != SETTLEMENT_PRIMARY_STARZ
                               else "degraded" if (starz_report is None or starz_report.error)
                               else "ok"),
                    "open": len(starz_refs),
                    "attempted": starz_report.attempted if starz_report else 0,
                    "rows": len(starz_report.rows) if starz_report else 0,
                    "proofs": len(starz_observations),
                    "rejected": starz_report.rejected if starz_report else 0,
                    "budget_exceeded": bool(starz_report and starz_report.budget_exceeded),
                    "imported": starz_imported,
                }
                if primary == SETTLEMENT_PRIMARY_STARZ:
                    if starz_error:
                        payload["starz_results"]["error"] = starz_error
                    elif starz_report and starz_report.error:
                        payload["starz_results"]["error"] = starz_report.error
                if arena_refs or arena_report is not None:
                    payload["fc_arena"] = {
                        "status": "degraded" if (arena_report is None or arena_report.error) else "ok",
                        "open": len(arena_refs),
                        "attempted": arena_report.attempted if arena_report else 0,
                        "rows": arena_report.rows if arena_report else 0,
                        "proofs": arena_report.proofs if arena_report else 0,
                        "snapshots_ignored": arena_report.snapshots if arena_report else 0,
                        "rejected": arena_report.rejected if arena_report else 0,
                        "budget_exceeded": bool(arena_report and arena_report.budget_exceeded),
                    }
                    if arena_report and arena_report.error:
                        payload["fc_arena"]["error"] = arena_report.error
                if id_report is not None or external_report is not None:
                    reports = [report for report in (id_report, external_report) if report]
                    degraded = bool(id_report and id_report.error) or external_report is None
                    payload["results_api"] = {
                        "status": "degraded" if degraded else "ok",
                        "rows": sum(report.rows for report in reports),
                        "proofs": sum(report.proofs for report in reports),
                        "snapshots_ignored": sum(report.snapshots for report in reports),
                        "rejected": sum(report.rejected for report in reports),
                        "imported": results_imported,
                        "by_id": {
                            "open": len(open_ids),
                            "attempted": id_report.attempted if id_report else 0,
                            "proofs": id_report.proofs if id_report else 0,
                            "budget_exceeded": bool(id_report and id_report.budget_exceeded),
                        },
                    }
                    if id_report and id_report.error:
                        payload["results_api"]["by_id"]["error"] = id_report.error
                    if external_report is None:
                        payload["results_api"]["window_error"] = external_error
                elif external_error:
                    payload["results_api"] = {"status": "error", "error": external_error}
                else:
                    payload["results_api"] = {"status": "disabled"}
                return jsonify(payload)
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/fast-results", methods=["POST", "GET"])
    def cron_fast_results():
        """
        Capture accélérée autour de la fin des matchs suivis.

        À appeler toutes les minutes. Deux chemins, indépendants :
        - le flux n'est interrogé que si une sélection ouverte ou un match suivi
          approche de sa fin, sinon aucun appel réseau n'est fait vers lui ;
        - la base de résultats externe est questionnée par identifiant pour les
          sélections encore ouvertes : c'est elle qui règle sans attendre que le
          flux affiche la fin.
        L'heure ne choisit que la cadence : le score et la fin restent prouvés.

        Exemple: https://votre-site.com/cron/fast-results?secret=VOTRE_SECRET
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401

        try:
            with app.app_context():
                candidates = fast_poll_candidates()
                open_ids = open_match_ids() if results_api.configured() else []
                arena_refs = open_match_refs()
                sega_wanted = bool(sega_tracking.open_sega_picks())
            if not candidates and not open_ids and not arena_refs and not sega_wanted:
                return jsonify({
                    "success": True,
                    "accelerated": False,
                    "timestamp": datetime.utcnow().isoformat(),
                    "reason": "aucune sélection ouverte à prouver",
                })

            matches = []
            feed_error = None
            primary = _settlement_primary()
            starz_report = None
            starz_observations = []
            starz_error = None
            starz_refs = []
            if primary == SETTLEMENT_PRIMARY_STARZ:
                starz_refs = arena_refs
                try:
                    starz_report = starz_results.collect_refs(
                        starz_refs, budget=STARZ_FAST_BUDGET)
                except Exception as exc:
                    starz_error = f"{type(exc).__name__}: {str(exc)[:200]}"
                if starz_report is not None:
                    starz_observations = starz_results.observations_from_rows(
                        starz_report.rows, starz_refs)
                resolved = {str(item.match_id) for item in starz_observations}
                arena_refs = [ref for ref in arena_refs
                              if str(ref.get("match_id")) not in resolved]
                open_ids = [match_id for match_id in open_ids
                            if str(match_id) not in resolved]
            if candidates:
                try:
                    matches = _fetch_feed_matches()
                except Exception as e:
                    # Le flux en panne n'annule pas la preuve externe : le chemin
                    # par identifiant reste applicable dans ce passage.
                    feed_error = str(e)[:200]
            sega_matches, sega_stale, sega_updated_at = [], True, None
            if sega_wanted:
                try:
                    sega_matches, sega_stale, sega_updated_at, _ = sega_feed.fetch_fresh(
                        with_metadata=True)
                except Exception:
                    sega_matches, sega_stale, sega_updated_at = [], True, None

            id_report = results_api.collect_by_ids(open_ids) if open_ids else None
            # Budget court : la capture accélérée tourne chaque minute, une API
            # lente doit rendre la main avant de retarder le passage suivant.
            arena_report = fc_arena.collect_refs(arena_refs, budget=5.0)

            with app.app_context():
                owner = veritas_store.acquire_lock(db.session, veritas_store.LOCK_NAME, 240)
                if not owner:
                    return jsonify({
                        "success": True,
                        "accelerated": True,
                        "skipped": "un autre passage travaille déjà",
                    }), 202
                imported = 0
                starz_imported = 0
                arena_imported = 0
                results_imported = 0
                try:
                    if starz_observations:
                        try:
                            with db.session.begin_nested():
                                starz_imported = record_external_results(
                                    starz_observations,
                                    source=starz_results.SOURCE_NAME,
                                    label=starz_results.LABEL)
                            imported += starz_imported
                        except Exception as exc:
                            starz_imported = 0
                            starz_error = (f"import 888Starz: {type(exc).__name__}: "
                                           f"{str(exc)[:200]}")
                    if id_report and id_report.observations:
                        with db.session.begin_nested():
                            results_imported = record_external_results(id_report.observations)
                        imported += results_imported
                        db.session.flush()
                    if arena_report and arena_report.observations:
                        try:
                            with db.session.begin_nested():
                                arena_imported = record_external_results(
                                    arena_report.observations,
                                    source=fc_arena.LABEL, label=fc_arena.LABEL)
                            imported += arena_imported
                        except Exception as exc:
                            arena_report = None
                            arena_imported = 0
                            feed_error = feed_error or (f"import FC Arena: {type(exc).__name__}: "
                                                        f"{str(exc)[:120]}")
                    # Règle toujours à la fin : la preuve externe ne vaut que si
                    # elle déclenche le règlement, donc la notification.
                    result = refresh_saved_results(matches)
                    if sega_matches and not sega_stale:
                        sega_result = refresh_saved_results(
                            sega_matches, stale=False, observed_at=sega_updated_at,
                            source=sega_feed.SOURCE_NAME)
                        result["settled"] = (int(result.get("settled") or 0)
                                             + int(sega_result.get("settled") or 0))
                finally:
                    veritas_store.release_lock(db.session, veritas_store.LOCK_NAME, owner)

            app.logger.info(
                "Capture accélérée : %d match(s) suivi(s), %d requête(s) par identifiant, "
                "%d référence(s) FC Arena, %d ligne(s) de résultat mise(s) à jour, "
                "%d sélection(s) réglée(s)",
                len(candidates), id_report.attempted if id_report else 0,
                arena_report.attempted if arena_report else 0, imported,
                result.get("settled", 0))
            payload = {
                "success": True,
                "accelerated": True,
                "timestamp": datetime.utcnow().isoformat(),
                "candidates": len(candidates),
                "matches_updated": len(matches),
                "predictions_settled": result.get("settled", 0),
                "coupons_updated": result.get("reconciled", 0),
                "sega_matches_updated": len(sega_matches) if not sega_stale else 0,
                "external_rows": imported,
                "primary_source": primary,
                "settled_by_source": {
                    starz_results.SOURCE_NAME: starz_imported,
                    fc_arena.SOURCE_NAME: arena_imported,
                    results_api.SOURCE_NAME: results_imported,
                },
                "starz_results": {
                    "status": ("disabled" if primary != SETTLEMENT_PRIMARY_STARZ
                               else "degraded" if (starz_report is None or starz_report.error)
                               else "ok"),
                    "open": len(starz_refs),
                    "attempted": starz_report.attempted if starz_report else 0,
                    "rows": len(starz_report.rows) if starz_report else 0,
                    "proofs": len(starz_observations),
                    "rejected": starz_report.rejected if starz_report else 0,
                    "budget_exceeded": bool(starz_report and starz_report.budget_exceeded),
                    "imported": starz_imported,
                },
                "by_id": {
                    "open": len(open_ids),
                    "attempted": id_report.attempted if id_report else 0,
                    "proofs": id_report.proofs if id_report else 0,
                    "budget_exceeded": bool(id_report and id_report.budget_exceeded),
                },
                "fc_arena": {
                    "status": "degraded" if (arena_report is None or arena_report.error) else "ok",
                    "open": len(arena_refs),
                    "attempted": arena_report.attempted if arena_report else 0,
                    "proofs": arena_report.proofs if arena_report else 0,
                    "snapshots_ignored": arena_report.snapshots if arena_report else 0,
                    "budget_exceeded": bool(arena_report and arena_report.budget_exceeded),
                },
            }
            if arena_report and arena_report.error:
                payload["fc_arena"]["error"] = arena_report.error
            if id_report and id_report.error:
                payload["by_id"]["error"] = id_report.error
            if starz_error:
                payload["starz_results"]["error"] = starz_error
            elif starz_report and starz_report.error:
                payload["starz_results"]["error"] = starz_report.error
            if feed_error:
                payload["feed_error"] = feed_error
            return payload

        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/settle-pending", methods=["POST", "GET"])
    def cron_settle_pending():
        """
        Finalise les prédictions en attente (pour les matchs terminés).
        
        À appeler toutes les 10-15 minutes.
        
        Exemple: https://votre-site.com/cron/settle-pending?secret=VOTRE_SECRET
        
        Ce cron:
        - Règle les sélections dont le match a une preuve explicite de fin
        - Clôt en "non vérifiable" celles dont le match a quitté le flux depuis
          20 min sans preuve (aucun gain ni perte n'est décidé)
        - Met à jour les coupons en conséquence
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            with app.app_context():
                from tracking_service import (_settle_saved_rows, notify_match_results,
                                              notify_settled_coupons)

                owner = veritas_store.acquire_lock(db.session, veritas_store.LOCK_NAME, 240)
                if not owner:
                    return jsonify({"success": True, "skipped": "un autre passage règle déjà les sélections"}), 202
                pending_pushes = []
                match_pushes = []
                try:
                    settled = _settle_saved_rows(pending_pushes, match_pushes)
                    db.session.commit()
                finally:
                    veritas_store.release_lock(db.session, veritas_store.LOCK_NAME, owner)
                notify_settled_coupons(pending_pushes)
                notify_match_results(match_pushes)

                return jsonify({
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "predictions_settled": settled
                })
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/collect-matches", methods=["POST", "GET"])
    def cron_collect_matches():
        """
        Collecte automatiquement les matchs depuis l'API.
        
        À appeler toutes les 15-30 minutes.
        
        Exemple: https://votre-site.com/cron/collect-matches?secret=VOTRE_SECRET
        
        Ce cron:
        - Récupère les matchs depuis l'API externe
        - Les enregistre dans la base de données
        - Met à jour les logs de collecte
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            from match_collector import MatchCollector
            
            with app.app_context():
                collector = MatchCollector(source_type="api")
                result = collector.collect_matches()
                
                return jsonify({
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "matches_collected": result.get("matches_count", 0),
                    "new_matches": result.get("new_matches", 0),
                    "updated_matches": result.get("updated_matches", 0)
                })
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/cleanup", methods=["POST", "GET"])
    def cron_cleanup():
        """Inventaire des données anciennes — aucune suppression n'est faite.

        La purge automatique a été arrêtée : les résultats sont la preuve des
        règlements passés et ne doivent jamais disparaître. L'endpoint reste
        disponible pour mesurer ce qui serait concerné.
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401

        try:
            from datetime import timedelta

            with app.app_context():
                cutoff_date = datetime.utcnow() - timedelta(days=30)
                cutoff_unknown = datetime.utcnow() - timedelta(days=7)
                old_results = TrackingMatchResult.query.filter(
                    TrackingMatchResult.last_seen_at < cutoff_date).count()
                stale_unknown = TrackedPrediction.query.filter(
                    TrackedPrediction.status == "unknown",
                    TrackedPrediction.settled_at < cutoff_unknown).count()
                open_reviews = VeritasReviewQueue.query.filter_by(status="open").count()
                return jsonify({
                    "success": True,
                    "purge_enabled": False,
                    "timestamp": datetime.utcnow().isoformat(),
                    "would_keep": {"results_older_than_30_days": old_results,
                                   "unknown_predictions_older_than_7_days": stale_unknown},
                    "open_reviews": open_reviews,
                    "message": "Conservation totale : aucune ligne n'est supprimée."
                })

        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/reconcile-engines", methods=["POST", "GET"])
    def cron_reconcile_engines():
        """
        Réconcilie automatiquement les prédictions des moteurs d'IA.
        
        À appeler toutes les 10-15 minutes.
        
        Exemple: https://votre-site.com/cron/reconcile-engines?secret=VOTRE_SECRET
        
        Ce cron:
        - Réconcilie les prédictions pending avec les résultats de matchs terminés
        - Met à jour le leaderboard des moteurs
        - Crée des duels entre moteurs
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            with app.app_context():
                reconciliation_service = EngineReconciliationService(db)
                stats = reconciliation_service.auto_reconcile_finished_matches(hours_back=24)
                
                return jsonify({
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "matches_checked": stats.get("matches_checked", 0),
                    "matches_reconciled": stats.get("matches_reconciled", 0),
                    "picks_reconciled": stats.get("picks_reconciled", 0),
                    "duels_created": stats.get("duels_created", 0)
                })
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    @app.route("/cron/stats", methods=["GET"])
    def cron_stats():
        """
        Retourne des statistiques sur le système de tracking.
        
        À appeler une fois par heure pour monitoring.
        
        Exemple: https://votre-site.com/cron/stats?secret=VOTRE_SECRET
        """
        if not verify_cron_secret():
            return jsonify({"error": "Unauthorized"}), 401
        
        try:
            with app.app_context():
                statuses = ("pending", "won", "lost", "void", "unknown", "half_won",
                            "half_lost", "unverifiable", "review_required")
                counts = {status: TrackedPrediction.query.filter_by(status=status).count()
                          for status in statuses}
                active_coupons = TrackingCoupon.query.filter_by(status="pending").count()

                return jsonify({
                    "success": True,
                    "timestamp": datetime.utcnow().isoformat(),
                    "predictions": {**counts, "total": sum(counts.values())},
                    "coupons": {"active": active_coupons},
                    "veritas": {
                        "settlements": VeritasSettlement.query.count(),
                        "open_reviews": VeritasReviewQueue.query.filter_by(status="open").count()
                    }
                })
                
        except Exception as e:
            return jsonify({
                "success": False,
                "error": str(e),
                "timestamp": datetime.utcnow().isoformat()
            }), 500


    print("✅ Cron routes registered:")
    print("  - /cron/health (vérification santé)")
    print("  - /cron/sync-matches (synchronisation matchs)")
    print("  - /cron/update-results (mise à jour résultats)")
    print("  - /cron/fast-results (capture accélérée des fins de matchs suivis)")
    print("  - /cron/settle-pending (finalisation prédictions)")
    print("  - /cron/collect-matches (collecte matchs)")
    print("  - /cron/cleanup (nettoyage)")
    print("  - /cron/reconcile-engines (réconciliation moteurs IA)")
    print("  - /cron/stats (statistiques)")
    print(f"\n⚠️  IMPORTANT: Définissez CRON_SECRET_KEY dans .env")
