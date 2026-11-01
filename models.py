from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
import json
import uuid
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=True)
    password = db.Column(db.String(255), nullable=False)
    profile_photo = db.Column(db.String(255), nullable=True)  # Chemin vers le fichier uploadé
    profile_photo_data = db.Column(db.LargeBinary, nullable=True)  # Binaire persistant, stocké dans la base
    profile_photo_mimetype = db.Column(db.String(80), nullable=True)
    is_admin = db.Column(db.Boolean, default=False)
    is_approved = db.Column(db.Boolean, default=True)  # Conservé pour compatibilité; l'approbation n'est plus requise
    is_active = db.Column(db.Boolean, default=True)  # Compte activé/désactivé par admin
    subscription_plan = db.Column(db.String(20), default='free')  # free, premium, vip (legacy)
    subscription_status = db.Column(db.String(20), default='inactive')  # inactive, active, expired (legacy)
    subscription_expires_at = db.Column(db.DateTime, nullable=True)  # Legacy
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_login_at = db.Column(db.DateTime, nullable=True)
    # Dernière requête authentifiée : l'app garde sa session 30 jours, donc
    # last_login_at seul ne dit pas si quelqu'un utilise encore son compte.
    last_seen_at = db.Column(db.DateTime, nullable=True)
    ip_address = db.Column(db.String(45), nullable=True)  # Pour traçabilité
    # Identifiant d'installation : deux comptes maximum par téléphone.
    device_key = db.Column(db.String(80), nullable=True, index=True)
    
    # ID unique immuable pour protection des données
    unique_id = db.Column(db.String(36), unique=True, nullable=True, index=True)  # UUID pour identification permanente (nullable au départ pour migration)

    def set_password(self, raw_password):
        """Stocke un mot de passe avec un hash résistant aux attaques hors ligne."""
        self.password = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        """Vérifie aussi les anciens mots de passe en clair et les migre au login."""
        if not raw_password or not self.password:
            return False
        stored = self.password
        if stored.startswith(('scrypt:', 'pbkdf2:')):
            try:
                return check_password_hash(stored, raw_password)
            except (ValueError, TypeError):
                return False
        if stored == raw_password:
            self.set_password(raw_password)
            return True
        return False

    def has_paid_access(self):
        """Les anciens abonnements ne donnent plus accès; seul l'admin est illimité."""
        if not self.is_active:
            return False
        return bool(self.is_admin)

    def get_active_subscription(self):
        """Récupère l'abonnement actif de l'utilisateur"""
        return UserSubscription.query.filter_by(
            user_id=self.id,
            is_active=True
        ).filter(
            UserSubscription.expires_at > datetime.utcnow()
        ).first()

    def get_plan_limits(self):
        """Récupère les limites du plan actif"""
        subscription = self.get_active_subscription()
        if subscription and subscription.plan:
            return {
                'predictions_per_day': subscription.plan.predictions_per_day,
                'plan_name': subscription.plan.name
            }
        return None

    def can_view_predictions(self):
        """Vérifie si l'utilisateur peut voir les prédictions"""
        if not self.is_active:
            return False
        if self.is_admin:
            return True
        trial = FreePredictionAccess.query.filter_by(user_id=self.id).first()
        if not trial:
            return True
        balance = PredictionCreditBalance.query.filter_by(user_id=self.id).first()
        return bool(balance and balance.credits > 0)
    
    def get_predictions_viewed_today(self):
        """Compte le nombre de prédictions consultées aujourd'hui"""
        today = datetime.utcnow().date()
        return PredictionConsultation.query.filter_by(
            user_id=self.id,
            consulted_on=today
        ).count()
    
    def can_view_more_predictions_today(self):
        """Compatibilité: les droits reposent désormais sur l'essai et les crédits."""
        return self.can_view_predictions()

    def __repr__(self) -> str:
        return f"<User {self.username}>"


class Prediction(db.Model):
    """Prédictions générées par l'IA pour les matchs"""
    __tablename__ = "predictions"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, nullable=False, index=True)  # ID du match depuis l'API
    team1 = db.Column(db.String(200), nullable=False)
    team2 = db.Column(db.String(200), nullable=False)
    league = db.Column(db.String(200), nullable=False)
    
    # Consensus et prédiction
    consensus_type = db.Column(db.String(50), nullable=False)  # 1X2 ou alternatif
    consensus_result = db.Column(db.Text, nullable=False)  # Résultat du consensus
    consensus_probability = db.Column(db.Float, nullable=False)  # Probabilité %
    confidence = db.Column(db.Float, nullable=False)  # Confiance en %
    
    # Cotes et action
    recommended_odd = db.Column(db.Float, nullable=True)  # Cote recommandée
    recommended_action = db.Column(db.String(100), nullable=False)  # MISE, PASSER, etc.
    
    # Votes des systèmes
    votes_statistique = db.Column(db.Boolean, default=False)
    votes_cotes = db.Column(db.Boolean, default=False)
    votes_simulation = db.Column(db.Boolean, default=False)
    votes_forme = db.Column(db.Boolean, default=False)
    
    # Statut
    is_valid = db.Column(db.Boolean, default=True)  # Admin peut invalider
    is_locked = db.Column(db.Boolean, default=False)  # Match verrouillé (commencé)
    invalidated_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # Admin qui a invalidé
    invalidated_at = db.Column(db.DateTime, nullable=True)
    
    # Métadonnées
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    extra_data = db.Column(db.Text, nullable=True)  # JSON pour données supplémentaires
    
    def to_dict(self):
        """Convertit la prédiction en dictionnaire"""
        return {
            'id': self.id,
            'match_id': self.match_id,
            'team1': self.team1,
            'team2': self.team2,
            'league': self.league,
            'consensus_type': self.consensus_type,
            'consensus_result': self.consensus_result,
            'consensus_probability': self.consensus_probability,
            'confidence': self.confidence,
            'recommended_odd': self.recommended_odd,
            'recommended_action': self.recommended_action,
            'is_valid': self.is_valid,
            'is_locked': self.is_locked,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }

    def __repr__(self) -> str:
        return f"<Prediction {self.match_id} - {self.team1} vs {self.team2}>"


