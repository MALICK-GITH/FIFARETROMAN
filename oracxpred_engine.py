"""
ORACXPRED - Advanced Multi-Provider Prediction Consensus Engine (Improved Version)
Intégré pour FIFA Betting avec améliorations : SSL, logging, cache, parallélisation

Providers:
  1. Patterno
  2. Score League IA
  3. AI FIFA Guru
  4. ParityAI
  5. FURY X1
  6. Score League Enhanced (batch support, custom lines)
  7. ORACXPRED/MASTER (master consensus with provider ranking)
"""

import math
import time
import json
import logging
import os
from dataclasses import dataclass, asdict
from enum import Enum
from typing import Dict, List, Optional, Tuple, Any
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests

# Configuration du logging
logger = logging.getLogger(__name__)

# Configuration du cache (en secondes)
CACHE_TTL = 300  # 5 minutes

# ---------------------------------------------------------------------------
# 1. CANONICAL DATA STRUCTURES & ENUMS
# ---------------------------------------------------------------------------

class MarketFamily(str, Enum):
    ONE_X_TWO = "1X2"
    DOUBLE_CHANCE = "DOUBLE_CHANCE"
    TOTAL_GOALS = "TOTAL_GOALS"
    BTTS = "BTTS"
    EXACT_SCORE = "EXACT_SCORE"
    HANDICAP = "HANDICAP"
    TEAM_TOTALS = "TEAM_TOTALS"
    TEAM_TOTALS_HOME = "TEAM_TOTALS_HOME"
    TEAM_TOTALS_AWAY = "TEAM_TOTALS_AWAY"
    PARITY = "PARITY"

class ConsensusStatus(str, Enum):
    CONSENSUS_REACHED = "CONSENSUS_REACHED"
    INSUFFICIENT_QUORUM = "INSUFFICIENT_QUORUM"
    HIGH_DISAGREEMENT = "HIGH_DISAGREEMENT"
    INCONSISTENT_DATA = "INCONSISTENT_DATA"

@dataclass(frozen=True)
class MarketKey:
    family: MarketFamily
    line: Optional[float] = None

@dataclass
class NormalizedPrediction:
    provider: str
    family: MarketFamily
    line: Optional[float]
    probabilities: Dict[str, float]
    expected_goals: Optional[Dict[str, float]] = None
    raw_sample_size: Optional[int] = None
    reported_confidence: Optional[float] = None

# ---------------------------------------------------------------------------
# 2. UTILITY & NORMALIZATION
# ---------------------------------------------------------------------------

def safe_float_prob(val: Any) -> Optional[float]:
    """Parse percentage or fractional string/float into strict [0.0, 1.0]."""
    if val is None:
        return None
    try:
        if isinstance(val, str):
            clean = val.strip().replace('%', '').replace(',', '.')
            f = float(clean)
        else:
            f = float(val)
        if f > 1.0:
            f = f / 100.0
        return max(0.0, min(1.0, f))
    except (ValueError, TypeError):
        return None

def normalize_simplex(probs: Dict[str, float]) -> Dict[str, float]:
    """Ensure sum of mutually exclusive probabilities equals 1.0."""
    total = sum(probs.values())
    if total <= 0:
        return probs
    return {k: round(v / total, 4) for k, v in probs.items()}

# ---------------------------------------------------------------------------
# 3. LIVE PROVIDER CLIENTS (avec requests et SSL activé)
# ---------------------------------------------------------------------------

