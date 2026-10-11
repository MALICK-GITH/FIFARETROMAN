#!/usr/bin/env python3
"""
Script pour créer des utilisateurs de test pour l'administration
"""

import sys
import os

# Ajouter le répertoire du projet au path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def create_test_users():
    """Créer des utilisateurs de test"""
    if (os.getenv("FLASK_ENV", "").strip().lower() == "production" or
            os.getenv("RENDER", "").strip().lower() == "true"):
        raise RuntimeError("La création des comptes de démonstration est interdite en production.")
    if os.getenv("ALLOW_TEST_USERS", "").strip().lower() not in ("1", "true", "yes"):
        raise RuntimeError("Définissez ALLOW_TEST_USERS=true uniquement sur une base locale de test.")
    try:
        # Importer l'application
        from fifa1 import app, db
        from models import User
        
        with app.app_context():
            print("🧪 Création d'utilisateurs de test...")
            
            # Utilisateurs de test
            test_users = [
                {
                    'username': 'user_test',
                    'email': 'user@test.com',
                    'password': os.getenv('TEST_USER_PASSWORD', ''),
                    'role': 'user',
                    'subscription': 'free',
                    'approved': False
                },
                {
                    'username': 'premium_user',
                    'email': 'premium@test.com',
                    'password': os.getenv('TEST_PREMIUM_PASSWORD', ''),
                    'role': 'user',
                    'subscription': 'premium',
                    'approved': True
                },
                {
                    'username': 'vip_user',
                    'email': 'vip@test.com',
                    'password': os.getenv('TEST_VIP_PASSWORD', ''),
                    'role': 'user',
                    'subscription': 'vip',
                    'approved': True
                },
                {
                    'username': 'admin_test',
                    'email': 'admin@test.com',
                    'password': os.getenv('TEST_ADMIN_PASSWORD', ''),
                    'role': 'admin',
                    'subscription': 'vip',
                    'approved': True
                }
            ]
            if any(len(user['password']) < 12 for user in test_users):
                raise ValueError("Définissez TEST_USER_PASSWORD, TEST_PREMIUM_PASSWORD, TEST_VIP_PASSWORD et TEST_ADMIN_PASSWORD (12 caractères minimum).")
            
            created_count = 0
            
            for user_data in test_users:
                # Vérifier si l'utilisateur existe déjà
                existing = User.query.filter_by(username=user_data['username']).first()
                
                if not existing:
                    user = User(
                        username=user_data['username'],
                        email=user_data['email'],
                        is_admin=user_data['role'] == 'admin',
                        is_active=True,
                        subscription_plan=user_data['subscription'],
                        subscription_status='active' if user_data['subscription'] != 'free' else 'inactive',
                        is_approved=user_data['approved']
                    )
                    user.set_password(user_data['password'])
                    
                    db.session.add(user)
                    created_count += 1
                    
                    print(f"✅ Utilisateur créé: {user_data['username']} ({user_data['role']}, {user_data['subscription']})")
                else:
                    print(f"⚠️ Utilisateur existant: {user_data['username']}")
            
            if created_count > 0:
                db.session.commit()
                print(f"\n🎉 {created_count} utilisateurs de test créés avec succès !")
            else:
                print("\n📋 Tous les utilisateurs de test existent déjà")
            
            # Afficher le résumé
            print("\n📊 RÉSUMÉ DES COMPTES DE TEST :")
            print("=" * 50)
            
            for user_data in test_users:
                status = "Approuvé" if user_data['approved'] else "En attente"
                print(f"👤 {user_data['username']:<15} | mot de passe de test masqué | 🏷️ {user_data['role']:<10} | 💎 {user_data['subscription']:<8} | 📋 {status}")
            
            print("\n🛡️ COMPTE ADMINISTRATEUR PRINCIPAL :")
            print("Compte admin de démonstration non exposé dans la sortie.")
            
            print("\n🌐 Pour tester l'administration :")
            print("1. Démarrez l'application : python fifa1.py")
            print("2. Utilisez uniquement les identifiants de test sur une base locale.")
            print("3. Accédez à l'admin via le bouton 🛡️ Admin")
            print("4. Approuvez les utilisateurs en attente")
            print("5. Changez les niveaux d'abonnement")
            
            return True
            
    except Exception as e:
        print(f"❌ Erreur lors de la création des utilisateurs de test: {e}")
        return False

def main():
    """Fonction principale"""
    print("🧪 CRÉATION D'UTILISATEURS DE TEST")
    print("=" * 40)
    
    success = create_test_users()
    
    if success:
        print("\n✅ Script terminé avec succès !")
    else:
        print("\n❌ Erreur lors de l'exécution du script")
    
    return success

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)
