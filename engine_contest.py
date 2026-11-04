"""
Service de concours de moteurs d'IA prédicatifs
Enregistre les prédictions de chaque moteur et gère le leaderboard
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict, Optional
import json

logger = logging.getLogger(__name__)


class EngineContestService:
    """Service pour gérer le concours de moteurs de prédiction IA"""
    
    # Liste des moteurs enregistrés dans le concours
    REGISTERED_ENGINES = [
        "Patterno",
        "Score League IA",
        "AI FIFA Guru",
        "ParityAI",
        "FURY X1",
        "Pitch Oracle",
        "Score League Enhanced",
        "ORACXPRED/MASTER",
        "ORACXPRED_LOCAL"
    ]
    
    def __init__(self, db):
        self.db = db
        from models import EnginePick, EngineLeaderboard, EngineDuel
        self.EnginePick = EnginePick
        self.EngineLeaderboard = EngineLeaderboard
        self.EngineDuel = EngineDuel
    
    def register_prediction(self, match_id: str, engine_name: str, home_team: str, 
                           away_team: str, league: str, kickoff_time: datetime,
                           market: str, selection: str, line: Optional[float],
                           probability: float, fair_odds: Optional[float],
                           prediction_data: Optional[Dict] = None) -> bool:
        """
        Enregistre une prédiction pour un moteur
        
        Args:
            match_id: ID du match
            engine_name: Nom du moteur
            home_team: Équipe à domicile
            away_team: Équipe à l'extérieur
            league: Ligue
            kickoff_time: Heure du coup d'envoi
            market: Type de marché (1X2, TOTAL_GOALS, etc.)
            selection: Sélection prédite (home, away, over, etc.)
            line: Ligne pour over/under (ex: 2.5)
            probability: Probabilité (0.0 à 1.0)
            fair_odds: Cote juste
            prediction_data: Données complètes de la prédiction (JSON)
        
        Returns:
            True si enregistré avec succès, False sinon
        """
        try:
            # Vérifier que le moteur est enregistré
            if engine_name not in self.REGISTERED_ENGINES:
                logger.warning(f"Engine {engine_name} not in registered engines list")
                return False
            
            # Vérifier que le match n'a pas encore commencé
            if kickoff_time and kickoff_time < datetime.utcnow():
                logger.warning(f"Match {match_id} already started, rejecting prediction")
                return False
            
            # Vérifier si une prédiction existe déjà pour ce match et ce moteur
            existing = self.EnginePick.query.filter_by(
                match_id=match_id,
                engine_name=engine_name
            ).first()
            
            if existing:
                logger.info(f"Prediction already exists for {engine_name} on match {match_id}")
                return False
            
            # Créer la nouvelle prédiction
            pick = self.EnginePick(
                match_id=match_id,
                engine_name=engine_name,
                home_team=home_team,
                away_team=away_team,
                league=league,
                kickoff_time=kickoff_time,
                market=market,
                selection=selection,
                line=line,
                probability=probability,
                fair_odds=fair_odds,
                prediction_data=json.dumps(prediction_data) if prediction_data else None,
                status='pending'
            )
            
            self.db.session.add(pick)
            self.db.session.commit()
            
            logger.info(f"Registered prediction for {engine_name} on match {match_id}: {market} {selection}")
            return True
            
        except Exception as e:
            logger.error(f"Error registering prediction: {e}")
            self.db.session.rollback()
            return False
    
    def settle_pick(self, match_id: str, engine_name: str, 
                   home_score: int, away_score: int) -> Optional[str]:
        """
        Règle une prédiction après la fin du match
        
        Args:
            match_id: ID du match
            engine_name: Nom du moteur
            home_score: Score final domicile
            away_score: Score final extérieur
        
        Returns:
            Statut du règlement ('won', 'lost', 'void') ou None si erreur
        """
        try:
            # Récupérer la prédiction
            pick = self.EnginePick.query.filter_by(
                match_id=match_id,
                engine_name=engine_name,
                status='pending'
            ).first()
            
            if not pick:
                logger.warning(f"No pending pick found for {engine_name} on match {match_id}")
                return None
            
            # Calculer le résultat
            status = self._calculate_pick_status(pick, home_score, away_score)
            
            # Mettre à jour la prédiction
            pick.status = status
            pick.actual_home_score = home_score
            pick.actual_away_score = away_score
            pick.settled_at = datetime.utcnow()
            
            self.db.session.commit()
            
            logger.info(f"Settled pick for {engine_name} on match {match_id}: {status}")
            
            # Mettre à jour le leaderboard
            self._update_leaderboard(engine_name, pick.market, status)
            
            return status
            
        except Exception as e:
            logger.error(f"Error settling pick: {e}")
            self.db.session.rollback()
            return None
    
    def _calculate_pick_status(self, pick, home_score: int, away_score: int) -> str:
        """Calcule le statut d'une prédiction"""
        market = pick.market
        selection = pick.selection
        line = pick.line
        
        # 1X2
        if market == "1X2":
            if home_score > away_score:
                return "won" if selection == "home" else "lost"
            elif away_score > home_score:
                return "won" if selection == "away" else "lost"
            else:
                return "won" if selection == "draw" else "lost"
        
        # TOTAL_GOALS (Over/Under)
        elif market == "total de buts":
            total = home_score + away_score
            if line:
                if selection == "over":
                    return "won" if total > line else "lost"
                elif selection == "under":
                    return "won" if total < line else "lost"
            return "void"
        
        # BTTS
        elif market == "les deux marquent":
            both_scored = home_score > 0 and away_score > 0
            if selection == "yes":
                return "won" if both_scored else "lost"
            elif selection == "no":
                return "won" if not both_scored else "lost"
        
        # EXACT_SCORE
        elif market == "score exact":
            expected_score = selection.replace(":", "-")
            actual_score = f"{home_score}-{away_score}"
            return "won" if expected_score == actual_score else "lost"
        
        # Autres marchés - par défaut void
        return "void"
    
    def _update_leaderboard(self, engine_name: str, market: str, status: str):
        """Met à jour le leaderboard après un règlement"""
        try:
            # Récupérer ou créer l'entrée leaderboard (all_time)
            leaderboard = self.EngineLeaderboard.query.filter_by(
                engine_name=engine_name,
                period='all_time'
            ).first()
            
            if not leaderboard:
                leaderboard = self.EngineLeaderboard(
                    engine_name=engine_name,
                    period='all_time'
                )
                self.db.session.add(leaderboard)
            
            # Mettre à jour les statistiques selon le marché
            if market == "1X2":
                leaderboard.total_picks_1x2 += 1
                if status == "won":
                    leaderboard.won_picks_1x2 += 1
                elif status == "lost":
                    leaderboard.lost_picks_1x2 += 1
                elif status == "void":
                    leaderboard.void_picks_1x2 += 1
                
                # Calculer win_rate
                total = leaderboard.won_picks_1x2 + leaderboard.lost_picks_1x2
                leaderboard.win_rate_1x2 = (leaderboard.won_picks_1x2 / total * 100) if total > 0 else 0.0
            
            elif market == "score exact":
                leaderboard.total_picks_exact += 1
                if status == "won":
                    leaderboard.won_picks_exact += 1
                elif status == "lost":
                    leaderboard.lost_picks_exact += 1
                elif status == "void":
                    leaderboard.void_picks_exact += 1
                
                # Calculer exact_rate
                total = leaderboard.won_picks_exact + leaderboard.lost_picks_exact
                leaderboard.exact_rate = (leaderboard.won_picks_exact / total * 100) if total > 0 else 0.0
            
            # Statistiques globales
            leaderboard.total_picks += 1
            if status == "won":
                leaderboard.total_won += 1
            elif status == "lost":
                leaderboard.total_lost += 1
            
            total_global = leaderboard.total_won + leaderboard.total_lost
            leaderboard.overall_win_rate = (leaderboard.total_won / total_global * 100) if total_global > 0 else 0.0
            
            self.db.session.commit()
            
            # Mettre à jour le badge "En tête"
            self._update_top_performer_badge()
            
        except Exception as e:
            logger.error(f"Error updating leaderboard: {e}")
            self.db.session.rollback()
    
    def _update_top_performer_badge(self):
        """Met à jour le badge 'En tête' pour le meilleur moteur"""
        try:
            # Réinitialiser tous les badges
            self.EngineLeaderboard.query.update({
                'is_top_performer': False,
                'badge_reason': None
            })
            
            # Trouver le meilleur moteur (au moins 20 picks)
            top_performer = self.EngineLeaderboard.query.filter(
                self.EngineLeaderboard.period == 'all_time',
                self.EngineLeaderboard.total_picks >= 20
            ).order_by(
                self.EngineLeaderboard.overall_win_rate.desc()
            ).first()
            
            if top_performer:
                top_performer.is_top_performer = True
                top_performer.badge_reason = f"Meilleur taux de réussite: {top_performer.overall_win_rate:.1f}%"
            
            self.db.session.commit()
            
        except Exception as e:
            logger.error(f"Error updating top performer badge: {e}")
            self.db.session.rollback()
    
    def get_leaderboard(self, period: str = 'all_time') -> List[Dict]:
        """
        Récupère le leaderboard
        
        Args:
            period: 'all_time', 'daily', 'weekly', 'monthly'
        
        Returns:
            Liste des moteurs avec leurs statistiques
        """
        try:
            leaderboard = self.EngineLeaderboard.query.filter_by(period=period).order_by(
                self.EngineLeaderboard.overall_win_rate.desc()
            ).all()
            
            result = []
            for entry in leaderboard:
                result.append({
                    'engine_name': entry.engine_name,
                    'period': entry.period,
                    'total_picks_1x2': entry.total_picks_1x2,
                    'won_picks_1x2': entry.won_picks_1x2,
                    'lost_picks_1x2': entry.lost_picks_1x2,
                    'win_rate_1x2': entry.win_rate_1x2,
                    'total_picks_exact': entry.total_picks_exact,
                    'won_picks_exact': entry.won_picks_exact,
                    'exact_rate': entry.exact_rate,
                    'total_picks': entry.total_picks,
                    'total_won': entry.total_won,
                    'total_lost': entry.total_lost,
                    'overall_win_rate': entry.overall_win_rate,
                    'is_top_performer': entry.is_top_performer,
                    'badge_reason': entry.badge_reason,
                    'last_updated': entry.last_updated.isoformat() if entry.last_updated else None
                })
            
            return result
            
        except Exception as e:
            logger.error(f"Error getting leaderboard: {e}")
            return []
    
    def get_recent_duels(self, limit: int = 10) -> List[Dict]:
        """
        Récupère les duels récents entre moteurs
        
        Args:
            limit: Nombre de duels à retourner
        
        Returns:
            Liste des duels
        """
        try:
            duels = self.EngineDuel.query.order_by(
                self.EngineDuel.match_date.desc()
            ).limit(limit).all()
            
            result = []
            for duel in duels:
                result.append({
                    'match_id': duel.match_id,
                    'engine_1': duel.engine_1,
                    'engine_2': duel.engine_2,
                    'engine_1_pick': duel.engine_1_pick,
                    'engine_2_pick': duel.engine_2_pick,
                    'actual_result': duel.actual_result,
                    'actual_home_score': duel.actual_home_score,
                    'actual_away_score': duel.actual_away_score,
                    'winner': duel.winner,
                    'is_draw': duel.is_draw,
                    'match_date': duel.match_date.isoformat() if duel.match_date else None
                })
            
            return result
            
        except Exception as e:
            logger.error(f"Error getting recent duels: {e}")
            return []
    
    def create_duel(self, match_id: str, engine_1: str, engine_2: str,
                   engine_1_pick: str, engine_2_pick: str,
                   actual_result: str, home_score: int, away_score: int,
                   match_date: datetime) -> bool:
        """
        Crée un duel entre deux moteurs pour un match
        
        Args:
            match_id: ID du match
            engine_1: Premier moteur
            engine_2: Deuxième moteur
            engine_1_pick: Prédiction du premier moteur
            engine_2_pick: Prédiction du deuxième moteur
            actual_result: Résultat réel
            home_score: Score domicile
            away_score: Score extérieur
            match_date: Date du match
        
        Returns:
            True si créé avec succès
        """
        try:
            # Déterminer le vainqueur du duel
            winner = None
            is_draw = False
            
            if actual_result == engine_1_pick:
                winner = engine_1
            elif actual_result == engine_2_pick:
                winner = engine_2
            elif engine_1_pick == engine_2_pick:
                is_draw = True
                winner = engine_1 if actual_result == engine_1_pick else None
            
            duel = self.EngineDuel(
                match_id=match_id,
                engine_1=engine_1,
                engine_2=engine_2,
                engine_1_pick=engine_1_pick,
                engine_2_pick=engine_2_pick,
                actual_result=actual_result,
                actual_home_score=home_score,
                actual_away_score=away_score,
                winner=winner,
                is_draw=is_draw,
                match_date=match_date
            )
            
            self.db.session.add(duel)
            self.db.session.commit()
            
            logger.info(f"Created duel: {engine_1} vs {engine_2} - winner: {winner}")
            return True
            
        except Exception as e:
            logger.error(f"Error creating duel: {e}")
            self.db.session.rollback()
            return False