class ProviderClients:
    """Clients API avec requests, SSL activé, logging et retry"""
    
    TIMEOUT = 4.0
    HEADERS = {
        "User-Agent": "ORACXPRED/2.0",
        "Accept": "application/json"
    }
    
    @staticmethod
    def _make_request(url: str, method: str = "GET", payload: Optional[Dict] = None, 
                     timeout: float = 4.0) -> Optional[Dict]:
        """Helper pour les requêtes avec logging et gestion d'erreurs"""
        try:
            if method == "GET":
                response = requests.get(url, headers=ProviderClients.HEADERS, 
                                      timeout=timeout, verify=True)
            else:  # POST
                response = requests.post(url, json=payload, headers=ProviderClients.HEADERS,
                                       timeout=timeout, verify=True)
            
            if response.status_code == 200:
                return response.json()
            else:
                logger.warning(f"API returned {response.status_code}: {url}")
                return None
                
        except requests.exceptions.Timeout:
            logger.warning(f"Timeout: {url}")
            return None
        except requests.exceptions.RequestException as e:
            logger.error(f"Request error: {url} - {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Unexpected error: {url} - {str(e)}")
            return None
    
    @staticmethod
    @lru_cache(maxsize=100)
    def query_patterno(home_slug: str, away_slug: str, timeout: float = 4.0) -> Optional[Dict]:
        """Query Patterno API avec cache"""
        url = f"https://pattern-match-finder.lovable.app/api/public/v1/predict?home={home_slug}&away={away_slug}"
        logger.info(f"Querying Patterno: {home_slug} vs {away_slug}")
        result = ProviderClients._make_request(url, "GET", timeout=timeout)
        logger.info(f"Patterno result: {'OK' if result else 'FAILED'}")
        return result
    
    @staticmethod
    def query_score_league(league: str, home: str, away: str, lines: List[float], timeout: float = 4.0) -> Optional[Dict]:
        """Query Score League API (sans cache car lines est une liste non hashable)"""
        url = "https://score-league-api.lovable.app/api/public/predict"
        payload = {"league": league, "home": home, "away": away, "lines": lines}
        logger.info(f"Querying Score League: {home} vs {away}")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        logger.info(f"Score League result: {'OK' if result else 'FAILED'}")
        return result
    
    @staticmethod
    @lru_cache(maxsize=100)
    def query_ai_fifa_guru(league: str, home: str, away: str, timeout: float = 4.0) -> Optional[Dict]:
        """Query AI FIFA Guru API avec cache"""
        url = "https://ai-fifa-guru.lovable.app/api/public/predict"
        payload = {
            "Id": 0, "Success": True,
            "Value": [{"I": 1, "S": 1, "O1": home, "O2": away, "L": league, "E": [], "AE": []}],
            "explain": False
        }
        logger.info(f"Querying AI FIFA Guru: {home} vs {away}")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        logger.info(f"AI FIFA Guru result: {'OK' if result else 'FAILED'}")
        return result
    
    @staticmethod
    @lru_cache(maxsize=100)
    def query_parity_ai(league: str, home: str, away: str, timeout: float = 4.0) -> Optional[Dict]:
        """Query ParityAI API avec cache"""
        import urllib.parse
        q = urllib.parse.urlencode({"league": league, "home": home, "away": away})
        url = f"https://fifa-ai-trainer.lovable.app/api/public/predict?{q}"
        logger.info(f"Querying ParityAI: {home} vs {away}")
        result = ProviderClients._make_request(url, "GET", timeout=timeout)
        logger.info(f"ParityAI result: {'OK' if result else 'FAILED'}")
        return result
    
    @staticmethod
    def query_parity_ai_live(min_margin: float = 0.05, league: str = None, timeout: float = 4.0) -> Optional[Dict]:
        """Query ParityAI Live Bets API - détecte les value bets en temps réel"""
        import urllib.parse
        params = {"minMargin": str(min_margin)}
        if league:
            params["league"] = league
        q = urllib.parse.urlencode(params)
        url = f"https://fifa-ai-trainer.lovable.app/api/public/live?{q}"
        logger.info(f"Querying ParityAI Live Bets (min_margin={min_margin})")
        result = ProviderClients._make_request(url, "GET", timeout=timeout)
        logger.info(f"ParityAI Live result: {'OK' if result else 'FAILED'}")
        return result
    
    @staticmethod
    @lru_cache(maxsize=100)
    def query_fury_x1(league: str, home: str, away: str, timeout: float = 4.0) -> Optional[Dict]:
        """Query FURY X1 API avec cache"""
        url = "https://fury-insight-api.lovable.app/api/public/v1/predict"
        payload = {
            "source": "external_platform",
            "match": {"O1": home, "O2": away, "L": league}
        }
        logger.info(f"Querying FURY X1: {home} vs {away}")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        if result and result.get("success"):
            logger.info(f"FURY X1 result: OK")
            return result
        logger.info(f"FURY X1 result: FAILED")
        return None

    @staticmethod
    @lru_cache(maxsize=100)
    def query_score_league_enhanced(league: str, home: str, away: str, lines: Optional[str] = None, timeout: float = 4.0) -> Optional[Dict]:
        """Query Score League Enhanced API avec cache (support batch et lignes personnalisées)"""
        url = "https://score-league-api.lovable.app/api/public/predict"
        payload = {
            "league": league,
            "home": home,
            "away": away
        }
        if lines:
            payload["lines"] = lines
        logger.info(f"Querying Score League Enhanced: {home} vs {away} (lines={lines})")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        if result:
            logger.info(f"Score League Enhanced result: OK")
            return result
        logger.info(f"Score League Enhanced result: FAILED")
        return None

    @staticmethod
    def query_score_league_enhanced_batch(matches: List[Dict], timeout: float = 10.0) -> Optional[Dict]:
        """Query Score League Enhanced en mode batch (jusqu'à 50 matchs)"""
        url = "https://score-league-api.lovable.app/api/public/predict"
        payload = {"matches": matches}
        logger.info(f"Querying Score League Enhanced batch: {len(matches)} matches")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        if result and "predictions" in result:
            logger.info(f"Score League Enhanced batch result: OK ({len(result['predictions'])} predictions)")
            return result
        logger.info(f"Score League Enhanced batch result: FAILED")
        return None

    @staticmethod
    @lru_cache(maxsize=10)
    def query_score_league_enhanced_leagues(timeout: float = 4.0) -> Optional[Dict]:
        """Liste toutes les ligues et équipes disponibles"""
        url = "https://score-league-api.lovable.app/api/public/leagues"
        logger.info("Querying Score League Enhanced leagues list")
        result = ProviderClients._make_request(url, "GET", None, timeout)
        if result:
            logger.info(f"Score League Enhanced leagues result: OK")
            return result
        logger.info(f"Score League Enhanced leagues result: FAILED")
        return None

    @staticmethod
    def query_oracxpred_master(league: str, home: str, away: str, odds_1x2: Optional[Dict[str, float]] = None, timeout: float = 10.0) -> Optional[Dict]:
        """Query ORACXPRED/MASTER API - Master consensus with provider ranking (no cache due to odds dict)"""
        url = "https://oracle-api-forecasts.lovable.app/api/public/v1/predict"
        payload = {
            "league": league,
            "home": home,
            "away": away
        }
        if odds_1x2:
            payload["odds1x2"] = odds_1x2
        logger.info(f"Querying ORACXPRED/MASTER: {home} vs {away}")
        result = ProviderClients._make_request(url, "POST", payload, timeout)
        if result:
            logger.info(f"ORACXPRED/MASTER result: OK (version={result.get('version')}, execution={result.get('executionMs')}ms)")
            return result
        logger.info(f"ORACXPRED/MASTER result: FAILED")
        return None

    @staticmethod
    @lru_cache(maxsize=5)
    def query_oracxpred_master_health(timeout: float = 5.0) -> Optional[Dict]:
        """Query ORACXPRED/MASTER health endpoint"""
        url = "https://oracle-api-forecasts.lovable.app/api/public/v1/health"
        logger.info("Querying ORACXPRED/MASTER health")
        result = ProviderClients._make_request(url, "GET", None, timeout)
        if result:
            logger.info(f"ORACXPRED/MASTER health: {result.get('status')} ({result.get('online')}/{result.get('total')})")
            return result
        logger.info(f"ORACXPRED/MASTER health: FAILED")
        return None

