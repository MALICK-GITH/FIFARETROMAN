#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CRÉATION SIMPLE DE L'ADMINISTRATEUR PAR DÉFAUT - ORACXPRED
=========================================================
Version utilisant Flask/SQLAlchemy (compatible SQLite et PostgreSQL)
"""

import sys
import os
from datetime import datetime

# Configurer l'encodage UTF-8 pour Windows
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except:
        pass

# Ajouter le répertoire courant au path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

from fifa1 import app, db
from models import User

def create_admin_simple():
    """Crée l'administrateur par défaut MKINGS avec Flask/SQLAlchemy"""

    with app.app_context():
        try:
            # Vérifier si l'admin existe déjà
            existing_admin = User.query.filter_by(username='MKINGS').first()

            if existing_admin:
                print("L'administrateur MKINGS existe deja.")
                print(f"   ID: {existing_admin.id}")
                print(f"   Username: {existing_admin.username}")
                print(f"   Email: {existing_admin.email}")
                print(f"   Admin: {existing_admin.is_admin}")
                print(f"   Approuve: {existing_admin.is_approved}")
                print(f"   Actif: {existing_admin.is_active}")
                return True

            # Vérifier si l'email existe
            existing_email = User.query.filter_by(email='admin@oracxpred.com').first()

            if existing_email:
                print("L'email admin@oracxpred.com existe deja. Utilisation d'un email alternatif.")
                email = f'admin_{datetime.now().strftime("%Y%m%d_%H%M%S")}@oracxpred.com'
            else:
                email = 'admin@oracxpred.com'

            # Créer le nouvel admin
            admin = User(
                username='MKINGS',
                email=email,
                is_admin=True,
                is_approved=True,
                is_active=True,
                subscription_plan='premium',
                subscription_status='active',
                created_at=datetime.utcnow()
            )
            admin.set_password('66240702')

            db.session.add(admin)
            db.session.commit()

            print("Administrateur par defaut cree avec succes!")
            print("Identifiants de connexion:")
            print("   Login: MKINGS")
            print("   Password: 66240702")
            print(f"   Email: {email}")
            print("Le mot de passe a ete hashe de maniere securisee")

            return True

        except Exception as e:
            print(f"Erreur lors de la creation de l'admin: {e}")
            import traceback
            traceback.print_exc()
            return False

def verify_admin_simple():
    """Vérifie l'accès admin avec Flask/SQLAlchemy"""

    with app.app_context():
        try:
            admin = User.query.filter_by(username='MKINGS').first()

            if not admin:
                print("Administrateur MKINGS non trouve")
                return False

            # Vérifier le mot de passe
            if admin.check_password('66240702'):
                print("Mot de passe verifie avec succes")
            else:
                print("Erreur de verification du mot de passe")
                return False

            # Vérifier les permissions
            checks = [
                ("Admin", admin.is_admin),
                ("Approuve", admin.is_approved),
                ("Actif", admin.is_active)
            ]

            print("Verification des permissions:")
            all_good = True
            for name, check in checks:
                status = "OK" if check else "ERREUR"
                print(f"   {status} {name}: {check}")
                if not check:
                    all_good = False

            return all_good

        except Exception as e:
            print(f"Erreur lors de la verification: {e}")
            import traceback
            traceback.print_exc()
            return False

if __name__ == "__main__":
    print("Creation de l'administrateur par defaut ORACXPRED")
    print("=" * 50)

    # Créer l'admin
    if create_admin_simple():
        print("\n" + "=" * 50)
        print("Verification de l'acces admin:")
        if verify_admin_simple():
            print("\n" + "=" * 50)
            print("L'administrateur peut maintenant se connecter:")
            print("   URL: http://localhost:5000/login")
            print("   Login: MKINGS")
            print("   Password: 66240702")
            print("\nAcces au backoffice admin disponible!")
        else:
            print("\nErreur de verification de l'admin")
    else:
        print("\nEchec de la creation de l'administrateur")
        sys.exit(1)
