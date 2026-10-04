#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Initialisation de la base de données Supabase
"""
import sys
import os

# Configurer l'encodage UTF-8 pour Windows
if sys.platform == 'win32':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
    except:
        pass

from dotenv import load_dotenv
load_dotenv()

from fifa1 import app, db
from models import (
    User, SystemLog, Prediction, Alert, AccessLog,
    SubscriptionPlan, UserSubscription, UserPredictionAccess, Notification,
    PersistentSession, BackupLog, PredictionSchedule, CollectedMatch, MatchCollectionLog
)

def init_database():
    """Initialise toutes les tables dans la base de données"""
    print("Initialisation de la base de donnees Supabase")
    print("=" * 50)

    with app.app_context():
        try:
            # Supprimer toutes les tables existantes (ATTENTION: supprime les donnees)
            print("Suppression des tables existantes...")
            db.drop_all()
            print("[OK] Tables supprimees")

            # Créer toutes les tables
            print("\nCreation des tables...")
            db.create_all()
            print("[OK] Tables creees avec succes")

            # Lister les tables créées
            from sqlalchemy import inspect
            inspector = inspect(db.engine)
            tables = inspector.get_table_names()
            print(f"\nTables creees ({len(tables)}):")
            for table in sorted(tables):
                print(f"  - {table}")

            print("\n" + "=" * 50)
            print("Initialisation terminee avec succes !")
            print("\nExecution de create_admin_simple.py...")
            return True

        except Exception as e:
            print(f"\n[ERREUR] Erreur lors de l'initialisation: {e}")
            import traceback
            traceback.print_exc()
            return False

if __name__ == '__main__':
    print("ATTENTION: Cette operation va supprimer toutes les donnees existantes!")
    print("Confirmez-vous? (y/n): ", end='')
    try:
        response = input().lower()
        if response == 'y':
            if init_database():
                # Executer create_admin_simple.py
                import subprocess
                result = subprocess.run([sys.executable, 'create_admin_simple.py'], cwd=os.getcwd())
                if result.returncode == 0:
                    print("\n" + "=" * 50)
                    print("L'application est prete !")
                    print("Demarrez avec: python fifa1.py")
                else:
                    print("\nErreur lors de la creation de l'admin")
            else:
                print("Operation annulee")
    except:
        print("\nOperation annulee")