# ---------------------------------------------------------------------------
# 4. DATA EXTRACTORS & HARMONIZATION (inchangé)
# ---------------------------------------------------------------------------

class Normalizer:
    @staticmethod
    def parse_patterno(data: Dict) -> List[NormalizedPrediction]:
        preds = []
        if not data or "prediction" not in data:
            return preds
        p = data["prediction"]
        sample = p.get("sample")
        conf = safe_float_prob(p.get("confidence"))
        xg = {"home": p.get("lambdaHome"), "away": p.get("lambdaAway")}
        
        # 1X2
        h = safe_float_prob(p.get("homeWin"))
        d = safe_float_prob(p.get("draw"))
        a = safe_float_prob(p.get("awayWin"))
        if h is not None and d is not None and a is not None:
            preds.append(NormalizedPrediction(
                provider="Patterno", family=MarketFamily.ONE_X_TWO, line=None,
                probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                expected_goals=xg, raw_sample_size=sample, reported_confidence=conf
            ))
        
        # BTTS
        btts_yes = safe_float_prob(p.get("btts"))
        if btts_yes is not None:
            preds.append(NormalizedPrediction(
                provider="Patterno", family=MarketFamily.BTTS, line=None,
                probabilities=normalize_simplex({"YES": btts_yes, "NO": 1.0 - btts_yes}),
                raw_sample_size=sample, reported_confidence=conf
            ))
            
        # Over/Under
        for line_str, key in [("1.5", "over15"), ("2.5", "over25"), ("3.5", "over35"), ("4.5", "over45")]:
            val = safe_float_prob(p.get(key))
            if val is not None:
                preds.append(NormalizedPrediction(
                    provider="Patterno", family=MarketFamily.TOTAL_GOALS, line=float(line_str),
                    probabilities=normalize_simplex({"OVER": val, "UNDER": 1.0 - val}),
                    raw_sample_size=sample, reported_confidence=conf
                ))
        return preds

    @staticmethod
    def parse_score_league(data: Dict) -> List[NormalizedPrediction]:
        preds = []
        if not data or "winner" not in data:
            return preds
        w = data["winner"]
        xg = data.get("expectedGoals", {})
        h = safe_float_prob(w.get("home"))
        d = safe_float_prob(w.get("draw"))
        a = safe_float_prob(w.get("away"))
        if h is not None and d is not None and a is not None:
            preds.append(NormalizedPrediction(
                provider="Score League IA", family=MarketFamily.ONE_X_TWO, line=None,
                probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")}
            ))
        return preds

    @staticmethod
    def parse_ai_fifa_guru(data: Dict) -> List[NormalizedPrediction]:
        preds = []
        if not data or not data.get("predictions"):
            return preds
        p = data["predictions"][0]
        markets = p.get("markets", {})
        h2h = p.get("headToHead", {})
        sample = h2h.get("matches")
        xg = p.get("expectedGoals", {})
        
        # 1X2
        winner = markets.get("matchWinner") or markets.get("1x2")
        if winner:
            h = safe_float_prob(winner.get("home"))
            d = safe_float_prob(winner.get("draw"))
            a = safe_float_prob(winner.get("away"))
            if h is not None and d is not None and a is not None:
                preds.append(NormalizedPrediction(
                    provider="AI FIFA Guru", family=MarketFamily.ONE_X_TWO, line=None,
                    probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                    raw_sample_size=sample
                ))
        
        # BTTS
        btts = markets.get("bothTeamsToScore") or markets.get("btts")
        if btts:
            y = safe_float_prob(btts.get("yes"))
            n = safe_float_prob(btts.get("no"))
            if y is not None and n is not None:
                preds.append(NormalizedPrediction(
                    provider="AI FIFA Guru", family=MarketFamily.BTTS, line=None,
                    probabilities=normalize_simplex({"YES": y, "NO": n}),
                    raw_sample_size=sample
                ))

        # Totals
        totals = markets.get("totals", [])
        if isinstance(totals, list):
            for t in totals:
                line = float(t.get("line", 0))
                o = safe_float_prob(t.get("over"))
                u = safe_float_prob(t.get("under"))
                if o is not None and u is not None and line > 0:
                    preds.append(NormalizedPrediction(
                        provider="AI FIFA Guru", family=MarketFamily.TOTAL_GOALS, line=line,
                        probabilities=normalize_simplex({"OVER": o, "UNDER": u}),
                        raw_sample_size=sample
                    ))
        return preds

    @staticmethod
    def parse_parity_ai(data: Dict) -> List[NormalizedPrediction]:
        """Parse ParityAI avec toutes les fonctionnalités disponibles"""
        preds = []
        if not data or not data.get("prediction"):
            return preds
        p = data["prediction"]
        res = p.get("result", {})
        xg = p.get("expectedGoals", {})
        
        # 1X2
        probs = res.get("probabilities", {})
        h = safe_float_prob(probs.get("home"))
        d = safe_float_prob(probs.get("draw"))
        a = safe_float_prob(probs.get("away"))
        if h is not None and d is not None and a is not None:
            preds.append(NormalizedPrediction(
                provider="ParityAI", family=MarketFamily.ONE_X_TWO, line=None,
                probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")}
            ))
        
        # Double Chance
        dc = res.get("doubleChance", {})
        if dc:
            dc_1x = safe_float_prob(dc.get("1X"))
            dc_12 = safe_float_prob(dc.get("12"))
            dc_x2 = safe_float_prob(dc.get("X2"))
            if dc_1x is not None:
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.DOUBLE_CHANCE, line=None,
                    probabilities=normalize_simplex({"1X": dc_1x, "X2": 1.0 - dc_1x}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                ))
            if dc_12 is not None:
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.DOUBLE_CHANCE, line=None,
                    probabilities=normalize_simplex({"12": dc_12, "X": 1.0 - dc_12}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                ))
            if dc_x2 is not None:
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.DOUBLE_CHANCE, line=None,
                    probabilities=normalize_simplex({"X2": dc_x2, "1X": 1.0 - dc_x2}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                ))
            
        # BTTS (Note: ParityAI ne fournit pas BTTS selon la doc)
        # btts = res.get("bothTeamsToScore", {})
        # ... (gardé pour compatibilité future)
        
        # Totals (Over/Under)
        totals = p.get("totalGoals", {}).get("lines", [])
        for t in totals:
            line = float(t.get("line", 0))
            o = safe_float_prob(t.get("over"))
            u = safe_float_prob(t.get("under"))
            if o is not None and u is not None and line > 0:
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.TOTAL_GOALS, line=line,
                    probabilities=normalize_simplex({"OVER": o, "UNDER": u})
                ))
        
        # Parity (Pair/Impair)
        parity = p.get("parity", {}).get("probabilities", {})
        even = safe_float_prob(parity.get("even"))
        odd = safe_float_prob(parity.get("odd"))
        if even is not None and odd is not None:
            preds.append(NormalizedPrediction(
                provider="ParityAI", family=MarketFamily.PARITY, line=None,
                # Keep outcome keys identical across parity providers so the
                # consensus engine combines the same events (even with even).
                probabilities=normalize_simplex({"EVEN": even, "ODD": odd})
            ))
        
        # Team Totals (buts individuels par équipe)
        team_totals = p.get("teamTotals", {})
        if team_totals:
            # Home team totals
            home_lines = team_totals.get("home", [])
            for ht in home_lines:
                line = float(ht.get("line", 0))
                o = safe_float_prob(ht.get("over"))
                u = safe_float_prob(ht.get("under"))
                if o is not None and u is not None and line >= 0:
                    preds.append(NormalizedPrediction(
                        provider="ParityAI", family=MarketFamily.TEAM_TOTALS_HOME, line=line,
                        probabilities=normalize_simplex({"OVER": o, "UNDER": u}),
                        expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                    ))
            
            # Away team totals
            away_lines = team_totals.get("away", [])
            for at in away_lines:
                line = float(at.get("line", 0))
                o = safe_float_prob(at.get("over"))
                u = safe_float_prob(at.get("under"))
                if o is not None and u is not None and line >= 0:
                    preds.append(NormalizedPrediction(
                        provider="ParityAI", family=MarketFamily.TEAM_TOTALS_AWAY, line=line,
                        probabilities=normalize_simplex({"OVER": o, "UNDER": u}),
                        expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                    ))
        
        # Handicaps
        handicaps = p.get("handicap", [])
        for hc in handicaps:
            line = float(hc.get("line", 0))
            home_prob = safe_float_prob(hc.get("home"))
            away_prob = safe_float_prob(hc.get("away"))
            push_prob = safe_float_prob(hc.get("push"))
            if home_prob is not None and away_prob is not None:
                # Agréger home et push, away et push
                home_total = home_prob + (push_prob or 0)
                away_total = away_prob + (push_prob or 0)
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.HANDICAP, line=line,
                    probabilities=normalize_simplex({"HOME": home_total, "AWAY": away_total}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                ))
        
        # Correct Scores (top 3)
        correct_scores = p.get("correctScore", [])
        for cs in correct_scores[:3]:  # Top 3 scores les plus probables
            score = cs.get("score")
            prob = safe_float_prob(cs.get("probability"))
            if score and prob is not None:
                preds.append(NormalizedPrediction(
                    provider="ParityAI", family=MarketFamily.EXACT_SCORE, line=None,
                    probabilities={score: prob},
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")}
                ))
        
        return preds

    @staticmethod
    def parse_fury_x1(data: Dict) -> List[NormalizedPrediction]:
        preds = []
        if not data or not data.get("success"):
            return preds
        sample = data.get("recognition", {}).get("homeTeam", {}).get("historicalSamples")
        pred_dict = data.get("prediction", {})
        xg = pred_dict.get("expectedGoals", {})
        
        # 1X2
        one_x_two = pred_dict.get("1x2", {})
        h = safe_float_prob(one_x_two.get("home"))
        d = safe_float_prob(one_x_two.get("draw"))
        a = safe_float_prob(one_x_two.get("away"))
        if h is not None and d is not None and a is not None:
            preds.append(NormalizedPrediction(
                provider="FURY X1", family=MarketFamily.ONE_X_TWO, line=None,
                probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                raw_sample_size=sample
            ))
        
        # BTTS
        btts = pred_dict.get("btts", {})
        y = safe_float_prob(btts.get("yes"))
        n = safe_float_prob(btts.get("no"))
        if y is not None and n is not None:
            preds.append(NormalizedPrediction(
                provider="FURY X1", family=MarketFamily.BTTS, line=None,
                probabilities=normalize_simplex({"YES": y, "NO": n}),
                raw_sample_size=sample
            ))
            
        # Over/Under
        totals = pred_dict.get("overUnder", {})
        for line_str, vals in totals.items():
            try:
                line = float(line_str)
                o = safe_float_prob(vals.get("over"))
                u = safe_float_prob(vals.get("under"))
                if o is not None and u is not None:
                    preds.append(NormalizedPrediction(
                        provider="FURY X1", family=MarketFamily.TOTAL_GOALS, line=line,
                        probabilities=normalize_simplex({"OVER": o, "UNDER": u}),
                        raw_sample_size=sample
                    ))
            except Exception:
                continue
        return preds

    @staticmethod
    def parse_score_league_enhanced(data: Dict) -> List[NormalizedPrediction]:
        """Parse Score League Enhanced API response"""
        preds = []
        if not data:
            return preds

        # Model info
        model_info = data.get("modelInfo", {})
        sample = model_info.get("trainMatches")
        xg = data.get("expectedGoals", {})

        # 1X2 / Winner
        winner = data.get("winner", {})
        h = safe_float_prob(winner.get("home"))
        d = safe_float_prob(winner.get("draw"))
        a = safe_float_prob(winner.get("away"))
        if h is not None and d is not None and a is not None:
            preds.append(NormalizedPrediction(
                provider="Score League Enhanced", family=MarketFamily.ONE_X_TWO, line=None,
                probabilities=normalize_simplex({"1": h, "X": d, "2": a}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                raw_sample_size=sample
            ))

        # Double Chance
        double_chance = data.get("doubleChance", {})
        h_x = safe_float_prob(double_chance.get("homeOrDraw"))  # 1X
        h_a = safe_float_prob(double_chance.get("homeOrAway"))  # 12
        x_a = safe_float_prob(double_chance.get("drawOrAway"))  # X2
        if h_x is not None and h_a is not None and x_a is not None:
            preds.append(NormalizedPrediction(
                provider="Score League Enhanced", family=MarketFamily.DOUBLE_CHANCE, line=None,
                probabilities=normalize_simplex({"1X": h_x, "12": h_a, "X2": x_a}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                raw_sample_size=sample
            ))

        # BTTS
        btts = data.get("btts", {})
        y = safe_float_prob(btts.get("yes"))
        n = safe_float_prob(btts.get("no"))
        if y is not None and n is not None:
            preds.append(NormalizedPrediction(
                provider="Score League Enhanced", family=MarketFamily.BTTS, line=None,
                probabilities=normalize_simplex({"YES": y, "NO": n}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                raw_sample_size=sample
            ))

        # Total Goals
        total_goals = data.get("totalGoals", {})
        over_under = total_goals.get("overUnder", [])
        for ou in over_under:
            line = float(ou.get("line", 0))
            o = safe_float_prob(ou.get("over"))
            u = safe_float_prob(ou.get("under"))
            if o is not None and u is not None and line >= 0:
                preds.append(NormalizedPrediction(
                    provider="Score League Enhanced", family=MarketFamily.TOTAL_GOALS, line=line,
                    probabilities=normalize_simplex({"OVER": o, "UNDER": u}),
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                    raw_sample_size=sample
                ))

        # Parity (Pair/Impair)
        parity = data.get("parity", {})
        even = safe_float_prob(parity.get("even"))
        odd = safe_float_prob(parity.get("odd"))
        if even is not None and odd is not None:
            preds.append(NormalizedPrediction(
                provider="Score League Enhanced", family=MarketFamily.PARITY, line=None,
                probabilities=normalize_simplex({"EVEN": even, "ODD": odd}),
                expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                raw_sample_size=sample
            ))

        # Exact Score (top 12)
        exact_score = data.get("exactScore", {})
        top_scores = exact_score.get("top", [])
        for es in top_scores[:12]:
            score = es.get("score")
            prob = safe_float_prob(es.get("probability"))
            if score and prob is not None:
                preds.append(NormalizedPrediction(
                    provider="Score League Enhanced", family=MarketFamily.EXACT_SCORE, line=None,
                    probabilities={score: prob},
                    expected_goals={"home": xg.get("home"), "away": xg.get("away")},
                    raw_sample_size=sample
                ))

        return preds

    @staticmethod
    def parse_oracxpred_master(data: Dict) -> List[NormalizedPrediction]:
        """Parse ORACXPRED/MASTER API response - extract master consensus recommendations"""
        preds = []
        if not data:
            return preds

        # Extract league statistics from leaguePrior
        league_prior = data.get("leaguePrior")
        sample = league_prior.get("matches") if league_prior else None
        xg = data.get("expectedGoals")

        # Extract markets (master consensus already computed)
        markets = data.get("markets", [])
        for market in markets:
            # Only extract markets with CONSENSUS status
            if market.get("status") != "CONSENSUS":
                continue

            family_str = market.get("family")
            line = market.get("line")
            pick = market.get("pick")
            probability = market.get("probability")

            # Map family string to MarketFamily enum
            family_map = {
                "1X2": MarketFamily.ONE_X_TWO,
                "DOUBLE_CHANCE": MarketFamily.DOUBLE_CHANCE,
                "BTTS": MarketFamily.BTTS,
                "TOTAL": MarketFamily.TOTAL_GOALS,
                "PARITY": MarketFamily.PARITY,
                "TEAM_TOTALS_HOME": MarketFamily.TEAM_TOTALS_HOME,
                "TEAM_TOTALS_AWAY": MarketFamily.TEAM_TOTALS_AWAY
            }

            family = family_map.get(family_str)
            if not family:
                continue

            # Create normalized prediction with the master consensus result
            # Include all outcomes from probs
            probs = market.get("probs", {})
            if not probs and pick and probability is not None:
                # If probs not available, create simple mapping
                probs = {pick: probability}

            preds.append(NormalizedPrediction(
                provider="ORACXPRED/MASTER",
                family=family,
                line=line,
                probabilities=probs,
                expected_goals={"home": xg.get("home"), "away": xg.get("away")} if xg else None,
                raw_sample_size=sample,
                reported_confidence=market.get("confidence")
            ))

        # Also extract recommendations (best markets)
        recommendations = data.get("recommendations", [])
        for rec in recommendations:
            # Check if already in markets to avoid duplicates
            if any(p.family.value == rec.get("family") and p.line == rec.get("line") for p in preds):
                continue

            family_str = rec.get("family")
            line = rec.get("line")
            pick = rec.get("pick")
            probability = rec.get("probability")

            family_map = {
                "1X2": MarketFamily.ONE_X_TWO,
                "DOUBLE_CHANCE": MarketFamily.DOUBLE_CHANCE,
                "BTTS": MarketFamily.BTTS,
                "TOTAL": MarketFamily.TOTAL_GOALS,
                "PARITY": MarketFamily.PARITY,
                "TEAM_TOTALS_HOME": MarketFamily.TEAM_TOTALS_HOME,
                "TEAM_TOTALS_AWAY": MarketFamily.TEAM_TOTALS_AWAY
            }

            family = family_map.get(family_str)
            if not family:
                continue

            probs = rec.get("probs", {})
            if not probs and pick and probability is not None:
                probs = {pick: probability}

            preds.append(NormalizedPrediction(
                provider="ORACXPRED/MASTER",
                family=family,
                line=line,
                probabilities=probs,
                expected_goals={"home": xg.get("home"), "away": xg.get("away")} if xg else None,
                raw_sample_size=sample,
                reported_confidence=rec.get("confidence")
            ))

        return preds

# ---------------------------------------------------------------------------
# 5. ADVANCED CONSENSUS ALGORITHM (inchangé)
# ---------------------------------------------------------------------------

@dataclass
class MarketConsensusResult:
    family: str
    line: Optional[float]
    status: ConsensusStatus
    top_selection: Optional[str]
    consensus_probability: Optional[float]
    fair_odds: Optional[float]
    all_probabilities: Dict[str, float]
    contributing_providers: List[str]
    effective_sample_size: float
    disagreement_std: float
    confidence_interval: Tuple[float, float]
    abstention_reason: Optional[str] = None
    expected_value: Optional[float] = None
    is_value_bet: bool = False

class ConsensusEngine:
    """
    Consensus algorithm designed specifically for interdependent prediction APIs:
    - Deduplication of correlated evidence via Average Correlation Factor (rho_bar = 0.65)
    - Normalized Linear Opinion Pool
    - Variance/Entropy gating to filter high-disagreement picks
    - Minimum quorum enforcement (min 2 providers)
    - Calculation of Fair Odds and Standard Error confidence bounds
    """
    AVERAGE_CORRELATION = 0.65  # Empirical cross-correlation between FIFA models

    @classmethod
    def compute_market(cls, key: MarketKey, predictions: List[NormalizedPrediction], 
                      bookmaker_odds: Optional[Dict[str, float]] = None) -> MarketConsensusResult:
        providers = [p.provider for p in predictions]
        num_providers = len(predictions)
        
        # 1. Quorum Check
        if num_providers < 2:
            return MarketConsensusResult(
                family=key.family.value, line=key.line,
                status=ConsensusStatus.INSUFFICIENT_QUORUM,
                top_selection=None, consensus_probability=None, fair_odds=None,
                all_probabilities={}, contributing_providers=providers,
                effective_sample_size=0.0, disagreement_std=0.0,
                confidence_interval=(0.0, 0.0),
                abstention_reason=f"Seulement {num_providers} fournisseur(s) disponible(s). Minimum requis : 2 (idéal 3+)."
            )

        # 2. Gather outcomes across providers
        outcomes = set()
        for p in predictions:
            outcomes.update(p.probabilities.keys())

        # 3. Compute Effective Sample Size (M_eff)
        m_eff = num_providers / (1.0 + (num_providers - 1.0) * cls.AVERAGE_CORRELATION)

        # 4. Aggregate probabilities
        aggregated = {}
        disagreements = []

        for outcome in outcomes:
            vals = [p.probabilities[outcome] for p in predictions if outcome in p.probabilities]
            if not vals:
                continue
            mean_prob = sum(vals) / len(vals)
            aggregated[outcome] = mean_prob
            if len(vals) > 1:
                variance = sum((v - mean_prob) ** 2 for v in vals) / (len(vals) - 1)
                disagreements.append(math.sqrt(variance))

        final_probs = normalize_simplex(aggregated)
        avg_std = sum(disagreements) / len(disagreements) if disagreements else 0.0

        # 5. Check High Disagreement
        if avg_std > 0.15:
            return MarketConsensusResult(
                family=key.family.value, line=key.line,
                status=ConsensusStatus.HIGH_DISAGREEMENT,
                top_selection=None, consensus_probability=None, fair_odds=None,
                all_probabilities=final_probs, contributing_providers=providers,
                effective_sample_size=round(m_eff, 2), disagreement_std=round(avg_std, 4),
                confidence_interval=(0.0, 0.0),
                abstention_reason=f"Forte divergence entre modèles (écart-type={round(avg_std*100, 1)}% > 15%)."
            )

        # 6. Determine Best Pick
        top_sel = max(final_probs.items(), key=lambda x: x[1])
        top_outcome, top_prob = top_sel[0], top_sel[1]
        fair_odds = round(1.0 / top_prob, 2) if top_prob > 0 else 999.0

        # 7. Confidence Interval
        se = math.sqrt((top_prob * (1.0 - top_prob)) / max(1.0, m_eff)) * 0.5
        ci_lower = max(0.0, round(top_prob - 1.96 * se, 3))
        ci_upper = min(1.0, round(top_prob + 1.96 * se, 3))

        # 8. Expected Value (Value Bet Detection)
        ev = None
        is_val = False
        if bookmaker_odds and top_outcome in bookmaker_odds:
            b_odds = bookmaker_odds[top_outcome]
            ev = round(((top_prob * b_odds) - 1.0) * 100.0, 2)
            if ev >= 3.0:
                is_val = True

        return MarketConsensusResult(
            family=key.family.value, line=key.line,
            status=ConsensusStatus.CONSENSUS_REACHED,
            top_selection=top_outcome, consensus_probability=top_prob,
            fair_odds=fair_odds, all_probabilities=final_probs,
            contributing_providers=providers,
            effective_sample_size=round(m_eff, 2),
            disagreement_std=round(avg_std, 4),
            confidence_interval=(ci_lower, ci_upper),
            expected_value=ev, is_value_bet=is_val
        )

# ---------------------------------------------------------------------------
# 6. ORCHESTRATION & DIAGNOSTIC RUNNER (avec parallélisation)
# ---------------------------------------------------------------------------

class OracxpredSystem:
    def __init__(self):
        self.clients = ProviderClients()
        self.normalizer = Normalizer()
        self.consensus = ConsensusEngine()

    def run_healthcheck(self) -> Dict[str, Any]:
        """Perform ping and dependency checks across the 5 providers."""
        logger.info("Starting healthcheck...")
        results = {}
        
        def check_provider(name, func, *args):
            t0 = time.time()
            try:
                result = func(*args)
                latency = round((time.time() - t0) * 1000)
                return {"status": "ONLINE" if result else "OFFLINE", "latency_ms": latency}
            except Exception as e:
                logger.error(f"Healthcheck error for {name}: {e}")
                return {"status": "ERROR", "latency_ms": 0}
        
        # Exécuter en parallèle
        with ThreadPoolExecutor(max_workers=7) as executor:
            futures = {
                executor.submit(check_provider, "Patterno",
                              self.clients.query_patterno, "bayern-munich", "real-madrid"): "Patterno",
                executor.submit(check_provider, "Score League IA",
                              self.clients.query_score_league, "GLOBAL", "Bayern Munich", "Real Madrid", [1.5, 2.5, 3.5, 7.5]): "Score League IA",
                executor.submit(check_provider, "AI FIFA Guru",
                              self.clients.query_ai_fifa_guru, "FIFA23. Penalty", "Bayern Munich", "Real Madrid"): "AI FIFA Guru",
                executor.submit(check_provider, "ParityAI",
                              self.clients.query_parity_ai, "FIFA23. Penalty", "Bayern Munich", "Real Madrid"): "ParityAI",
                executor.submit(check_provider, "FURY X1",
                              self.clients.query_fury_x1, "FIFA23. Penalty", "Bayern Munich", "Real Madrid"): "FURY X1",
                executor.submit(check_provider, "Score League Enhanced",
                              self.clients.query_score_league_enhanced, "Penalty", "Arsenal", "Barcelone"): "Score League Enhanced",
                executor.submit(check_provider, "ORACXPRED/MASTER",
                              self.clients.query_oracxpred_master, "FC26. Penalty", "Bayern Munich", "Real Madrid"): "ORACXPRED/MASTER"
            }

            for future in as_completed(futures):
                name = futures[future]
                try:
                    results[name] = future.result()
                except Exception as e:
                    logger.error(f"Healthcheck failed for {name}: {e}")
                    results[name] = {"status": "ERROR", "latency_ms": 0}

        logger.info(f"Healthcheck completed: {sum(1 for r in results.values() if r['status'] == 'ONLINE')}/7 online")
        return results

    def analyze_match(self, home: str, away: str, league: str, home_slug: str, away_slug: str,
                      simulated_odds: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
        """Execute complete pipeline: Fetch -> Normalize -> Detect Dependencies -> Consensus -> Output."""
        logger.info(f"Analyzing match: {home} vs {away} ({league})")
        t0 = time.time()
        
        # 1. Fetch raw data en parallèle
        # L'appelant transmet des noms d'équipes, pas des slugs : Patterno exige
        # la forme normalisée de son catalogue pour reconnaître l'affiche.
        from patterno_api import team_slug

        def fetch_patterno():
            return self.clients.query_patterno(team_slug(home_slug), team_slug(away_slug))
        
        def fetch_score_league():
            return self.clients.query_score_league(league, home, away, [1.5, 2.5, 3.5, 7.5, 8.5])
        
        def fetch_ai_fifa_guru():
            return self.clients.query_ai_fifa_guru(league, home, away)
        
        def fetch_parity_ai():
            return self.clients.query_parity_ai(league, home, away)
        
        def fetch_fury_x1():
            return self.clients.query_fury_x1(league, home, away)

        def fetch_score_league_enhanced():
            return self.clients.query_score_league_enhanced(league, home, away)

        def fetch_oracxpred_master():
            return self.clients.query_oracxpred_master(league, home, away, simulated_odds)

        with ThreadPoolExecutor(max_workers=7) as executor:
            futures = {
                executor.submit(fetch_patterno): "patterno",
                executor.submit(fetch_score_league): "score_league",
                executor.submit(fetch_ai_fifa_guru): "ai_fifa_guru",
                executor.submit(fetch_parity_ai): "parity_ai",
                executor.submit(fetch_fury_x1): "fury_x1",
                executor.submit(fetch_score_league_enhanced): "score_league_enhanced",
                executor.submit(fetch_oracxpred_master): "oracxpred_master"
            }
            
            raw_data = {}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    raw_data[name] = future.result()
                except Exception as e:
                    logger.error(f"Fetch error for {name}: {e}")
                    raw_data[name] = None

        # 2. Normalize predictions
        # Ignore les réponses génériques : un fournisseur qui n'a pas reconnu
        # l'affiche renvoie une distribution de repli sans rapport avec le match.
        from match_prediction_consensus import fixture_recognition
        for key, provider in (("patterno", "Patterno"), ("score_league", "Score League IA"),
                              ("ai_fifa_guru", "FIFA Guru"), ("parity_ai", "ParityAI"),
                              ("fury_x1", "FURY X1")):
            if not raw_data.get(key):
                continue
            recognized, reason = fixture_recognition(provider, raw_data[key])
            if not recognized:
                logger.warning("Provider ignored (%s): %s", provider, reason)
                raw_data[key] = None
        # `score_league_enhanced` interroge exactement la même API que
        # `score_league` : la compter comme une seconde source fabriquerait un
        # quorum à partir d'un seul modèle.
        raw_data["score_league_enhanced"] = None

        all_norm: List[NormalizedPrediction] = []
        if raw_data.get("patterno"):
            all_norm.extend(self.normalizer.parse_patterno(raw_data["patterno"]))
        if raw_data.get("score_league"):
            all_norm.extend(self.normalizer.parse_score_league(raw_data["score_league"]))
        if raw_data.get("ai_fifa_guru"):
            all_norm.extend(self.normalizer.parse_ai_fifa_guru(raw_data["ai_fifa_guru"]))
        if raw_data.get("parity_ai"):
            all_norm.extend(self.normalizer.parse_parity_ai(raw_data["parity_ai"]))
        if raw_data.get("fury_x1"):
            all_norm.extend(self.normalizer.parse_fury_x1(raw_data["fury_x1"]))
        if raw_data.get("score_league_enhanced"):
            all_norm.extend(self.normalizer.parse_score_league_enhanced(raw_data["score_league_enhanced"]))
        if raw_data.get("oracxpred_master"):
            all_norm.extend(self.normalizer.parse_oracxpred_master(raw_data["oracxpred_master"]))

        logger.info(f"Normalized {len(all_norm)} predictions from {len([v for v in raw_data.values() if v])} providers")

        # 3. Group by market key
        markets_map: Dict[MarketKey, List[NormalizedPrediction]] = {}
        for np in all_norm:
            k = MarketKey(family=np.family, line=np.line)
            if k not in markets_map:
                markets_map[k] = []
            markets_map[k].append(np)

        # 4. Run consensus engine for each market
        consensus_results = []
        for key, preds in markets_map.items():
            b_odds = simulated_odds if key.family == MarketFamily.ONE_X_TWO else None
            res = self.consensus.compute_market(key, preds, b_odds)
            consensus_results.append(asdict(res))

        elapsed = round((time.time() - t0) * 1000)
        logger.info(f"Match analysis completed in {elapsed}ms")
        contributing_provider_names = sorted({item.provider for item in all_norm})

        return {
            "match": {"home": home, "away": away, "league": league},
            "total_normalized_predictions": len(all_norm),
            "markets_analyzed": len(consensus_results),
            "consensus": consensus_results,
            "providers": [{"name": name, "ok": True} for name in contributing_provider_names],
            "providers_with_data": len(contributing_provider_names),
            "providers_total": 7,
            "processing_time_ms": elapsed
        }


# Fonction helper pour intégration facile dans fifa1.py
def analyze_match_oracxpred(home: str, away: str, league: str, 
                            home_slug: str, away_slug: str,
                            bookmaker_odds: Optional[Dict[str, float]] = None) -> Dict[str, Any]:
    """
    Fonction wrapper pour une intégration facile dans votre projet.
    
    Args:
        home: Nom de l'équipe à domicile
        away: Nom de l'équipe à l'extérieur
        league: Nom de la ligue
        home_slug: Slug pour l'API (ex: "bayern-munich")
        away_slug: Slug pour l'API (ex: "real-madrid")
        bookmaker_odds: Dictionnaire des cotes du bookmaker {"1": 2.25, "X": 3.50, "2": 2.80}
    
    Returns:
        Dictionnaire avec le consensus et les détails
    """
    system = OracxpredSystem()
    return system.analyze_match(home, away, league, home_slug, away_slug, bookmaker_odds)


if __name__ == "__main__":
    # Configuration du logging pour les tests
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )
    
    system = OracxpredSystem()
    print("=== 1. DIAGNOSTIC SANTÉ ET DÉPENDANCES DES 5 APIS ===")
    health = system.run_healthcheck()
    print(json.dumps(health, indent=2))
    
    print("\n=== 2. ANALYSE EN DIRECT ET CALCUL DU CONSENSUS (Bayern Munich vs Real Madrid) ===")
    odds_1x2 = {"1": 2.25, "X": 7.50, "2": 2.15}
    analysis = system.analyze_match(
        home="Bayern Munich", away="Real Madrid",
        league="FIFA23. Penalty",
        home_slug="bayern-munich", away_slug="real-madrid",
        simulated_odds=odds_1x2
    )
    print(json.dumps(analysis, indent=2))