class Alert(db.Model):
    """Alertes système pour anomalies"""
    __tablename__ = "alerts"

    id = db.Column(db.Integer, primary_key=True)
    alert_type = db.Column(db.String(50), nullable=False)  # low_confidence, odds_change, match_started, inconsistency
    severity = db.Column(db.String(20), default='warning')  # info, warning, error, critical
    message = db.Column(db.Text, nullable=False)
    prediction_id = db.Column(db.Integer, db.ForeignKey('predictions.id'), nullable=True)
    match_id = db.Column(db.Integer, nullable=True)
    
    # Statut
    is_acknowledged = db.Column(db.Boolean, default=False)  # Admin a-t-il vu ?
    acknowledged_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    acknowledged_at = db.Column(db.DateTime, nullable=True)
    
    # Métadonnées
    extra_data = db.Column(db.Text, nullable=True)  # JSON
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<Alert {self.alert_type} - {self.severity}>"


class AccessLog(db.Model):
    """Logs d'accès pour traçabilité des revenus"""
    __tablename__ = "access_logs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    action_type = db.Column(db.String(50), nullable=False)  # view_prediction, view_details, subscription_access
    match_id = db.Column(db.Integer, nullable=True)
    prediction_id = db.Column(db.Integer, db.ForeignKey('predictions.id'), nullable=True)
    subscription_plan = db.Column(db.String(20), nullable=True)  # Plan utilisé pour l'accès
    ip_address = db.Column(db.String(45), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    extra_data = db.Column(db.Text, nullable=True)  # JSON

    def __repr__(self) -> str:
        return f"<AccessLog {self.user_id} - {self.action_type}>"


class SystemLog(db.Model):
    """Logs système pour toutes les actions importantes"""
    __tablename__ = "system_logs"

    id = db.Column(db.Integer, primary_key=True)
    action_type = db.Column(db.String(50), nullable=False)  # login, prediction, admin_action, alert
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    message = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(20), default='info')  # info, warning, error, critical
    extra_data = db.Column(db.Text, nullable=True)  # JSON pour données supplémentaires (renommé de metadata car réservé SQLAlchemy)
    ip_address = db.Column(db.String(45), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<SystemLog {self.action_type} - {self.created_at}>"


class UserPresence(db.Model):
    """Temps d'utilisation agrégé par compte, jour et plateforme.

    Le client envoie un signe de vie toutes les minutes tant qu'il est visible ;
    le serveur additionne les écarts de moins de deux minutes, ce qui donne un
    temps réellement passé dans l'app ou sur le site sans stocker chaque pulsation.
    """
    __tablename__ = "user_presence"
    __table_args__ = (db.UniqueConstraint(
        'user_id', 'day', 'platform', name='uq_user_presence_day_platform'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    day = db.Column(db.Date, nullable=False, default=lambda: datetime.utcnow().date(), index=True)
    platform = db.Column(db.String(10), nullable=False, default='app')  # app ou web
    first_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    last_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    active_seconds = db.Column(db.Integer, nullable=False, default=0)
    # Nombre d'ouvertures distinctes : une pause de plus de deux minutes en
    # ouvre une nouvelle, ce qui répond à « combien de fois il est venu ».
    sessions = db.Column(db.Integer, nullable=False, default=0)
    pulses = db.Column(db.Integer, nullable=False, default=0)


# ========== MODÈLES D'ARCHIVAGE POUR MÉMOIRE IA ==========

class MatchArchive(db.Model):
    """Archive des matchs - Mémoire permanente pour l'IA"""
    __tablename__ = "matches_archive"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, unique=True, nullable=False, index=True)  # ID unique du match
    
    # Informations du match
    jeu = db.Column(db.String(50), nullable=False)  # FIFA / FC / eFootball
    mode = db.Column(db.String(50), nullable=True)  # 3v3, 4v4, 5v5, Rush, etc.
    ligue = db.Column(db.String(200), nullable=False)
    equipe_1 = db.Column(db.String(200), nullable=False)
    equipe_2 = db.Column(db.String(200), nullable=False)
    date_heure_match = db.Column(db.DateTime, nullable=False)
    
    # Cotes initiales (AVANT match)
    cote_1 = db.Column(db.Float, nullable=True)  # Cote équipe 1
    cote_X = db.Column(db.Float, nullable=True)  # Cote match nul
    cote_2 = db.Column(db.Float, nullable=True)  # Cote équipe 2
    
    # Résultats finaux (APRÈS match)
    score_final_equipe_1 = db.Column(db.Integer, nullable=True)
    score_final_equipe_2 = db.Column(db.Integer, nullable=True)
    resultat_reel = db.Column(db.String(50), nullable=True)  # 1, X, 2
    statut_final = db.Column(db.String(50), default='en_cours')  # terminé, annulé, en_cours
    
    # Horodatage et traçabilité
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    archived_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # Admin qui a archivé
    is_locked = db.Column(db.Boolean, default=False)  # Verrouillé après archivage complet
    
    # Métadonnées
    extra_data = db.Column(db.Text, nullable=True)  # JSON
    
    def __repr__(self) -> str:
        return f"<MatchArchive {self.match_id} - {self.equipe_1} vs {self.equipe_2}>"


class PredictionArchive(db.Model):
    """Archive des prédictions - Mémoire pour apprentissage IA"""
    __tablename__ = "predictions_archive"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey('matches_archive.match_id'), nullable=False, index=True)
    prediction_id = db.Column(db.Integer, db.ForeignKey('predictions.id'), nullable=True, index=True)
    
    # Données de prédiction (AVANT match)
    consensus_type = db.Column(db.String(50), nullable=False)  # 1X2 ou alternatif
    choix = db.Column(db.Text, nullable=False)  # Choix de la prédiction
    probabilite = db.Column(db.Float, nullable=False)  # Probabilité en %
    confiance = db.Column(db.Float, nullable=False)  # Confiance en %
    
    # Votes des modules
    vote_statistique = db.Column(db.Boolean, default=False)
    vote_cotes = db.Column(db.Boolean, default=False)
    vote_simulation = db.Column(db.Boolean, default=False)
    vote_forme = db.Column(db.Boolean, default=False)
    consensus = db.Column(db.Boolean, default=False)  # Consensus atteint ?
    
    # Résultat (APRÈS match)
    resultat_reel = db.Column(db.String(50), nullable=True)  # Résultat réel du match
    prediction_correcte = db.Column(db.Boolean, nullable=True)  # True/False/None
    ecart_probabilite = db.Column(db.Float, nullable=True)  # Écart entre probabilité et réalité
    
    # Horodatage
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)  # Date de la prédiction
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)  # Date de mise à jour
    finalized_at = db.Column(db.DateTime, nullable=True)  # Date de finalisation (après match)
    
    # Métadonnées
    extra_data = db.Column(db.Text, nullable=True)  # JSON
    
    def __repr__(self) -> str:
        return f"<PredictionArchive {self.match_id} - {self.choix}>"


