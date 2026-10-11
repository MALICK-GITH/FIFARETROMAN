#!/usr/bin/env python3
"""Create or verify an administrator using credentials supplied by environment."""

import sys
import os
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from models import db, User
from prediction_manager import log_action
from werkzeug.security import generate_password_hash

def create_default_admin():
    """Create the configured administrator; never use a built-in password."""
    username = os.getenv('ADMIN_USERNAME', '').strip()
    email = os.getenv('ADMIN_EMAIL', '').strip()
    password = os.getenv('ADMIN_PASSWORD', '')
    if not username or not email or len(password) < 12:
        raise ValueError("Définissez ADMIN_USERNAME, ADMIN_EMAIL et un ADMIN_PASSWORD d'au moins 12 caractères.")
    
    # Créer le contexte d'application Flask
    from fifa1 import app
    with app.app_context():
        # Vérifier si l'admin existe déjà
        existing_admin = User.query.filter_by(username=username).first()
        if existing_admin:
            print("L'administrateur configuré existe déjà.")
            print(f"   ID: {existing_admin.id}")
            print(f"   Email: {existing_admin.email}")
            print(f"   Admin: {existing_admin.is_admin}")
            print(f"   Approuve: {existing_admin.is_approved}")
            print(f"   Actif: {existing_admin.is_active}")
            return existing_admin
        
        # Créer le nouvel admin
        try:
            # Vérifier d'abord si l'email existe
            existing_email = User.query.filter_by(email=email).first()
            if existing_email:
                print("ADMIN_EMAIL est déjà utilisé.")
                raise ValueError("ADMIN_EMAIL est déjà utilisé par un autre compte.")
            
            admin = User(
                username=username,
                email=email,
                password=generate_password_hash(password),
                is_admin=True,
                is_approved=True,
                is_active=True,
                subscription_plan='premium',
                subscription_status='active'
            )
            
            db.session.add(admin)
            db.session.commit()
            
            # Logger la création
            log_action("admin_creation", "Administrateur configuré créé", {
                "username": username,
                "created_by": "system"
            })
            
            print("Administrateur créé avec succès.")
            print("Identifiants de connexion:")
            print(f"   Login: {username}")
            print("   Password: défini via ADMIN_PASSWORD")
            print("   Email: configuré via ADMIN_EMAIL")
            print("Le mot de passe a ete hashe de maniere securisee")
            print(f"ID Utilisateur: {admin.id}")
            
            return admin
            
        except Exception as e:
            db.session.rollback()
            print(f"Erreur lors de la creation de l'admin: {e}")
            return None

def verify_admin_access():
    """Vérifie que l'admin peut se connecter"""
    
    # Créer le contexte d'application Flask
    from fifa1 import app
    with app.app_context():
        username = os.getenv('ADMIN_USERNAME', '').strip()
        password = os.getenv('ADMIN_PASSWORD', '')
        if not username or not password:
            raise ValueError("Définissez ADMIN_USERNAME et ADMIN_PASSWORD pour vérifier le compte.")
        admin = User.query.filter_by(username=username).first()
        if not admin:
            print("Administrateur configuré introuvable.")
            return False
        
        # Vérifier le mot de passe
        if admin.check_password(password):
            print("Mot de passe verifie avec succes")
        else:
            print("Erreur de verification du mot de passe")
            return False
        
        # Vérifier les permissions
        checks = [
            ("Admin", admin.is_admin),
            ("Approuvé", admin.is_approved),
            ("Actif", admin.is_active),
            ("Accès payant", admin.has_paid_access())
        ]
        
        print("Verification des permissions:")
        all_good = True
        for name, check in checks:
            status = "OK" if check else "ERREUR"
            print(f"   {status} {name}: {check}")
            if not check:
                all_good = False
        
        return all_good

if __name__ == "__main__":
    print("Creation de l'administrateur par defaut ORACXPRED")
    print("=" * 50)
    
    # Creer l'admin
    admin = create_default_admin()
    
    if admin:
        print("\n" + "=" * 50)
        print("Verification de l'acces admin:")
        verify_admin_access()
        
        print("\n" + "=" * 50)
        print("L'administrateur peut maintenant se connecter:")
        print("   URL: http://localhost:10000/login")
        print("   Login: ADMIN_USERNAME")
        print("   Password: défini via ADMIN_PASSWORD")
        print("\nAcces au backoffice admin disponible!")
    else:
        print("\nEchec de la creation de l'administrateur")
        sys.exit(1)
