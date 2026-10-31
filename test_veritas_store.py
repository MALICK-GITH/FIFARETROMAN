"""Tests de la persistance VERITAS et du règlement strict (base SQLite éphémère)."""

import json
import unittest

from flask import Flask

from models import (db, TrackingCoupon, TrackingMatchResult, TrackedPrediction,
                    VeritasAuditLog, VeritasResultSource, VeritasReviewQueue,
                    VeritasSettlement)
from veritas import store, validator
from veritas.collector import extract

KICKOFF_TS = 1793396100


def payload(home_score=None, away_score=None, cps="", periods=None, **extra):
    fs = {}
    if home_score is not None:
        fs["S1"] = home_score
    if away_score is not None:
        fs["S2"] = away_score
    match = {
        "I": 766543294, "O1": "Manchester City", "O2": "Wolverhampton Wanderers",
        "LE": "FC 26. 5x5 Rush. Superleague", "S": KICKOFF_TS,
        "SC": {"FS": fs, "PS": periods or [], "CPS": cps, "I": "", "SLS": "", "TS": 0},
    }
    match.update(extra)
    return match


def finished_observation(home=2, away=1, periods=None):
    return extract(payload(home, away, cps="Jeu terminé", periods=periods, F=True))


class DatabaseCase(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite://"
        self.app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def make_pick(self, **overrides):
        values = {
            "match_id": "766543294", "home": "Manchester City", "away": "Wolverhampton Wanderers",
            "league": "FC 26. 5x5 Rush. Superleague", "market": "1X2", "market_key": "1x2",
            "selection": "Manchester City", "side": "HOME", "probability": 0.55,
            "fair_odds": 1.81, "book_odds": 1.75, "engine": "consensus-v1", "source": "auto",
        }
        values.update(overrides)
        pick = TrackedPrediction(**values)
        db.session.add(pick)
        db.session.commit()
        return pick

    def make_result(self, marker=True, home=2, away=1, **overrides):
        values = {
            "match_id": "766543294", "home": "Manchester City", "away": "Wolverhampton Wanderers",
            "league": "FC 26. 5x5 Rush. Superleague", "kickoff": None,
            "home_score": home, "away_score": away, "finished": True,
            "finish_marker": json.dumps(["F=True"]) if marker else None,
            "last_seen_at": store.utcnow(),
        }
        values.update(overrides)
        result = TrackingMatchResult(**values)
        db.session.add(result)
        db.session.commit()
        return result


class TestReglement(DatabaseCase):
    def test_reglement_gagne(self):
        pick = self.make_pick()
        observation = finished_observation()
        verdict = validator.validate_observation(observation)
        outcome = store.settle_pick_row(db.session, pick, observation, verdict)
        db.session.commit()
        self.assertEqual(outcome["status"], "won")
        self.assertTrue(outcome["created"])
        self.assertEqual(pick.status, "won")
        self.assertEqual((pick.home_score, pick.away_score), (2, 1))
        self.assertEqual(pick.rule_version, "1x2-v1")
        self.assertEqual(pick.settled_by, "veritas-v1")
        self.assertEqual(VeritasSettlement.query.count(), 1)
        self.assertEqual(VeritasAuditLog.query.filter_by(event="pick_settled").count(), 1)

    def test_idempotent(self):
        pick = self.make_pick()
        observation = finished_observation()
        verdict = validator.validate_observation(observation)
        store.settle_pick_row(db.session, pick, observation, verdict)
        db.session.commit()
        again = store.settle_pick_row(db.session, pick, observation, verdict)
        db.session.commit()
        self.assertFalse(again["created"])
        self.assertEqual(VeritasSettlement.query.count(), 1)

    def test_score_final_immuable(self):
        pick = self.make_pick()
        store.settle_pick_row(db.session, pick, finished_observation(2, 1),
                              validator.validate_observation(finished_observation(2, 1)))
        db.session.commit()
        other = finished_observation(0, 3)
        store.settle_pick_row(db.session, pick, other, validator.validate_observation(other))
        db.session.commit()
        self.assertEqual(pick.status, "won")
        self.assertEqual(VeritasSettlement.query.count(), 1)

    def test_score_manquant_est_unverifiable(self):
        pick = self.make_pick()
        observation = extract({
            "I": 766543294, "O1": "Manchester City", "O2": "Wolverhampton Wanderers",
            "LE": "FC 26. 5x5 Rush. Superleague", "S": KICKOFF_TS,
            "SC": {"FS": {"S1": "?", "S2": 1}, "CPS": "Jeu terminé", "PS": []},
        })
        self.assertFalse(observation.scores_ready)
        outcome = store.settle_pick_row(db.session, pick, observation,
                                        validator.validate_observation(observation))
        db.session.commit()
        self.assertEqual(outcome["status"], "unverifiable")
        self.assertEqual(pick.status, "unverifiable")
        self.assertEqual(VeritasSettlement.query.count(), 0)

    def test_marche_inconnu_est_unverifiable(self):
        pick = self.make_pick(market_key="cartons", market="Cartons")
        observation = finished_observation()
        store.settle_pick_row(db.session, pick, observation,
                              validator.validate_observation(observation))
        db.session.commit()
        self.assertEqual(pick.status, "unverifiable")
        self.assertEqual(VeritasSettlement.query.count(), 0)

    def test_unverifiable_audite_une_seule_fois(self):
        pick = self.make_pick()
        observation = extract({
            "I": 766543294, "O1": "Manchester City", "O2": "Wolverhampton Wanderers",
            "LE": "FC 26. 5x5 Rush. Superleague", "S": KICKOFF_TS,
            "SC": {"FS": {"S1": None, "S2": None}, "CPS": "Jeu terminé", "PS": []},
        })
        verdict = validator.validate_observation(observation)
        for _ in range(3):
            store.settle_pick_row(db.session, pick, observation, verdict)
            db.session.commit()
        self.assertEqual(pick.status, "unverifiable")
        self.assertEqual(VeritasAuditLog.query.filter_by(event="pick_unverifiable").count(), 1)

    def test_periodes_incoherentes_partent_en_revue(self):
        pick = self.make_pick()
        observation = finished_observation(4, 0, periods=[{"Key": 1, "Value": {"S1": 1, "S2": 0}}])
        verdict = validator.validate_observation(observation)
        self.assertTrue(verdict.needs_review)
        store.settle_pick_row(db.session, pick, observation, verdict)
        db.session.commit()
        self.assertEqual(pick.status, "review_required")
        self.assertEqual(VeritasReviewQueue.query.filter_by(status="open").count(), 1)
        store.settle_pick_row(db.session, pick, observation, verdict)
        db.session.commit()
        self.assertEqual(VeritasReviewQueue.query.count(), 1)
        self.assertEqual(VeritasAuditLog.query.filter_by(event="pick_review_required").count(), 1)

    def test_handicap_quart(self):
        pick = self.make_pick(market="Handicap", market_key="handicap",
                              selection="Manchester City (-0.25)", side="HOME", line=-0.25)
        observation = finished_observation(1, 1)
        store.settle_pick_row(db.session, pick, observation,
                              validator.validate_observation(observation))
        db.session.commit()
        self.assertEqual(pick.status, "half_lost")
        self.assertEqual(VeritasSettlement.query.first().status, "half_lost")


class TestFluxStrict(DatabaseCase):
    def test_selection_reglee_seulement_sur_preuve_de_fin(self):
        from tracking_service import _settle_saved_rows
        pick = self.make_pick()
        self.make_result(marker=False)
        self.assertEqual(_settle_saved_rows(), 0)
        db.session.commit()
        self.assertEqual(pick.status, "pending")

    def test_selection_reglee_avec_preuve(self):
        from tracking_service import _settle_saved_rows
        pick = self.make_pick()
        self.make_result(marker=True)
        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")

    def test_termine_sans_score_ne_perd_pas(self):
        from tracking_service import _settle_saved_rows
        pick = self.make_pick()
        self.make_result(marker=True, home=None, away=None)
        self.assertEqual(_settle_saved_rows(), 0)
        db.session.commit()
        self.assertEqual(pick.status, "unverifiable")

    def test_final_sans_score_complete_par_le_flux(self):
        from tracking_service import _record_match_results, _settle_saved_rows
        pick = self.make_pick()
        self.make_result(marker=True, home=None, away=None)
        _record_match_results([payload(2, 1, cps="Jeu terminé", F=True)])
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766543294")
        self.assertEqual((stored.home_score, stored.away_score), (2, 1))
        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")

    def test_but_et_preuve_de_fin_dans_le_meme_flux(self):
        from tracking_service import _record_match_results, _settle_saved_rows
        pick = self.make_pick()
        self.make_result(marker=False, home=1, away=0)
        _record_match_results([payload(2, 0, cps="Jeu terminé", F=True)])
        db.session.commit()
        stored = db.session.get(TrackingMatchResult, "766543294")
        self.assertEqual((stored.home_score, stored.away_score), (2, 0))
        self.assertEqual(_settle_saved_rows(), 1)
        db.session.commit()
        self.assertEqual(pick.status, "won")

    def test_coupon_avec_demi_gain_reste_inconnu(self):
        from tracking_service import _settle_saved_rows
        coupon = TrackingCoupon(code="SH-TEST0001", user_id=None, market="Automatique",
                                match_count=2, status="pending")
        db.session.add(coupon)
        db.session.commit()
        self.make_pick(coupon_id=coupon.id, market="Handicap", market_key="handicap",
                       selection="Manchester City (+0.25)", side="HOME", line=0.25)
        self.make_pick(coupon_id=coupon.id, market="Handicap", market_key="handicap",
                       selection="Manchester City (0)", side="HOME", line=0.0)
        self.make_result(marker=True, home=1, away=1)
        _settle_saved_rows()
        db.session.commit()
        self.assertEqual(coupon.status, "unknown")

    def test_coupon_perdu_des_une_selection_perdue(self):
        from tracking_service import _settle_saved_rows
        coupon = TrackingCoupon(code="SH-TEST0002", user_id=None, market="Automatique",
                                match_count=2, status="pending")
        db.session.add(coupon)
        db.session.commit()
        self.make_pick(coupon_id=coupon.id)
        self.make_pick(coupon_id=coupon.id, match_id="766500001")
        self.make_result(marker=True, home=0, away=2)
        _settle_saved_rows()
        db.session.commit()
        self.assertEqual(coupon.status, "lost")


class TestProvenanceEtVerrou(DatabaseCase):
    def test_provenance_dedup(self):
        observation = finished_observation()
        _, created = store.record_provenance(db.session, observation)
        db.session.commit()
        _, again = store.record_provenance(db.session, observation)
        db.session.commit()
        self.assertTrue(created)
        self.assertFalse(again)
        self.assertEqual(VeritasResultSource.query.count(), 1)

    def test_reconstruction_observation(self):
        result = self.make_result(marker=True)
        observation = store.observation_from_result(result)
        self.assertTrue(observation.finished)
        self.assertEqual(observation.finish_evidence, ("F=True",))
        self.assertEqual((observation.home_score, observation.away_score), (2, 1))

    def test_verrou_exclusif(self):
        first = store.acquire_lock(db.session, owner="worker-a")
        self.assertTrue(first)
        self.assertIsNone(store.acquire_lock(db.session, owner="worker-b"))
        self.assertFalse(store.release_lock(db.session, owner="worker-b"))
        self.assertTrue(store.release_lock(db.session, owner=first))
        self.assertTrue(store.acquire_lock(db.session, owner="worker-b"))

    def test_verrou_expire_repris(self):
        owner = store.acquire_lock(db.session, ttl_seconds=-1, owner="worker-a")
        self.assertTrue(owner)
        takeover = store.acquire_lock(db.session, ttl_seconds=60, owner="worker-b")
        self.assertEqual(takeover, "worker-b")

    def test_snapshot_stable(self):
        pick = self.make_pick()
        self.assertEqual(store.snapshot_hash(pick), store.snapshot_hash(pick))
        pick.probability = 0.9
        self.assertNotEqual(store.snapshot_hash(pick), store.snapshot_hash(self.make_pick()))


if __name__ == "__main__":
    unittest.main()