class ModelPerformance(db.Model):
    """Performance du modèle IA - Statistiques pour ajustement"""
    __tablename__ = "model_performance"

    id = db.Column(db.Integer, primary_key=True)
    
    # Période d'analyse
    date_debut = db.Column(db.DateTime, nullable=False, index=True)
    date_fin = db.Column(db.DateTime, nullable=False, index=True)
    
    # Métriques globales
    total_predictions = db.Column(db.Integer, default=0)
    predictions_correctes = db.Column(db.Integer, default=0)
    taux_reussite = db.Column(db.Float, nullable=True)  # Taux de réussite en %
    
    # Métriques par module
    taux_reussite_statistique = db.Column(db.Float, nullable=True)
    taux_reussite_cotes = db.Column(db.Float, nullable=True)
    taux_reussite_simulation = db.Column(db.Float, nullable=True)
    taux_reussite_forme = db.Column(db.Float, nullable=True)
    taux_reussite_consensus = db.Column(db.Float, nullable=True)  # Quand consensus atteint
    
    # Métriques de confiance
    moyenne_confiance = db.Column(db.Float, nullable=True)
    moyenne_probabilite = db.Column(db.Float, nullable=True)
    ecart_moyen_probabilite = db.Column(db.Float, nullable=True)
    
    # Métriques par type
    taux_reussite_1x2 = db.Column(db.Float, nullable=True)
    taux_reussite_alternatifs = db.Column(db.Float, nullable=True)
    
    # Horodatage
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    # Métadonnées
    extra_data = db.Column(db.Text, nullable=True)  # JSON
    
    def __repr__(self) -> str:
        return f"<ModelPerformance {self.date_debut.date()} - {self.date_fin.date()} - {self.taux_reussite}%>"


class AnomalyLog(db.Model):
    """Logs d'anomalies détectées - Pour analyse et amélioration"""
    __tablename__ = "anomaly_logs"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.Integer, db.ForeignKey('matches_archive.match_id'), nullable=True, index=True)
    prediction_archive_id = db.Column(db.Integer, db.ForeignKey('predictions_archive.id'), nullable=True)
    
    # Type d'anomalie
    anomaly_type = db.Column(db.String(50), nullable=False, index=True)  # high_confidence, consensus_incoherent, odds_change, match_unlocked, etc.
    severity = db.Column(db.String(20), default='warning')  # info, warning, error, critical
    
    # Description
    description = db.Column(db.Text, nullable=False)
    detected_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    # Données contextuelles
    context_data = db.Column(db.Text, nullable=True)  # JSON avec données contextuelles
    
    # Statut
    is_resolved = db.Column(db.Boolean, default=False)
    resolved_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolution_notes = db.Column(db.Text, nullable=True)
    
    def __repr__(self) -> str:
        return f"<AnomalyLog {self.anomaly_type} - {self.match_id}>"


# ========== MODÈLES SYSTÈME ORACXPRED COMPLET ==========

class SubscriptionPlan(db.Model):
    """Plans d'abonnement dynamiques créés par l'admin"""
    __tablename__ = "subscription_plans"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)  # Nom du plan
    description = db.Column(db.Text, nullable=True)
    
    # Limites du plan
    predictions_per_day = db.Column(db.Integer, nullable=False, default=3)  # Nombre de prédictions par jour
    duration_days = db.Column(db.Integer, nullable=False)  # Durée en jours (7, 30, etc.)
    duration_type = db.Column(db.String(20), nullable=False)  # 'week', 'month', 'long'
    
    # Tarif
    price_fcfa = db.Column(db.Float, nullable=False)  # Prix en FCFA
    
    # Statut
    is_active = db.Column(db.Boolean, default=True)  # Plan actif ou non
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)  # Admin créateur
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def __repr__(self) -> str:
        return f"<SubscriptionPlan {self.name} - {self.predictions_per_day}/jour - {self.price_fcfa} FCFA>"


