"""
HYBRID PREDICTION ENGINE - Architecture Hybride ORACXPRED/MASTER + Moteur Local

Utilise ORACXPRED/MASTER comme source principale (rapide, classement automatique, stats ligue)
et enrichit avec notre moteur local (Score League Enhanced + Smart Market Selector)

Architecture:
1. ORACXPRED/MASTER (source principale) - 352ms, 5 providers avec classement
2. Moteur local (enrichissement) - Score League Enhanced + Smart Market Selector
3. Fusion intelligente des résultats
4. Sélection finale avec Smart Market Selector
"""

import requests
import logging
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, asdict
from enum import Enum

# Configuration du logging
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 1. DATA STRUCTURES
# ---------------------------------------------------------------------------

class ProviderSource(str, Enum):
    MASTER = "ORACXPRED/MASTER"
    LOCAL = "ORACXPRED_LOCAL"
    HYBRID = "HYBRID"

@dataclass
class HybridMarket:
    """Marché de prédiction hybride"""
    key: str
    family: str
    line: Optional[float]
    selection: str
    probability: float
    fair_odds: Optional[float]
    source: ProviderSource
    providers: List[str]
    confidence: Optional[float]
    is_value_bet: bool = False
    expected_value: Optional[float] = None

@dataclass
class HybridPrediction:
    """Prédiction hybride complète"""
    match: Dict[str, str]
    providers_online: Dict[str, Any]
    markets: List[HybridMarket]
    selected_market: Optional[HybridMarket]
    execution_time_ms: float
    source: ProviderSource
    league_stats: Optional[Dict[str, Any]] = None

# ---------------------------------------------------------------------------
# 2. ORACXPRED/MASTER CLIENT
# ---------------------------------------------------------------------------

class OracxpredMasterClient:
    """Client pour ORACXPRED/MASTER API"""

    BASE_URL = "https://oracle-api-forecasts.lovable.app/api/public/v1"

    @staticmethod
    def predict(league: str, home: str, away: str,
                odds_1x2: Optional[Dict[str, float]] = None,
                timeout: float = 10.0) -> Optional[Dict]:
        """Appelle ORACXPRED/MASTER pour obtenir le consensus maître"""
        url = f"{OracxpredMasterClient.BASE_URL}/predict"
        payload = {
            "league": league,
            "home": home,
            "away": away
        }
        if odds_1x2:
            payload["odds1x2"] = odds_1x2

        logger.info(f"[MASTER] Querying: {home} vs {away} ({league})")
        try:
            response = requests.post(url, json=payload, timeout=timeout)
            if response.status_code == 200:
                data = response.json()
                if not isinstance(data, dict):
                    logger.warning("[MASTER] Invalid JSON shape")
                    return None
                correlation = data.get("correlation")
                correlation = correlation if isinstance(correlation, dict) else {}
                if not isinstance(data.get("markets", []), list):
                    logger.warning("[MASTER] Invalid markets payload")
                    return None
                logger.info("[MASTER] OK: %sms, %s providers",
                            data.get("executionMs"), correlation.get("activeProviders"))
                return data
            else:
                logger.warning(f"[MASTER] Failed: {response.status_code}")
                return None
        except Exception as e:
            logger.error(f"[MASTER] Error: {e}")
            return None

    @staticmethod
    def healthcheck(timeout: float = 5.0) -> Optional[Dict]:
        """Vérifie la santé d'ORACXPRED/MASTER"""
        url = f"{OracxpredMasterClient.BASE_URL}/health"
        try:
            response = requests.get(url, timeout=timeout)
            if response.status_code == 200:
                return response.json()
        except Exception as e:
            logger.error(f"[MASTER] Healthcheck error: {e}")
        return None

# ---------------------------------------------------------------------------
# 3. LOCAL ENGINE CLIENT (ORACXPRED + Score League Enhanced)
# ---------------------------------------------------------------------------

class LocalEngineClient:
    """Client pour notre moteur ORACXPRED local"""

    @staticmethod
    def predict(league: str, home: str, away: str,
                home_slug: str, away_slug: str,
                odds_1x2: Optional[Dict[str, float]] = None,
                timeout: float = 15.0) -> Optional[Dict]:
        """Appelle notre moteur ORACXPRED local (avec Score League Enhanced)"""
        try:
            from oracxpred_engine import analyze_match_oracxpred
            logger.info(f"[LOCAL] Querying: {home} vs {away} ({league})")
            result = analyze_match_oracxpred(home, away, league, home_slug, away_slug, odds_1x2)
            if result and isinstance(result, dict):
                logger.info(f"[LOCAL] OK: {result.get('processing_time_ms')}ms, {result.get('total_normalized_predictions')} predictions")
                return result
            else:
                logger.warning(f"[LOCAL] Invalid result type or None")
                return None
        except Exception as e:
            logger.error(f"[LOCAL] Error: {e}")
            logger.warning(f"[LOCAL] Falling back to None - system will use MASTER only")
            return None

