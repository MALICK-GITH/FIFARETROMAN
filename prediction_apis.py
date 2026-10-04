#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Intégration des APIs de prédiction externes
FURY X1, AI FIFA Guru, ParityAI
"""
import requests
import os
from dotenv import load_dotenv

load_dotenv()

# Configuration des APIs
FURY_X1_API_URL = "https://fury-insight-api.lovable.app/api/public/v1/predict"
AI_FIFA_GURU_API_URL = "https://ai-fifa-guru.lovable.app/api/public/predict"
PARITY_AI_API_URL = "https://fifa-ai-trainer.lovable.app/api/public/predict"

FURY_X1_API_KEY = os.getenv("FURY_X1_API_KEY", "")


class PredictionAPIs:
    """Gestionnaire des APIs de prédiction externes"""

    def __init__(self):
        self.min_odds = 1.5  # Seuil minimum de cote

    def call_fury_x1(self, team1, team2, league, odds_data):
        """Appel API FURY X1"""
        try:
            headers = {
                'Content-Type': 'application/json'
            }
            
            # Si une clé est disponible, l'ajouter
            if FURY_X1_API_KEY:
                headers['x-api-key'] = FURY_X1_API_KEY

            payload = {
                "source": "oracxpred",
                "match": {
                    "O1": team1,
                    "O2": team2,
                    "L": league,
                    "CN": "World",
                    "CE": "World",
                    "E": odds_data if odds_data else []
                }
            }

            response = requests.post(FURY_X1_API_URL, json=payload, headers=headers, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('success'):
                    return self._normalize_fury_x1(data)
            return None
        except Exception as e:
            print(f"[FURY X1] Erreur: {e}")
            return None

    def call_ai_fifa_guru(self, team1, team2, league, odds_data):
        """Appel API AI FIFA Guru"""
        try:
            headers = {'Content-Type': 'application/json'}
            
            payload = {
                "league": league,
                "home": team1,
                "away": team2,
                "explain": True
            }

            response = requests.post(AI_FIFA_GURU_API_URL, json=payload, headers=headers, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('success'):
                    return self._normalize_ai_fifa_guru(data)
            return None
        except Exception as e:
            print(f"[AI FIFA Guru] Erreur: {e}")
            return None

    def call_parity_ai(self, team1, team2, league):
        """Appel API ParityAI"""
        try:
            params = {
                'home': team1,
                'away': team2,
                'league': league
            }

            response = requests.get(PARITY_AI_API_URL, params=params, timeout=10)
            
            if response.status_code == 200:
                data = response.json()
                if data.get('ok'):
                    return self._normalize_parity_ai(data)
            return None
        except Exception as e:
            print(f"[ParityAI] Erreur: {e}")
            return None

    def _normalize_fury_x1(self, data):
        """Normalise la réponse de FURY X1"""
        if not data.get('playablePicks'):
            return None
            
        picks = data['playablePicks']
        prediction = data.get('prediction', {})
        
        # Extraire les prédictions de base
        result = {
            'provider': 'FURY_X1',
            '1x2': self._extract_1x2_fury(picks, prediction),
            'totals': self._extract_totals_fury(picks, prediction),
            'btts': self._extract_btts_fury(picks, prediction),
            'correct_score': self._extract_correct_score_fury(prediction),
            'confidence': self._calculate_confidence_fury(picks, prediction)
        }
        
        return result

    def _normalize_ai_fifa_guru(self, data):
        """Normalise la réponse de AI FIFA Guru"""
        if not data.get('predictions'):
            return None
            
        pred = data['predictions'][0]
        markets = pred.get('markets', {})
        recommendation = pred.get('recommendation', {})
        
        result = {
            'provider': 'AI_FIFA_GURU',
            '1x2': self._extract_1x2_guru(markets, recommendation),
            'totals': self._extract_totals_guru(markets),
            'btts': self._extract_btts_guru(markets),
            'correct_score': self._extract_correct_score_guru(markets),
            'confidence': recommendation.get('confidenceScore', 0.5),
            'explanation': pred.get('explanation', '')
        }
        
        return result

    def _normalize_parity_ai(self, data):
        """Normalise la réponse de ParityAI"""
        prediction = data.get('prediction', {})
        result = prediction.get('result', {})
        total_goals = prediction.get('totalGoals', {})
        parity = prediction.get('parity', {})
        correct_score = prediction.get('correctScore', [])
        
        result = {
            'provider': 'PARITY_AI',
            '1x2': self._extract_1x2_parity(result),
            'totals': self._extract_totals_parity(total_goals),
            'btts': self._extract_btts_parity(result),
            'correct_score': self._extract_correct_score_parity(correct_score),
            'confidence': result.get('confidence', 0.5)
        }
        
        return result

    def _extract_1x2_fury(self, picks, prediction):
        """Extrait 1X2 depuis FURY X1"""
        # Chercher dans playablePicks
        for pick in picks:
            if '1X2' in pick.get('family', '').upper():
                return {
                    'home': pick.get('probability', 0),
                    'draw': 0,
                    'away': 0,
                    'pick': pick.get('selection', ''),
                    'fair_odds': pick.get('fairOdds', 0)
                }
        
        # Fallback sur prediction
        match_winner = prediction.get('1x2', {})
        if match_winner:
            return {
                'home': match_winner.get('home', 0),
                'draw': match_winner.get('draw', 0),
                'away': match_winner.get('away', 0),
                'pick': match_winner.get('pick', ''),
                'fair_odds': 0
            }
        
        return None

    def _extract_1x2_guru(self, markets, recommendation):
        """Extrait 1X2 depuis AI FIFA Guru"""
        match_winner = markets.get('matchWinner', {})
        return {
            'home': match_winner.get('home', 0),
            'draw': match_winner.get('draw', 0),
            'away': match_winner.get('away', 0),
            'pick': recommendation.get('pick', ''),
            'fair_odds': recommendation.get('fairOdds', 0)
        }

    def _extract_1x2_parity(self, result):
        """Extrait 1X2 depuis ParityAI"""
        probs = result.get('probabilities', {})
        return {
            'home': probs.get('home', 0),
            'draw': probs.get('draw', 0),
            'away': probs.get('away', 0),
            'pick': result.get('pick', ''),
            'fair_odds': 0
        }

    def _extract_totals_fury(self, picks, prediction):
        """Extrait Over/Under depuis FURY X1"""
        for pick in picks:
            if 'TOTAL' in pick.get('family', '').upper() or 'OVER' in pick.get('family', '').upper():
                line = pick.get('line', 2.5)
                return {
                    'line': line,
                    'over': pick.get('probability', 0),
                    'under': 1 - pick.get('probability', 0),
                    'pick': pick.get('selection', ''),
                    'fair_odds': pick.get('fairOdds', 0)
                }
        return None

    def _extract_totals_guru(self, markets):
        """Extrait Over/Under depuis AI FIFA Guru"""
        totals = markets.get('totals', [])
        if totals:
            line = totals[0].get('line', 2.5)
            return {
                'line': line,
                'over': totals[0].get('over', 0),
                'under': totals[0].get('under', 0),
                'pick': 'OVER' if totals[0].get('over', 0) > 0.5 else 'UNDER',
                'fair_odds': 0
            }
        return None

    def _extract_totals_parity(self, total_goals):
        """Extrait Over/Under depuis ParityAI"""
        lines = total_goals.get('lines', [])
        if lines:
            # Chercher la ligne 2.5
            for line_data in lines:
                if line_data.get('line') == 2.5:
                    return {
                        'line': 2.5,
                        'over': line_data.get('over', 0),
                        'under': line_data.get('under', 0),
                        'pick': line_data.get('pick', ''),
                        'fair_odds': 0
                    }
        return None

    def _extract_btts_fury(self, picks, prediction):
        """Extrait BTTS depuis FURY X1"""
        for pick in picks:
            if 'BTTS' in pick.get('family', '').upper():
                return {
                    'yes': pick.get('probability', 0),
                    'no': 1 - pick.get('probability', 0),
                    'pick': pick.get('selection', ''),
                    'fair_odds': pick.get('fairOdds', 0)
                }
        return None

    def _extract_btts_guru(self, markets):
        """Extrait BTTS depuis AI FIFA Guru"""
        btts = markets.get('bothTeamsToScore', {})
        return {
            'yes': btts.get('yes', 0),
            'no': btts.get('no', 0),
            'pick': 'YES' if btts.get('yes', 0) > 0.5 else 'NO',
            'fair_odds': 0
        }

    def _extract_btts_parity(self, result):
        """Extrait BTTS depuis ParityAI"""
        btts = result.get('bothTeamsToScore', {})
        return {
            'yes': btts.get('yes', 0),
            'no': btts.get('no', 0),
            'pick': 'YES' if btts.get('yes', 0) > 0.5 else 'NO',
            'fair_odds': 0
        }

    def _extract_correct_score_fury(self, prediction):
        """Extrait Score Exact depuis FURY X1"""
        exact_score = prediction.get('exactScore', {})
        if exact_score:
            return {
                'score': exact_score.get('mostLikely', '0-0'),
                'probability': exact_score.get('confidence', 0)
            }
        return None

    def _extract_correct_score_guru(self, markets):
        """Extrait Score Exact depuis AI FIFA Guru"""
        correct_scores = markets.get('correctScore', [])
        if correct_scores:
            return {
                'score': correct_scores[0].get('score', '0-0'),
                'probability': correct_scores[0].get('probability', 0)
            }
        return None

    def _extract_correct_score_parity(self, correct_scores):
        """Extrait Score Exact depuis ParityAI"""
        if correct_scores:
            return {
                'score': correct_scores[0].get('score', '0-0'),
                'probability': correct_scores[0].get('probability', 0)
            }
        return None

    def _calculate_confidence_fury(self, picks, prediction):
        """Calcule la confiance depuis FURY X1"""
        if not picks:
            return 0.5
        
        # Moyenne des confiances des picks
        confidences = [p.get('confidence', 0.5) for p in picks]
        return sum(confidences) / len(confidences) if confidences else 0.5

    def get_all_predictions(self, team1, team2, league, odds_data):
        """Récupère les prédictions de toutes les APIs"""
        predictions = {}
        
        # Appel FURY X1
        fury_pred = self.call_fury_x1(team1, team2, league, odds_data)
        if fury_pred:
            predictions['fury_x1'] = fury_pred
        
        # Appel AI FIFA Guru
        guru_pred = self.call_ai_fifa_guru(team1, team2, league, odds_data)
        if guru_pred:
            predictions['ai_fifa_guru'] = guru_pred
        
        # Appel ParityAI
        parity_pred = self.call_parity_ai(team1, team2, league)
        if parity_pred:
            predictions['parity_ai'] = parity_pred
        
        return predictions

    def create_consensus(self, predictions):
        """Crée un consensus entre toutes les prédictions"""
        if not predictions:
            return None
        
        consensus = {
            '1x2': self._consensus_1x2(predictions),
            'totals': self._consensus_totals(predictions),
            'btts': self._consensus_btts(predictions),
            'correct_score': self._consensus_correct_score(predictions),
            'overall_confidence': self._calculate_overall_confidence(predictions),
            'providers_count': len(predictions),
            'providers': list(predictions.keys())
        }
        
        return consensus

    def _consensus_1x2(self, predictions):
        """Consensus pour 1X2"""
        votes = {'home': 0, 'draw': 0, 'away': 0}
        total_confidence = 0
        
        for pred in predictions.values():
            x2 = pred.get('1x2')
            if x2:
                pick = x2.get('pick', '').upper()
                if pick == '1' or pick == 'HOME':
                    votes['home'] += 1
                elif pick == 'X' or pick == 'DRAW':
                    votes['draw'] += 1
                elif pick == '2' or pick == 'AWAY':
                    votes['away'] += 1
                total_confidence += pred.get('confidence', 0.5)
        
        # Déterminer le vainqueur du vote
        winner = max(votes, key=votes.get)
        
        return {
            'home': votes['home'],
            'draw': votes['draw'],
            'away': votes['away'],
            'winner': winner,
            'confidence': total_confidence / len(predictions) if predictions else 0,
            'fair_odds': self._calculate_fair_odds(winner, votes)
        }

    def _consensus_totals(self, predictions):
        """Consensus pour Over/Under"""
        over_votes = 0
        under_votes = 0
        total_confidence = 0
        
        for pred in predictions.values():
            totals = pred.get('totals')
            if totals:
                pick = totals.get('pick', '').upper()
                if pick == 'OVER':
                    over_votes += 1
                elif pick == 'UNDER':
                    under_votes += 1
                total_confidence += pred.get('confidence', 0.5)
        
        winner = 'OVER' if over_votes > under_votes else 'UNDER'
        
        return {
            'over': over_votes,
            'under': under_votes,
            'winner': winner,
            'confidence': total_confidence / len(predictions) if predictions else 0,
            'line': 2.5
        }

    def _consensus_btts(self, predictions):
        """Consensus pour BTTS"""
        yes_votes = 0
        no_votes = 0
        total_confidence = 0
        
        for pred in predictions.values():
            btts = pred.get('btts')
            if btts:
                pick = btts.get('pick', '').upper()
                if pick == 'YES':
                    yes_votes += 1
                elif pick == 'NO':
                    no_votes += 1
                total_confidence += pred.get('confidence', 0.5)
        
        winner = 'YES' if yes_votes > no_votes else 'NO'
        
        return {
            'yes': yes_votes,
            'no': no_votes,
            'winner': winner,
            'confidence': total_confidence / len(predictions) if predictions else 0
        }

    def _consensus_correct_score(self, predictions):
        """Consensus pour Score Exact"""
        scores = {}
        
        for pred in predictions.values():
            cs = pred.get('correct_score')
            if cs:
                score = cs.get('score', '0-0')
                scores[score] = scores.get(score, 0) + 1
        
        if scores:
            winner = max(scores, key=scores.get)
            return {
                'score': winner,
                'votes': scores[winner],
                'all_scores': scores
            }
        
        return None

    def _calculate_overall_confidence(self, predictions):
        """Calcule la confiance globale"""
        if not predictions:
            return 0
        
        confidences = [p.get('confidence', 0.5) for p in predictions.values()]
        return sum(confidences) / len(confidences)

    def _calculate_fair_odds(self, winner, votes):
        """Calcule la cote juste basée sur les votes"""
        total = sum(votes.values())
        if total == 0:
            return 0
        
        probability = votes[winner] / total
        if probability == 0:
            return 0
        
        fair_odds = 1 / probability
        
        # Filtrer les cotes < 1.5
        if fair_odds < self.min_odds:
            return self.min_odds
        
        return fair_odds

    def filter_by_min_odds(self, consensus):
        """Filtre le consensus par cote minimum"""
        if not consensus:
            return None
        
        filtered = {}
        
        # Filtrer 1X2
        if consensus.get('1x2'):
            fair_odds = consensus['1x2'].get('fair_odds', 0)
            if fair_odds >= self.min_odds:
                filtered['1x2'] = consensus['1x2']
        
        # Filtrer autres marchés si nécessaire
        filtered['totals'] = consensus.get('totals')
        filtered['btts'] = consensus.get('btts')
        filtered['correct_score'] = consensus.get('correct_score')
        filtered['overall_confidence'] = consensus.get('overall_confidence')
        filtered['providers_count'] = consensus.get('providers_count')
        filtered['providers'] = consensus.get('providers')
        
        return filtered if filtered else None
