"""
Smart Market Selector - Sélection Intelligente de Marchés
Sélection déterministe et explicable des marchés avec consensus admissible.
"""

import random
import json
import logging
import math
from typing import Dict, List, Optional, Any
from dataclasses import dataclass

logger = logging.getLogger(__name__)


@dataclass
class MarketScore:
    market: Dict[str, Any]
    score: float
    reason: str


class SmartMarketSelector:
    """
    Sélecteur intelligent de marchés sans seuil minimum.
    
    Tous les marchés sont éligibles, mais la sélection est pondérée par leur qualité.
    Les bons marchés ont plus de chances d'être sélectionnés.
    """
    
    def __init__(self, selection_mode: str = "best"):
        """
        Args:
            selection_mode: Mode de sélection
                - "best": Sélection déterministe du meilleur score (défaut)
                - "weighted_random": Aléatoire pondéré par score (opt-in)
                - "best": Toujours le meilleur marché
                - "pure_random": Aléatoire pur (sans pondération)
        """
        if selection_mode not in {"best", "weighted_random", "pure_random"}:
            raise ValueError("Mode de sélection de marché inconnu")
        self.selection_mode = selection_mode
    
    def select_market(self, consensus_results: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """
        Sélectionne le marché admissible selon le mode demandé.
        
        Args:
            consensus_results: Liste des résultats de consensus pour tous les marchés
        
        Returns:
            Dictionnaire avec le marché sélectionné et métadonnées
        """
        if not consensus_results:
            return None
        
        # Étape 1 : Scorer tous les marchés (pas de filtre)
        scored_markets = self._score_all_markets(consensus_results)
        
        if not scored_markets:
            return None
        
        # Étape 2 : Sélection selon le mode
        if self.selection_mode == "weighted_random":
            selected = self._select_weighted_random(scored_markets)
        elif self.selection_mode == "best":
            selected = self._select_best(scored_markets)
        elif self.selection_mode == "pure_random":
            selected = self._select_pure_random(scored_markets)
        
        # Étape 3 : Métadonnées
        return {
            "selected_market": selected.market,
            "score": selected.score,
            "reason": selected.reason,
            "total_markets": len(scored_markets),
            "selection_mode": self.selection_mode,
            "other_markets": [m.market for m in scored_markets if m != selected]
        }
    
    def _score_all_markets(self, consensus_results: List[Dict[str, Any]]) -> List[MarketScore]:
        """
        Score tous les marchés (sans seuil minimum).
        
        Chaque marché reçoit un score de qualité (0-85).
        """
        scored = []
        
        for market in consensus_results:
            # Les lignes sans consensus ne sont jamais candidates.
            if market.get("status") != "CONSENSUS_REACHED":
                continue
            try:
                probability = float(market.get("consensus_probability"))
            except (TypeError, ValueError):
                continue
            if not math.isfinite(probability) or not 0 < probability <= 1:
                continue
            
            score = 0
            reasons = []
            
            # Critère 1 : Value Bet (+30 points)
            if market.get("is_value_bet"):
                score += 30
                reasons.append("Value bet")
            
            # Critère 2 : Confiance élevée (+20 points)
            if probability > 0.60:
                score += 20
                reasons.append("Confiance élevée")
            elif probability > 0.50:
                score += 10
                reasons.append("Confidence moyenne")
            
            # Critère 3 : Faible désaccord (+15 points)
            try:
                disagreement = float(market.get("disagreement_std", 1.0))
            except (TypeError, ValueError):
                disagreement = 1.0
            if math.isfinite(disagreement) and disagreement < 0.10:
                score += 15
                reasons.append("Faible désaccord")
            elif math.isfinite(disagreement) and disagreement < 0.15:
                score += 5
                reasons.append("Désaccord modéré")
            
            # Critère 4 : Beaucoup de providers (+10 points)
            providers = market.get("contributing_providers", [])
            providers = providers if isinstance(providers, list) else []
            if len(providers) >= 4:
                score += 10
                reasons.append(f"{len(providers)} providers")
            elif len(providers) >= 3:
                score += 5
                reasons.append(f"{len(providers)} providers")
            
            # Critère 5 : Cote juste attractive (+5 points)
            try:
                fair_odds = float(market.get("fair_odds", 0) or 0)
            except (TypeError, ValueError):
                fair_odds = 0
            if math.isfinite(fair_odds) and fair_odds > 2.0:
                score += 5
                reasons.append("Cote juste > 2.0")
            elif math.isfinite(fair_odds) and fair_odds > 1.5:
                score += 2
                reasons.append("Cote juste > 1.5")
            
            # Critère 6 : Intervalle de confiance étroit (+5 points)
            ci = market.get("confidence_interval", [0, 1])
            try:
                ci_width = float(ci[1]) - float(ci[0]) if len(ci) == 2 else 1
                if not math.isfinite(ci_width) or ci_width < 0:
                    ci_width = 1
            except (TypeError, ValueError, IndexError):
                ci_width = 1
            if ci_width < 0.30:
                score += 5
                reasons.append("IC étroit")
            elif ci_width < 0.50:
                score += 2
                reasons.append("CI modéré")
            
            # Critère 7 : Taille effective de l'échantillon (+5 points)
            try:
                m_eff = float(market.get("effective_sample_size", 0) or 0)
            except (TypeError, ValueError):
                m_eff = 0
            if not math.isfinite(m_eff):
                m_eff = 0
            if m_eff >= 2.0:
                score += 5
                reasons.append(f"M_eff={m_eff:.2f}")
            elif m_eff >= 1.5:
                score += 2
                reasons.append(f"M_eff={m_eff:.2f}")
            
            reason_str = ", ".join(reasons) if reasons else "Aucun critère spécial"
            
            scored.append(MarketScore(
                market=market,
                score=score,
                reason=reason_str
            ))
        
        # Trier par score décroissant
        scored.sort(key=lambda x: x.score, reverse=True)
        
        logger.info(f"Scoring complet: {len(scored)} marchés, scores: {[m.score for m in scored[:5]]}")
        
        return scored
    
    def _select_weighted_random(self, scored_markets: List[MarketScore]) -> MarketScore:
        """
        Sélection aléatoire pondérée par le score.
        
        Plus le score est élevé, plus la probabilité d'être sélectionné est grande.
        """
        total_score = sum(m.score for m in scored_markets)
        
        if total_score == 0:
            # Si tous les scores sont 0, sélection purement aléatoire
            return random.choice(scored_markets)
        
        # Calculer les poids
        weights = [m.score / total_score for m in scored_markets]
        
        # Sélection pondérée
        selected = random.choices(scored_markets, weights=weights, k=1)[0]
        
        logger.info(f"Sélection pondérée: {selected.market.get('family')} (score={selected.score})")
        
        return selected
    
    def _select_best(self, scored_markets: List[MarketScore]) -> MarketScore:
        """Sélectionne le meilleur marché (score le plus élevé)."""
        selected = scored_markets[0]
        logger.info(f"Sélection best: {selected.market.get('family')} (score={selected.score})")
        return selected
    
    def _select_pure_random(self, scored_markets: List[MarketScore]) -> MarketScore:
        """Sélection purement aléatoire (sans pondération)."""
        selected = random.choice(scored_markets)
        logger.info(f"Sélection pure random: {selected.market.get('family')} (score={selected.score})")
        return selected
    
    def get_market_statistics(self, consensus_results: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Retourne des statistiques sur les marchés disponibles.
        """
        scored = self._score_all_markets(consensus_results)
        
        stats = {
            "total_markets": len(scored),
            "by_family": {},
            "by_status": {},
            "score_distribution": {
                "high": len([m for m in scored if m.score >= 60]),
                "medium": len([m for m in scored if 40 <= m.score < 60]),
                "low": len([m for m in scored if m.score < 40])
            },
            "average_score": sum(m.score for m in scored) / len(scored) if scored else 0,
            "top_markets": [
                {
                    "family": m.market.get("family"),
                    "line": m.market.get("line"),
                    "score": m.score,
                    "reason": m.reason
                }
                for m in scored[:5]
            ]
        }
        
        # Par famille
        for m in scored:
            family = m.market.get("family", "unknown")
            stats["by_family"][family] = stats["by_family"].get(family, 0) + 1
        
        # Par statut
        for m in scored:
            status = m.market.get("status", "unknown")
            stats["by_status"][status] = stats["by_status"].get(status, 0) + 1
        
        return stats


def analyze_match_with_smart_selector(home: str, away: str, league: str, 
                                     home_slug: str, away_slug: str,
                                     bookmaker_odds: Optional[Dict[str, float]] = None,
                                     selection_mode: str = "best") -> Dict[str, Any]:
    """
    Fonction wrapper pour utiliser le Smart Market Selector avec ORACXPRED.
    
    Args:
        home: Nom de l'équipe à domicile
        away: Nom de l'équipe à l'extérieur
        league: Nom de la ligue
        home_slug: Slug pour l'API
        away_slug: Slug pour l'API
        bookmaker_odds: Cotes du bookmaker
        selection_mode: Mode de sélection (weighted_random, best, pure_random)
    
    Returns:
        Dictionnaire avec le marché sélectionné et le consensus complet
    """
    from oracxpred_engine import OracxpredSystem
    
    # Initialiser le système
    system = OracxpredSystem()
    selector = SmartMarketSelector(selection_mode=selection_mode)
    
    # Analyser le match avec tous les marchés
    analysis = system.analyze_match(home, away, league, home_slug, away_slug, bookmaker_odds)
    
    # Sélectionner le meilleur marché
    consensus_results = analysis.get("consensus", [])
    selection = selector.select_market(consensus_results)
    
    # Statistiques
    stats = selector.get_market_statistics(consensus_results)
    
    return {
        "match": analysis.get("match"),
        "total_markets_analyzed": analysis.get("markets_analyzed"),
        "total_predictions": analysis.get("total_normalized_predictions"),
        "processing_time_ms": analysis.get("processing_time_ms"),
        "smart_selection": selection,
        "market_statistics": stats,
        "all_consensus": consensus_results
    }


if __name__ == "__main__":
    # Test du sélecteur
    import logging
    logging.basicConfig(level=logging.INFO)
    
    # Données de test
    test_consensus = [
        {
            "family": "1X2",
            "line": None,
            "status": "CONSENSUS_REACHED",
            "top_selection": "1",
            "consensus_probability": 0.55,
            "fair_odds": 1.82,
            "is_value_bet": False,
            "disagreement_std": 0.08,
            "confidence_interval": [0.45, 0.65],
            "contributing_providers": ["Patterno", "AI FIFA Guru", "ParityAI"],
            "effective_sample_size": 1.78
        },
        {
            "family": "BTTS",
            "line": None,
            "status": "CONSENSUS_REACHED",
            "top_selection": "YES",
            "consensus_probability": 0.71,
            "fair_odds": 1.41,
            "is_value_bet": False,
            "disagreement_std": 0.09,
            "confidence_interval": [0.62, 0.80],
            "contributing_providers": ["Patterno", "AI FIFA Guru", "ParityAI"],
            "effective_sample_size": 1.78
        },
        {
            "family": "TOTAL_GOALS",
            "line": 2.5,
            "status": "CONSENSUS_REACHED",
            "top_selection": "OVER",
            "consensus_probability": 0.58,
            "fair_odds": 1.72,
            "is_value_bet": True,
            "disagreement_std": 0.10,
            "confidence_interval": [0.49, 0.67],
            "contributing_providers": ["Patterno", "AI FIFA Guru", "FURY X1"],
            "effective_sample_size": 1.78
        },
        {
            "family": "HANDICAP",
            "line": -1.0,
            "status": "CONSENSUS_REACHED",
            "top_selection": "HOME",
            "consensus_probability": 0.62,
            "fair_odds": 1.61,
            "is_value_bet": True,
            "disagreement_std": 0.07,
            "confidence_interval": [0.52, 0.72],
            "contributing_providers": ["ParityAI", "FURY X1"],
            "effective_sample_size": 1.52
        }
    ]
    
    selector = SmartMarketSelector()
    
    print("=== Test Smart Market Selector ===")
    print("\n1. Sélection pondérée:")
    selection = selector.select_market(test_consensus)
    print(json.dumps(selection, indent=2, default=str))
    
    print("\n2. Statistiques:")
    stats = selector.get_market_statistics(test_consensus)
    print(json.dumps(stats, indent=2, default=str))
    
    print("\n3. 10 sélections pour voir la distribution:")
    selections = []
    for i in range(10):
        sel = selector.select_market(test_consensus)
        if sel:
            selections.append(sel["selected_market"]["family"])
    
    from collections import Counter
    distribution = Counter(selections)
    print("Distribution:", dict(distribution))
    
    from collections import Counter
    distribution = Counter(selections)
    print("Distribution:", dict(distribution))