# ---------------------------------------------------------------------------
# 4. SMART MARKET SELECTOR
# ---------------------------------------------------------------------------

class HybridSelector:
    """Sélecteur de marché hybride utilisant Smart Market Selector"""

    @staticmethod
    def select_from_hybrid(master_markets: List[Dict], local_markets: List[Dict]) -> Optional[HybridMarket]:
        """Sélectionne le meilleur marché en combinant MASTER et LOCAL"""
        try:
            from smart_market_selector import SmartMarketSelector

            # Combiner les marchés de MASTER et LOCAL
            combined_markets = []

            # Extraire les marchés de MASTER
            for m in master_markets:
                if m.get("status") == "CONSENSUS":
                    combined_markets.append({
                        "family": m.get("family"),
                        "line": m.get("line"),
                        "selection": m.get("pick"),
                        "probability": m.get("probability"),
                        "consensus_probability": m.get("probability"),  # Mapper pour Smart Market Selector
                        "confidence": m.get("confidence"),
                        "is_value_bet": m.get("isValue", False),
                        "providers": m.get("providers", []),
                        "contributing_providers": m.get("providers", []),  # Mapper pour Smart Market Selector
                        "fair_odds": m.get("fairOdds"),
                        "expected_value": m.get("expectedValue"),
                        "disagreement_std": 0.05,  # MASTER ne fournit pas cette info, utiliser une valeur par défaut
                        "source": ProviderSource.MASTER,
                        "status": "CONSENSUS_REACHED"  # Adapter pour Smart Market Selector
                    })

            # Extraire les marchés de LOCAL (sauf doublons)
            local_keys = set(f"{m.get('family')}_{m.get('line')}" for m in master_markets)
            for m in local_markets:
                # Créer une clé unique pour éviter les doublons
                key = f"{m.get('family')}_{m.get('line')}"
                if key not in local_keys and m.get("status") == "CONSENSUS_REACHED":
                    combined_markets.append({
                        "family": m.get("family"),
                        "line": m.get("line"),
                        "selection": m.get("top_selection"),
                        "probability": m.get("consensus_probability"),
                        "consensus_probability": m.get("consensus_probability"),
                        "confidence": None,
                        "is_value_bet": m.get("is_value_bet", False),
                        "providers": m.get("contributing_providers", []),
                        "contributing_providers": m.get("contributing_providers", []),
                        "fair_odds": m.get("fair_odds"),
                        "expected_value": m.get("expected_value"),
                        "disagreement_std": m.get("disagreement_std", 0.05),
                        "source": ProviderSource.LOCAL,
                        "status": "CONSENSUS_REACHED"
                    })

            if not combined_markets:
                logger.warning("[SELECTOR] No markets available for selection")
                return None

            # Utiliser Smart Market Selector
            selector = SmartMarketSelector(selection_mode="best")
            selected = selector.select_market(combined_markets)

            if selected and selected.get("selected_market"):
                market = selected["selected_market"]
                return HybridMarket(
                    key=f"{market.get('family')}_{market.get('line')}",
                    family=market.get('family'),
                    line=market.get('line'),
                    selection=market.get('selection'),
                    probability=market.get('probability'),
                    fair_odds=market.get('fair_odds'),
                    source=market.get('source', ProviderSource.HYBRID),
                    providers=market.get('providers', []),
                    confidence=market.get('confidence'),
                    is_value_bet=market.get('is_value_bet', False),
                    expected_value=market.get('expected_value')
                )

            return None

        except Exception as e:
            logger.error(f"[SELECTOR] Error: {e}")
            return None

# ---------------------------------------------------------------------------
# 5. HYBRID ENGINE (ORCHESTRATION)
# ---------------------------------------------------------------------------