class UserSubscription(db.Model):
    """Abonnements actifs des utilisateurs"""
    __tablename__ = "user_subscriptions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('subscription_plans.id'), nullable=False)
    
    # Dates
    start_date = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False)
    
    # Statut
    is_active = db.Column(db.Boolean, default=True)
    auto_renew = db.Column(db.Boolean, default=False)
    
    # Métadonnées
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    extra_data = db.Column(db.Text, nullable=True)  # JSON
    
    # Relation
    plan = db.relationship('SubscriptionPlan', backref='subscriptions')
    
    def is_expired(self):
        """Vérifie si l'abonnement est expiré"""
        return datetime.utcnow() > self.expires_at
    
    def __repr__(self) -> str:
        return f"<UserSubscription user:{self.user_id} plan:{self.plan_id} expires:{self.expires_at}>"


class UserPredictionAccess(db.Model):
    """Suivi des accès aux prédictions par utilisateur (limitation par plan)"""
    __tablename__ = "user_prediction_access"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    prediction_id = db.Column(db.Integer, db.ForeignKey('predictions.id'), nullable=False, index=True)
    access_date = db.Column(db.Date, nullable=False, default=datetime.utcnow, index=True)  # Date d'accès (pour compter par jour)
    accessed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    
    def __repr__(self) -> str:
        return f"<UserPredictionAccess user:{self.user_id} prediction:{self.prediction_id}>"


class PredictionConsultation(db.Model):
    """Un match dont la prédiction a réellement été affichée à l'utilisateur ce jour."""
    __tablename__ = "prediction_consultations"
    __table_args__ = (db.UniqueConstraint(
        "user_id", "match_id", "consulted_on",
        name="uq_prediction_consultation_user_match_day",
    ),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    consulted_on = db.Column(db.Date, nullable=False, default=lambda: datetime.utcnow().date(), index=True)
    consulted_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)

    def __repr__(self) -> str:
        return f"<PredictionConsultation user:{self.user_id} match:{self.match_id} day:{self.consulted_on}>"


