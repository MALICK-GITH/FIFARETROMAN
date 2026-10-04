#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Test du système de connexion unifiée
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

from fifa1 import app

def test_routes():
    """Teste les routes de connexion"""
    print("Test des routes de connexion")
    print("=" * 50)

    with app.test_client() as client:
        # Test route /login
        print("\n1. Test route /login (GET)")
        response = client.get('/login')
        print(f"   Status: {response.status_code}")
        print(f"   Redirection vers: {response.location if response.status_code == 302 else 'Non'}")

        # Test route /admin/login
        print("\n2. Test route /admin/login (GET)")
        response = client.get('/admin/login')
        print(f"   Status: {response.status_code}")
        print(f"   Redirection vers: {response.location if response.status_code == 302 else 'Non'}")

        # Test de connexion admin
        print("\n3. Test connexion admin MKINGS")
        response = client.post('/login', data={
            'username': 'MKINGS',
            'password': '66240702'
        }, follow_redirects=False)
        print(f"   Status: {response.status_code}")
        print(f"   Redirection vers: {response.location if response.status_code == 302 else 'Non'}")

        if response.status_code == 302:
            location = response.location
            if 'admin' in location.lower() or 'dashboard' in location.lower():
                print("   [OK] Admin redirige vers le dashboard admin")
            else:
                print(f"   [INFO] Redirection vers: {location}")

    print("\n" + "=" * 50)
    print("Test termine")

if __name__ == '__main__':
    test_routes()