class HybridPredictionEngine:
    """Moteur de prédiction hybride - Combine MASTER et LOCAL"""

    def __init__(self):
        self.master_client = OracxpredMasterClient()
        self.local_client = LocalEngineClient()
        self.selector = HybridSelector()

    def predict(self, league: str, home: str, away: str,
                home_slug: str, away_slug: str,
                odds_1x2: Optional[Dict[str, float]] = None,
                use_local: bool = True) -> HybridPrediction:
        """
        Prédiction hybride complète

        Args:
            league: Nom de la ligue
            home: Équipe à domicile
            away: Équipe à l'extérieur
            home_slug: Slug pour APIs locales
            away_slug: Slug pour APIs locales
            odds_1x2: Cotes bookmaker pour value bets
            use_local: Si True, enrichit avec moteur local (plus lent mais plus complet)

        Returns:
            HybridPrediction avec résultats combinés
        """
        import time
        t0 = time.time()

        logger.info(f"[HYBRID] Starting prediction: {home} vs {away}")

        # 1. Appeler ORACXPRED/MASTER (rapide, toujours)
        master_data = self.master_client.predict(league, home, away, odds_1x2)

        # 2. Appeler moteur local (optionnel, pour enrichissement)
        local_data = None
        if use_local:
            local_data = self.local_client.predict(league, home, away, home_slug, away_slug, odds_1x2)

        # 3. Extraire les marchés
        master_markets = master_data.get("markets", []) if master_data else []
        local_markets = local_data.get("consensus", []) if local_data else []

        # 4. Sélectionner le meilleur marché avec Smart Market Selector
        selected_market = self.selector.select_from_hybrid(master_markets, local_markets)

        # 5. Construire la prédiction hybride
        providers_online = {}
        if master_data:
            providers_online["master"] = {
                "online": master_data.get("correlation", {}).get("activeProviders", 0),
                "total": 5,
                "providers": [p.get("id") for p in master_data.get("providers", []) if p.get("status") == "ONLINE"]
            }
        if local_data:
            providers_online["local"] = {
                "online": local_data.get("providers_with_data", 0),
                "total": 7,
                "providers": ["local_engine"]
            }

        execution_time = (time.time() - t0) * 1000

        # Déterminer la source principale
        source = ProviderSource.HYBRID if use_local and local_data else ProviderSource.MASTER

        prediction = HybridPrediction(
            match={"league": league, "home": home, "away": away},
            providers_online=providers_online,
            markets=[],  # Peut être rempli si nécessaire
            selected_market=selected_market,
            execution_time_ms=round(execution_time, 2),
            source=source,
            league_stats=master_data.get("leaguePrior") if master_data else None
        )

        logger.info(f"[HYBRID] Completed in {execution_time:.0f}ms, source={source.value}")

        return prediction

    def healthcheck(self) -> Dict[str, Any]:
        """Healthcheck du moteur hybride"""
        master_health = self.master_client.healthcheck()

        result = {
            "master": {
                "status": master_health.get("status") if master_health else "UNKNOWN",
                "online": master_health.get("online", 0) if master_health else 0,
                "total": master_health.get("total", 0) if master_health else 0
            },
            "local": {
                "status": "AVAILABLE",  # Toujours disponible (module Python)
                "online": 7,  # 7 providers dans notre moteur
                "total": 7
            },
            "hybrid": {
                "status": "OK" if master_health and master_health.get("status") == "OK" else "DEGRADED"
            }
        }

        return result

# ---------------------------------------------------------------------------
# 6. HELPER FUNCTIONS
# ---------------------------------------------------------------------------

def analyze_match_hybrid(league: str, home: str, away: str,
                        home_slug: str, away_slug: str,
                        odds_1x2: Optional[Dict[str, float]] = None,
                        use_local: bool = True) -> Dict[str, Any]:
    """
    Fonction wrapper pour une intégration facile dans fifa1.py

    Args:
        league: Nom de la ligue
        home: Équipe à domicile
        away: Équipe à l'extérieur
        home_slug: Slug pour APIs locales
        away_slug: Slug pour APIs locales
        odds_1x2: Cotes bookmaker
        use_local: Si True, enrichit avec moteur local

    Returns:
        Dictionnaire avec la prédiction hybride
    """
    engine = HybridPredictionEngine()
    prediction = engine.predict(league, home, away, home_slug, away_slug, odds_1x2, use_local)
    return asdict(prediction)


if __name__ == "__main__":
    # Configuration du logging pour les tests
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
    )

    engine = HybridPredictionEngine()

    print("=== 1. HYBRID HEALTHCHECK ===")
    health = engine.healthcheck()
    import json
    print(json.dumps(health, indent=2))

    print("\n=== 2. HYBRID PREDICTION (MASTER only) ===")
    prediction = engine.predict(
        league="FC26. Penalty",
        home="Bayern Munich",
        away="Real Madrid",
        home_slug="bayern-munich",
        away_slug="real-madrid",
        odds_1x2={"1": 2.25, "X": 7.5, "2": 2.15},
        use_local=False  # MASTER only (rapide)
    )
    print(f"Source: {prediction.source.value}")
    print(f"Execution time: {prediction.execution_time_ms}ms")
    if prediction.selected_market:
        print(f"Selected: {prediction.selected_market.family} {prediction.selected_market.selection} ({prediction.selected_market.probability*100:.1f}%)")
    else:
        print("No market selected")

    print("\n=== 3. HYBRID PREDICTION (MASTER + LOCAL) ===")
    prediction = engine.predict(
        league="FC26. Penalty",
        home="Bayern Munich",
        away="Real Madrid",
        home_slug="bayern-munich",
        away_slug="real-madrid",
        odds_1x2={"1": 2.25, "X": 7.5, "2": 2.15},
        use_local=True  # MASTER + LOCAL (plus complet mais plus lent)
    )
    print(f"Source: {prediction.source.value}")
    print(f"Execution time: {prediction.execution_time_ms}ms")
    if prediction.selected_market:
        print(f"Selected: {prediction.selected_market.family} {prediction.selected_market.selection} ({prediction.selected_market.probability*100:.1f}%)")
        print(f"Source of selection: {prediction.selected_market.source.value}")
    else:
        print("No market selected")