class FreePredictionAccess(db.Model):
    """Une prédiction gratuite à vie par compte; l'admin peut réinitialiser l'accès."""
    __tablename__ = "free_prediction_access"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True, index=True)
    match_id = db.Column(db.String(80), nullable=False)
    # Un seul essai par téléphone : l'index unique bloque le 2e compte.
    device_key = db.Column(db.String(80), nullable=True, unique=True, index=True)
    accessed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class RegistrationAttempt(db.Model):
    """Inscription refusée par la limite par téléphone ou par IP."""
    __tablename__ = "registration_attempts"

    id = db.Column(db.Integer, primary_key=True)
    device_key = db.Column(db.String(80), nullable=True, index=True)
    ip_address = db.Column(db.String(64), nullable=True, index=True)
    username = db.Column(db.String(80), nullable=True)
    reason = db.Column(db.String(20), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class PredictionCreditBalance(db.Model):
    """Solde de prédictions prépayées attribué par l'administrateur."""
    __tablename__ = "prediction_credit_balances"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True, index=True)
    credits = db.Column(db.Integer, nullable=False, default=0)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class PredictionCreditTransaction(db.Model):
    """Historique des crédits ajoutés et des prédictions consommées."""
    __tablename__ = "prediction_credit_transactions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    amount = db.Column(db.Integer, nullable=False)  # Positif pour achat, -1 à chaque prédiction
    reason = db.Column(db.String(40), nullable=False)
    match_id = db.Column(db.String(80), nullable=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class CreditPredictionAccess(db.Model):
    """Évite de débiter de nouveau un utilisateur qui rouvre la même prédiction."""
    __tablename__ = "credit_prediction_access"
    __table_args__ = (db.UniqueConstraint('user_id', 'match_id', name='uq_credit_prediction_user_match'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    match_id = db.Column(db.String(80), nullable=False)
    accessed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class PendingCoupon(db.Model):
    """Server-side coupon draft; picks must not be exposed before confirmation."""
    __tablename__ = "pending_coupons"

    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(96), nullable=False, unique=True, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    payload = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class TrackingMatchResult(db.Model):
    """Latest known 888Starz match state used to settle tracked selections."""
    __tablename__ = "tracking_match_results"

    match_id = db.Column(db.String(80), primary_key=True)
    home = db.Column(db.String(200), nullable=False)
    away = db.Column(db.String(200), nullable=False)
    league = db.Column(db.String(200), nullable=False, default="Football virtuel")
    kickoff = db.Column(db.DateTime, nullable=True, index=True)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    finished = db.Column(db.Boolean, nullable=False, default=False, index=True)
    finish_marker = db.Column(db.String(160), nullable=True)  # Preuve explicite de fin ; NULL = jamais prouvé
    finish_observed_at = db.Column(db.DateTime, nullable=True)
    source_payload_hash = db.Column(db.String(64), nullable=True)
    last_seen_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class TrackingMatchObservation(db.Model):
    """Append-only snapshots whenever 888Starz changes a tracked match score/state."""
    __tablename__ = "tracking_match_observations"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    state = db.Column(db.String(24), nullable=False)
    source = db.Column(db.String(32), nullable=False, default="888Starz")
    observed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class UserMatchFollow(db.Model):
    """A player's private watchlist entry for a match without a coupon pick."""
    __tablename__ = "user_match_follows"
    __table_args__ = (db.UniqueConstraint("user_id", "match_id", name="uq_user_match_follow"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    home = db.Column(db.String(200), nullable=False)
    away = db.Column(db.String(200), nullable=False)
    league = db.Column(db.String(200), nullable=False, default="Football virtuel")
    kickoff = db.Column(db.DateTime, nullable=True, index=True)
    odds_snapshot = db.Column(db.Text, nullable=True)
    logos_snapshot = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class TrackingCoupon(db.Model):
    """Coupon history used by the tracking dashboard and share page."""
    __tablename__ = "tracking_coupons"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True, index=True)
    market = db.Column(db.String(80), nullable=False, default="Automatique")
    match_count = db.Column(db.Integer, nullable=False, default=0)
    total_odds = db.Column(db.Float, nullable=True)
    avg_probability = db.Column(db.Float, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class TrackedPrediction(db.Model):
    """One automatic pick or one pick attached to a persisted coupon."""
    __tablename__ = "tracked_predictions"

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    home = db.Column(db.String(200), nullable=False)
    away = db.Column(db.String(200), nullable=False)
    league = db.Column(db.String(200), nullable=False, default="Football virtuel", index=True)
    kickoff = db.Column(db.DateTime, nullable=True, index=True)
    market = db.Column(db.String(80), nullable=False)
    market_key = db.Column(db.String(24), nullable=False)
    selection = db.Column(db.String(120), nullable=False)
    side = db.Column(db.String(24), nullable=True)
    line = db.Column(db.Float, nullable=True)
    probability = db.Column(db.Float, nullable=False, default=0)
    fair_odds = db.Column(db.Float, nullable=True)
    book_odds = db.Column(db.Float, nullable=True)
    confidence = db.Column(db.Float, nullable=True)
    odds_snapshot = db.Column(db.Text, nullable=True)
    market_quote_snapshot = db.Column(db.Text, nullable=True)
    logos_snapshot = db.Column(db.Text, nullable=True)
    provider_count = db.Column(db.Integer, nullable=True)
    provider_total = db.Column(db.Integer, nullable=True)
    engine = db.Column(db.String(40), nullable=False, default="consensus-v1")
    source = db.Column(db.String(20), nullable=False, default="auto", index=True)
    status = db.Column(db.String(20), nullable=False, default="pending", index=True)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    settled_at = db.Column(db.DateTime, nullable=True)
    snapshot_version = db.Column(db.Integer, nullable=False, default=1)
    snapshot_hash = db.Column(db.String(64), nullable=True)
    rule_version = db.Column(db.String(32), nullable=True)
    settled_by = db.Column(db.String(32), nullable=True)
    coupon_id = db.Column(db.Integer, db.ForeignKey("tracking_coupons.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    coupon = db.relationship("TrackingCoupon", backref=db.backref("picks", lazy="dynamic"))


class TrackingSyncState(db.Model):
    """Small cursor so each sync analyzes only a few new fixtures at a time."""
    __tablename__ = "tracking_sync_state"

    key = db.Column(db.String(40), primary_key=True)
    value = db.Column(db.String(120), nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


class Notification(db.Model):
    """Système de notifications (globale ou ciblée)"""
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    
    # Destinataire
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)  # None = notification globale
    is_global = db.Column(db.Boolean, default=False)  # Notification pour tous les utilisateurs
    
    # Contenu
    title = db.Column(db.String(200), nullable=False)
    message = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), default='normal')  # low, normal, high, urgent
    notification_type = db.Column(db.String(50), default='info')  # info, warning, success, error
    
    # Affichage
    display_duration = db.Column(db.Integer, default=5000)  # Durée d'affichage en ms
    is_read = db.Column(db.Boolean, default=False)
    read_at = db.Column(db.DateTime, nullable=True)
    
    # Expiration
    expires_at = db.Column(db.DateTime, nullable=True)  # Date d'expiration de la notification
    
    # Créateur
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)  # Admin créateur
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    # Canaux (prêt pour extension Telegram/WhatsApp)
    channels = db.Column(db.Text, nullable=True)  # JSON: ['internal', 'telegram', 'whatsapp']
    
    def __repr__(self) -> str:
        return f"<Notification {self.title} - {'global' if self.is_global else f'user:{self.user_id}'}>"


class NotificationRead(db.Model):
    """Per-user read receipt for a shared announcement."""
    __tablename__ = "notification_reads"
    __table_args__ = (db.UniqueConstraint('notification_id', 'user_id', name='uq_notification_read_user'),)

    id = db.Column(db.Integer, primary_key=True)
    notification_id = db.Column(db.Integer, db.ForeignKey('notifications.id'), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    read_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class PushDevice(db.Model):
    """Appareils mobiles enregistrés pour les futures notifications push."""
    __tablename__ = "push_devices"
    __table_args__ = (db.UniqueConstraint('token', name='uq_push_device_token'),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    token = db.Column(db.String(512), nullable=False)
    platform = db.Column(db.String(20), nullable=False, default='android')
    device_name = db.Column(db.String(120), nullable=True)
    app_version = db.Column(db.String(40), nullable=True)
    app_version_code = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)


PUSH_PREFERENCE_KEYS = ('coupon_results', 'credits', 'analyses', 'kickoffs',
                        'match_results', 'announcements')


class PushPreference(db.Model):
    """Préférences d'alertes push par utilisateur (true = alertes activées)."""
    __tablename__ = "push_preferences"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, unique=True, index=True)
    coupon_results = db.Column(db.Boolean, nullable=False, default=True)
    credits = db.Column(db.Boolean, nullable=False, default=True)
    analyses = db.Column(db.Boolean, nullable=False, default=True)
    kickoffs = db.Column(db.Boolean, nullable=False, default=True)
    match_results = db.Column(db.Boolean, nullable=False, default=True)
    announcements = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, onupdate=datetime.utcnow)

    def as_dict(self):
        return {key: bool(getattr(self, key, True)) for key in PUSH_PREFERENCE_KEYS}


class PushDeliveryLog(db.Model):
    """Journal des envois FCM pour l'observabilité administrateur."""
    __tablename__ = "push_delivery_logs"

    id = db.Column(db.Integer, primary_key=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)
    kind = db.Column(db.String(20), nullable=False, default='push')
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    title = db.Column(db.String(200), nullable=True)
    route = db.Column(db.String(80), nullable=True)
    channel = db.Column(db.String(40), nullable=True)
    dedupe_key = db.Column(db.String(160), nullable=True)
    attempted = db.Column(db.Integer, nullable=False, default=0)
    sent = db.Column(db.Integer, nullable=False, default=0)
    failed = db.Column(db.Integer, nullable=False, default=0)
    removed_tokens = db.Column(db.Integer, nullable=False, default=0)
    errors = db.Column(db.String(300), nullable=True)
    reason = db.Column(db.String(255), nullable=True)

    def as_dict(self):
        return {
            'id': self.id,
            'created_at': self.created_at.isoformat() + 'Z' if self.created_at else None,
            'kind': self.kind,
            'user_id': self.user_id,
            'title': self.title,
            'route': self.route,
            'channel': self.channel,
            'dedupe_key': self.dedupe_key,
            'attempted': self.attempted,
            'sent': self.sent,
            'failed': self.failed,
            'removed_tokens': self.removed_tokens,
            'errors': self.errors,
            'reason': self.reason,
        }


class PushEvent(db.Model):
    """Événement déjà notifié à un utilisateur : garantit une seule alerte par résultat."""
    __tablename__ = "push_events"
    __table_args__ = (db.UniqueConstraint("user_id", "event_key", name="uq_push_event_user_key"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'),
                        nullable=False, index=True)
    event_key = db.Column(db.String(200), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class PersistentSession(db.Model):
    """Sessions persistantes pour reconnexion automatique après redémarrage serveur"""
    __tablename__ = "persistent_sessions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    session_token = db.Column(db.String(255), unique=True, nullable=False, index=True)  # Token unique pour la session
    session_data = db.Column(db.Text, nullable=True)  # JSON avec données de session
    
    # Expiration
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    last_activity = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Métadonnées
    ip_address = db.Column(db.String(45), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    def is_expired(self):
        """Vérifie si la session est expirée"""
        return datetime.utcnow() > self.expires_at
    
    def __repr__(self) -> str:
        return f"<PersistentSession user:{self.user_id} expires:{self.expires_at}>"


class BackupLog(db.Model):
    """Logs des sauvegardes automatiques"""
    __tablename__ = "backup_logs"

    id = db.Column(db.Integer, primary_key=True)
    backup_type = db.Column(db.String(20), nullable=False)  # 'daily', 'weekly', 'manual'
    backup_path = db.Column(db.String(500), nullable=False)  # Chemin du fichier de sauvegarde
    file_size = db.Column(db.BigInteger, nullable=True)  # Taille en octets
    
    # Statut
    status = db.Column(db.String(20), default='success')  # success, failed, partial
    error_message = db.Column(db.Text, nullable=True)
    
    # Métadonnées
    tables_backed_up = db.Column(db.Text, nullable=True)  # JSON avec liste des tables
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True)  # Admin si manuel
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    def __repr__(self) -> str:
        return f"<BackupLog {self.backup_type} - {self.status} - {self.created_at}>"


class PredictionSchedule(db.Model):
    """Planification des prédictions par l'admin"""
    __tablename__ = "prediction_schedules"

    id = db.Column(db.Integer, primary_key=True)
    
    # Configuration
    predictions_per_day = db.Column(db.Integer, nullable=False, default=3)
    publication_times = db.Column(db.Text, nullable=True)  # JSON avec heures de publication ["08:00", "14:00", "20:00"]
    publication_delays = db.Column(db.Text, nullable=True)  # JSON avec délais en minutes
    
    # Statut
    is_active = db.Column(db.Boolean, default=True)
    
    # Métadonnées
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def __repr__(self) -> str:
        return f"<PredictionSchedule {self.predictions_per_day}/jour - {'active' if self.is_active else 'inactive'}>"


# ========== SYSTÈME DE COLLECTE DES MATCHS EN TEMPS RÉEL ==========

class CollectedMatch(db.Model):
    """Matchs collectés en temps réel - Base de données vivante pour ORACXPRED"""
    __tablename__ = "collected_matches"

    id = db.Column(db.Integer, primary_key=True)
    
    # Identification unique
    unique_match_id = db.Column(db.String(100), unique=True, nullable=False, index=True)  # ID unique externe
    
    # Informations du match
    jeu = db.Column(db.String(50), nullable=False)  # FIFA / eFootball / FC
    equipe_domicile = db.Column(db.String(200), nullable=False)
    equipe_exterieur = db.Column(db.String(200), nullable=False)
    
    # Horodatage
    heure_debut = db.Column(db.DateTime, nullable=False)
    heure_fin = db.Column(db.DateTime, nullable=True)
    timestamp_enregistrement = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    # Scores et résultats
    score_domicile = db.Column(db.Integer, nullable=True)
    score_exterieur = db.Column(db.Integer, nullable=True)
    equipe_gagnante = db.Column(db.String(200), nullable=True)  # Nom de l'équipe gagnante ou "Match nul"
    
    # Statut du match
    statut = db.Column(db.String(20), default='en_attente')  # en_attente, en_cours, termine, annule
    
    # Métadonnées de collecte
    source_donnees = db.Column(db.String(100), nullable=True)  # API, scraper, simulé
    collecte_par = db.Column(db.String(50), default='systeme_auto')  # système_auto, admin
    
    # Traçabilité
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    
    def to_dict(self):
        """Convertit le match collecté en dictionnaire pour l'API"""
        return {
            'id': self.id,
            'unique_match_id': self.unique_match_id,
            'jeu': self.jeu,
            'equipe_domicile': self.equipe_domicile,
            'equipe_exterieur': self.equipe_exterieur,
            'heure_debut': self.heure_debut.isoformat() if self.heure_debut else None,
            'heure_fin': self.heure_fin.isoformat() if self.heure_fin else None,
            'timestamp_enregistrement': self.timestamp_enregistrement.isoformat() if self.timestamp_enregistrement else None,
            'score_domicile': self.score_domicile,
            'score_exterieur': self.score_exterieur,
            'equipe_gagnante': self.equipe_gagnante,
            'statut': self.statut,
            'source_donnees': self.source_donnees,
            'collecte_par': self.collecte_par,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }
    
    def determine_gagnant(self):
        """Détermine l'équipe gagnante basé sur le score"""
        if self.score_domicile is None or self.score_exterieur is None:
            return None
        
        if self.score_domicile > self.score_exterieur:
            return self.equipe_domicile
        elif self.score_exterieur > self.score_domicile:
            return self.equipe_exterieur
        else:
            return "Match nul"
    
    def __repr__(self) -> str:
        return f"<CollectedMatch {self.unique_match_id} - {self.equipe_domicile} vs {self.equipe_exterieur} - {self.statut}>"


class MatchCollectionLog(db.Model):
    """Logs du système de collecte pour monitoring et debugging"""
    __tablename__ = "match_collection_logs"

    id = db.Column(db.Integer, primary_key=True)
    
    # Action de collecte
    action_type = db.Column(db.String(50), nullable=False)  # detection_start, detection_end, collecte_success, erreur
    match_id = db.Column(db.String(100), nullable=True, index=True)  # Référence au unique_match_id
    
    # Description
    message = db.Column(db.Text, nullable=False)
    severity = db.Column(db.String(20), default='info')  # info, warning, error, critical
    
    # Métadonnées
    source_donnees = db.Column(db.String(100), nullable=True)
    temps_execution = db.Column(db.Float, nullable=True)  # Temps d'exécution en secondes
    extra_data = db.Column(db.Text, nullable=True)  # JSON pour données supplémentaires
    
    # Horodatage
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)


# ========== CONCOURS DE MOTEURS D'IA (AI ENGINE CONTEST) ==========

class EnginePick(db.Model):
    """Prédictions enregistrées pour chaque moteur de prédiction IA"""
    __tablename__ = "engine_picks"
    __table_args__ = (db.UniqueConstraint('match_id', 'engine_name', name='uq_engine_pick_match_engine'),)

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)  # ID du match
    engine_name = db.Column(db.String(50), nullable=False, index=True)  # Nom du moteur (ex: "ORACXPRED", "MASTER", "Patterno")
    
    # Informations du match
    home_team = db.Column(db.String(200), nullable=False)
    away_team = db.Column(db.String(200), nullable=False)
    league = db.Column(db.String(200), nullable=False)
    kickoff_time = db.Column(db.DateTime, nullable=False, index=True)
    
    # Prédiction
    market = db.Column(db.String(50), nullable=False)  # 1X2, TOTAL_GOALS, BTTS, EXACT_SCORE, etc.
    selection = db.Column(db.String(50), nullable=False)  # home, away, draw, over, under, yes, no, 2-1, etc.
    line = db.Column(db.Float, nullable=True)  # Pour les over/under (ex: 2.5)
    probability = db.Column(db.Float, nullable=False)  # Probabilité de la prédiction (0.0 à 1.0)
    fair_odds = db.Column(db.Float, nullable=True)  # Cote juste calculée
    
    # Résultat (rempli après le match)
    status = db.Column(db.String(20), default='pending', index=True)  # pending, won, lost, void
    actual_home_score = db.Column(db.Integer, nullable=True)
    actual_away_score = db.Column(db.Integer, nullable=True)
    settled_at = db.Column(db.DateTime, nullable=True)
    
    # Métadonnées
    prediction_data = db.Column(db.Text, nullable=True)  # JSON avec données complètes de la prédiction
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False, index=True)
    
    def __repr__(self):
        return f"<EnginePick {self.engine_name} - {self.match_id} - {self.status}>"


class EngineLeaderboard(db.Model):
    """Statistiques agrégées pour chaque moteur de prédiction"""
    __tablename__ = "engine_leaderboard"
    __table_args__ = (db.UniqueConstraint('engine_name', 'period', name='uq_leaderboard_engine_period'),)

    id = db.Column(db.Integer, primary_key=True)
    engine_name = db.Column(db.String(50), nullable=False, index=True)
    period = db.Column(db.String(20), nullable=False, index=True)  # all_time, daily, weekly, monthly
    
    # Statistiques 1X2
    total_picks_1x2 = db.Column(db.Integer, default=0)
    won_picks_1x2 = db.Column(db.Integer, default=0)
    lost_picks_1x2 = db.Column(db.Integer, default=0)
    void_picks_1x2 = db.Column(db.Integer, default=0)
    win_rate_1x2 = db.Column(db.Float, default=0.0)  # winRate = won / (won + lost) * 100
    
    # Statistiques Score Exact
    total_picks_exact = db.Column(db.Integer, default=0)
    won_picks_exact = db.Column(db.Integer, default=0)
    lost_picks_exact = db.Column(db.Integer, default=0)
    void_picks_exact = db.Column(db.Integer, default=0)
    exact_rate = db.Column(db.Float, default=0.0)  # exactRate = won / (won + lost) * 100
    
    # Statistiques globales
    total_picks = db.Column(db.Integer, default=0)
    total_won = db.Column(db.Integer, default=0)
    total_lost = db.Column(db.Integer, default=0)
    overall_win_rate = db.Column(db.Float, default=0.0)
    
    # Badges
    is_top_performer = db.Column(db.Boolean, default=False)  # Badge "En tête"
    badge_reason = db.Column(db.String(200), nullable=True)  # Raison du badge
    
    # Métadonnées
    last_updated = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def __repr__(self):
        return f"<EngineLeaderboard {self.engine_name} - {self.period} - {self.overall_win_rate:.1f}%>"


class EngineDuel(db.Model):
    """Historique des duels entre moteurs match par match"""
    __tablename__ = "engine_duels"
    __table_args__ = (db.UniqueConstraint('match_id', 'engine_1', 'engine_2', name='uq_duel_match_engines'),)

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    engine_1 = db.Column(db.String(50), nullable=False, index=True)
    engine_2 = db.Column(db.String(50), nullable=False, index=True)
    
    # Prédictions des deux moteurs
    engine_1_pick = db.Column(db.String(50), nullable=False)
    engine_2_pick = db.Column(db.String(50), nullable=False)
    
    # Résultat réel
    actual_result = db.Column(db.String(50), nullable=False)  # home, away, draw, score
    actual_home_score = db.Column(db.Integer, nullable=True)
    actual_away_score = db.Column(db.Integer, nullable=True)
    
    # Vainqueur du duel
    winner = db.Column(db.String(50), nullable=True)  # engine_1, engine_2, draw, none
    is_draw = db.Column(db.Boolean, default=False)
    
    # Métadonnées
    match_date = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    
    def __repr__(self):
        return f"<EngineDuel {self.engine_1} vs {self.engine_2} - {self.winner}>"
    
    def __repr__(self) -> str:
        return f"<MatchCollectionLog {self.action_type} - {self.match_id} - {self.severity}>"


# ---------------------------------------------------------------------------
# VERITAS — vérification des prédictions
# Tables additives : aucune donnée existante n'est supprimée ni réécrite.
# ---------------------------------------------------------------------------


class VeritasResultSource(db.Model):
    """Preuve brute d'un résultat, une ligne par payload observé."""
    __tablename__ = "veritas_result_sources"
    __table_args__ = (db.UniqueConstraint("match_id", "source", "payload_hash",
                                          name="uq_veritas_source_payload"),)

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    source = db.Column(db.String(32), nullable=False, default="888Starz")
    payload_hash = db.Column(db.String(64), nullable=False)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    evidence = db.Column(db.Text, nullable=True)  # JSON : marqueurs de fin retenus
    observed_at = db.Column(db.DateTime, nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class VeritasSettlement(db.Model):
    """Règlement append-only : jamais modifié, jamais supprimé."""
    __tablename__ = "veritas_settlements"
    __table_args__ = (db.UniqueConstraint("prediction_id", "settlement_key",
                                          name="uq_veritas_settlement_once"),)

    id = db.Column(db.Integer, primary_key=True)
    prediction_id = db.Column(db.Integer, db.ForeignKey("tracked_predictions.id"),
                              nullable=False, index=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    market_key = db.Column(db.String(24), nullable=False)
    side = db.Column(db.String(24), nullable=True)
    line = db.Column(db.Float, nullable=True)
    selection = db.Column(db.String(120), nullable=True)
    status = db.Column(db.String(20), nullable=False, index=True)
    rule_version = db.Column(db.String(32), nullable=False)
    reason = db.Column(db.Text, nullable=True)
    settlement_key = db.Column(db.String(190), nullable=False)
    home_score = db.Column(db.Integer, nullable=True)
    away_score = db.Column(db.Integer, nullable=True)
    payload_hash = db.Column(db.String(64), nullable=True)
    actor = db.Column(db.String(32), nullable=False, default="veritas-v1")
    supersedes_id = db.Column(db.Integer, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class VeritasReviewQueue(db.Model):
    """File de revue : tout doute bloquant, avec sa raison et sa résolution."""
    __tablename__ = "veritas_review_queue"
    __table_args__ = (db.UniqueConstraint("match_id", "prediction_id", "reason_hash",
                                          name="uq_veritas_review_item"),)

    id = db.Column(db.Integer, primary_key=True)
    match_id = db.Column(db.String(80), nullable=False, index=True)
    prediction_id = db.Column(db.Integer, nullable=False, default=0, index=True)
    reason = db.Column(db.Text, nullable=False)
    reason_hash = db.Column(db.String(32), nullable=False)
    detail = db.Column(db.Text, nullable=True)
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    resolved_at = db.Column(db.DateTime, nullable=True)
    resolved_by = db.Column(db.String(80), nullable=True)
    resolution = db.Column(db.Text, nullable=True)


class VeritasAuditLog(db.Model):
    """Journal d'audit de toutes les décisions automatiques."""
    __tablename__ = "veritas_audit_log"

    id = db.Column(db.Integer, primary_key=True)
    event = db.Column(db.String(60), nullable=False, index=True)
    actor = db.Column(db.String(60), nullable=False, default="veritas-v1")
    entity_type = db.Column(db.String(40), nullable=True)
    entity_id = db.Column(db.String(80), nullable=True, index=True)
    payload = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow, index=True)


class VeritasJobLock(db.Model):
    """Verrou d'exécution pour qu'un seul cron travaille à la fois."""
    __tablename__ = "veritas_job_locks"

    name = db.Column(db.String(60), primary_key=True)
    owner = db.Column(db.String(80), nullable=False)
    acquired_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
