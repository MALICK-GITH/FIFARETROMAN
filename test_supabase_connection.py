#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Test de connexion à Supabase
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
from sqlalchemy import create_engine, text

# Charger les variables d'environnement
load_dotenv()

DATABASE_URL = os.getenv("DATABASE_URL")

print("Test de connexion à Supabase")
print("=" * 50)
print(f"DATABASE_URL: {DATABASE_URL[:50]}...")

try:
    # Créer le moteur de connexion
    engine = create_engine(DATABASE_URL)

    # Tester la connexion
    with engine.connect() as connection:
        result = connection.execute(text("SELECT version();"))
        version = result.fetchone()[0]
        print("\n[OK] Connexion reussie !")
        print(f"Version PostgreSQL: {version[:50]}...")

        # Tester une requête simple
        result = connection.execute(text("SELECT current_database(), current_user;"))
        db_info = result.fetchone()
        print(f"Base de données: {db_info[0]}")
        print(f"Utilisateur: {db_info[1]}")

        # Vérifier si les tables existent
        result = connection.execute(text("""
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public'
            ORDER BY table_name;
        """))
        tables = [row[0] for row in result.fetchall()]
        print(f"\nTables existantes ({len(tables)}):")
        for table in tables:
            print(f"  - {table}")

    print("\n" + "=" * 50)
    print("Test terminé avec succès !")

except Exception as e:
    print(f"\n[ERREUR] Erreur de connexion: {e}")
    import traceback
    traceback.print_exc()
