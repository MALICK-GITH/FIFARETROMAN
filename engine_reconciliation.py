"""
Service de réconciliation automatique des prédictions de moteurs
Règle automatiquement les prédictions quand les matchs se terminent
"""

import logging
from datetime import datetime, timedelta
from typing import List, Dict

logger = logging.getLogger(__name__)


class EngineReconciliationService:
    """Service pour réconcilier automatiquement les prédictions avec les résultats"""
    
    def __init__(self, db):
        self.db = db
        from models import EnginePick, EngineDuel, CollectedMatch
        from engine_contest import EngineContestService
        self.EnginePick = EnginePick
        self.EngineDuel = EngineDuel
        self.CollectedMatch = CollectedMatch
        self.contest_service = EngineContestService(db)
    
    def reconcile_pending_picks(self) -> Dict[str, int]:
        """
        Réconcilie toutes les prédictions pending avec les résultats de matchs terminés
        
        Returns:
            Dictionnaire avec les statistiques de réconciliation
        """
        stats = {
            'total_pending': 0,
            'reconciled': 0,
            'failed': 0,
            'no_match_result': 0
        }
        
        try:
            # Récupérer toutes les prédictions pending
            pending_picks = self.EnginePick.query.filter_by(status='pending').all()
            stats['total_pending'] = len(pending_picks)
            
            logger.info(f"Starting reconciliation for {len(pending_picks)} pending picks")
            
            for pick in pending_picks:
                try:
                    # Chercher le résultat du match
                    match_result = self.CollectedMatch.query.filter_by(
                        unique_match_id=pick.match_id
                    ).first()
                    
                    if not match_result:
                        stats['no_match_result'] += 1
                        continue
                    
                    # Vérifier si le match est terminé
                    if match_result.statut != 'terminé':
                        continue
                    
                    # Règler la prédiction — un score absent n'est jamais un 0.
                    home_score = match_result.score_domicile
                    away_score = match_result.score_exterieur
                    if home_score is None or away_score is None:
                        stats['missing_score'] = stats.get('missing_score', 0) + 1
                        continue
                    
                    status = self.contest_service.settle_pick(
                        pick.match_id,
                        pick.engine_name,
                        home_score,
                        away_score
                    )
                    
                    if status:
                        stats['reconciled'] += 1
                    else:
                        stats['failed'] += 1
                    
                except Exception as e:
                    logger.error(f"Error reconciling pick {pick.id}: {e}")
                    stats['failed'] += 1
            
            logger.info(f"Reconciliation completed: {stats}")
            return stats
            
        except Exception as e:
            logger.error(f"Error in reconciliation process: {e}")
            return stats
    
    def create_engine_duels(self, match_id: str) -> int:
        """
        Crée des duels entre tous les moteurs pour un match donné
        
        Args:
            match_id: ID du match
        
        Returns:
            Nombre de duels créés
        """
        try:
            # Récupérer toutes les prédictions pour ce match
            picks = self.EnginePick.query.filter_by(match_id=match_id).all()
            
            if len(picks) < 2:
                return 0
            
            # Récupérer le résultat du match
            match_result = self.CollectedMatch.query.filter_by(
                unique_match_id=match_id
            ).first()
            
            if not match_result or match_result.statut != 'terminé':
                return 0
            
            home_score = match_result.score_domicile
            away_score = match_result.score_exterieur
            if home_score is None or away_score is None:
                return 0
            
            # Déterminer le résultat réel
            if home_score > away_score:
                actual_result = "home"
            elif away_score > home_score:
                actual_result = "away"
            else:
                actual_result = "draw"
            
            # Créer des duels entre chaque paire de moteurs
            duels_created = 0
            for i in range(len(picks)):
                for j in range(i + 1, len(picks)):
                    engine_1 = picks[i]
                    engine_2 = picks[j]
                    
                    # Vérifier si le duel existe déjà
                    existing = self.EngineDuel.query.filter_by(
                        match_id=match_id,
                        engine_1=engine_1.engine_name,
                        engine_2=engine_2.engine_name
                    ).first()
                    
                    if existing:
                        continue
                    
                    # Créer le duel
                    created = self.contest_service.create_duel(
                        match_id=match_id,
                        engine_1=engine_1.engine_name,
                        engine_2=engine_2.engine_name,
                        engine_1_pick=engine_1.selection,
                        engine_2_pick=engine_2.selection,
                        actual_result=actual_result,
                        home_score=home_score,
                        away_score=away_score,
                        match_date=engine_1.kickoff_time
                    )
                    
                    if created:
                        duels_created += 1
            
            logger.info(f"Created {duels_created} duels for match {match_id}")
            return duels_created
            
        except Exception as e:
            logger.error(f"Error creating engine duels: {e}")
            return 0
    
    def auto_reconcile_finished_matches(self, hours_back: int = 24) -> Dict[str, int]:
        """
        Réconcilie automatiquement tous les matchs terminés dans les dernières X heures
        
        Args:
            hours_back: Nombre d'heures à regarder en arrière
        
        Returns:
            Statistiques de réconciliation
        """
        stats = {
            'matches_checked': 0,
            'matches_reconciled': 0,
            'picks_reconciled': 0,
            'duels_created': 0
        }
        
        try:
            # Récupérer les matchs terminés dans les dernières X heures
            cutoff_time = datetime.utcnow() - timedelta(hours=hours_back)
            
            finished_matches = self.CollectedMatch.query.filter(
                self.CollectedMatch.statut == 'terminé',
                self.CollectedMatch.heure_fin >= cutoff_time
            ).all()
            
            stats['matches_checked'] = len(finished_matches)
            
            logger.info(f"Checking {len(finished_matches)} finished matches for reconciliation")
            
            for match in finished_matches:
                try:
                    # Réconcilier les prédictions
                    match_picks = self.EnginePick.query.filter_by(
                        match_id=match.unique_match_id,
                        status='pending'
                    ).all()
                    
                    if not match_picks:
                        continue
                    
                    home_score = match.score_domicile
                    away_score = match.score_exterieur
                    if home_score is None or away_score is None:
                        continue
                    
                    reconciled_count = 0
                    for pick in match_picks:
                        status = self.contest_service.settle_pick(
                            match.unique_match_id,
                            pick.engine_name,
                            home_score,
                            away_score
                        )
                        if status:
                            reconciled_count += 1
                    
                    if reconciled_count > 0:
                        stats['matches_reconciled'] += 1
                        stats['picks_reconciled'] += reconciled_count
                    
                    # Créer les duels
                    duels = self.create_engine_duels(match.unique_match_id)
                    stats['duels_created'] += duels
                    
                except Exception as e:
                    logger.error(f"Error reconciling match {match.unique_match_id}: {e}")
            
            logger.info(f"Auto-reconciliation completed: {stats}")
            return stats
            
        except Exception as e:
            logger.error(f"Error in auto-reconciliation: {e}")
            return stats
    
    def get_reconciliation_status(self) -> Dict:
        """
        Récupère le statut actuel de la réconciliation
        
        Returns:
            Statistiques sur les prédictions pending et réconciliées
        """
        try:
            pending_count = self.EnginePick.query.filter_by(status='pending').count()
            settled_count = self.EnginePick.query.filter(
                self.EnginePick.status.in_(['won', 'lost', 'void'])
            ).count()
            
            total = self.EnginePick.query.count()
            
            return {
                'total_picks': total,
                'pending_picks': pending_count,
                'settled_picks': settled_count,
                'settlement_rate': (settled_count / total * 100) if total > 0 else 0.0
            }
            
        except Exception as e:
            logger.error(f"Error getting reconciliation status: {e}")
            return {}
