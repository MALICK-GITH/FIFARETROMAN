"""
Template HTML pour la page de concours des moteurs d'IA
Design moderne sombre avec accents néon
"""

CONTEST_TEMPLATE = """
<!DOCTYPE html>
<html lang="fr">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Concours des Moteurs de Prédiction IA - ORACXPRED</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #0a0a0a 0%, #1a1a2e 100%);
            color: #e0e0e0;
            min-height: 100vh;
            padding: 20px;
        }
        
        .container {
            max-width: 1400px;
            margin: 0 auto;
        }
        
        h1 {
            text-align: center;
            font-size: 2.5em;
            margin-bottom: 10px;
            background: linear-gradient(90deg, #00ff88, #00d4ff);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
        }
        
        .subtitle {
            text-align: center;
            color: #888;
            margin-bottom: 40px;
        }
        
        .stats-bar {
            display: flex;
            justify-content: space-around;
            background: rgba(255, 255, 255, 0.05);
            border-radius: 15px;
            padding: 20px;
            margin-bottom: 30px;
            border: 1px solid rgba(0, 255, 136, 0.2);
        }
        
        .stat-item {
            text-align: center;
        }
        
        .stat-value {
            font-size: 2em;
            font-weight: bold;
            color: #00ff88;
        }
        
        .stat-label {
            color: #888;
            font-size: 0.9em;
        }
        
        .section {
            background: rgba(255, 255, 255, 0.05);
            border-radius: 15px;
            padding: 30px;
            margin-bottom: 30px;
            border: 1px solid rgba(0, 212, 255, 0.2);
        }
        
        .section-title {
            font-size: 1.8em;
            margin-bottom: 20px;
            color: #00d4ff;
            display: flex;
            align-items: center;
            gap: 10px;
        }
        
        .leaderboard-table {
            width: 100%;
            border-collapse: collapse;
        }
        
        .leaderboard-table th {
            text-align: left;
            padding: 15px;
            color: #00ff88;
            border-bottom: 2px solid rgba(0, 255, 136, 0.3);
        }
        
        .leaderboard-table td {
            padding: 15px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.1);
        }
        
        .leaderboard-table tr:hover {
            background: rgba(0, 255, 136, 0.1);
        }
        
        .rank {
            font-weight: bold;
            font-size: 1.2em;
            color: #00d4ff;
        }
        
        .rank-1 {
            color: #ffd700;
            text-shadow: 0 0 10px rgba(255, 215, 0, 0.5);
        }
        
        .rank-2 {
            color: #c0c0c0;
        }
        
        .rank-3 {
            color: #cd7f32;
        }
        
        .engine-name {
            font-weight: bold;
            color: #e0e0e0;
        }
        
        .badge {
            display: inline-block;
            padding: 5px 15px;
            border-radius: 20px;
            font-size: 0.8em;
            font-weight: bold;
            animation: pulse 2s infinite;
        }
        
        .badge-top {
            background: linear-gradient(90deg, #ffd700, #ffaa00);
            color: #000;
        }
        
        @keyframes pulse {
            0%, 100% { opacity: 1; }
            50% { opacity: 0.7; }
        }
        
        .win-rate {
            font-weight: bold;
            color: #00ff88;
        }
        
        .win-rate-high {
            color: #00ff88;
        }
        
        .win-rate-medium {
            color: #ffd700;
        }
        
        .win-rate-low {
            color: #ff4444;
        }
        
        .duels-container {
            display: grid;
            grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
            gap: 20px;
        }
        
        .duel-card {
            background: rgba(0, 0, 0, 0.3);
            border-radius: 10px;
            padding: 20px;
            border: 1px solid rgba(0, 212, 255, 0.2);
        }
        
        .duel-header {
            display: flex;
            justify-content: space-between;
            align-items: center;
            margin-bottom: 15px;
        }
        
        .duel-engine {
            font-weight: bold;
            color: #00d4ff;
        }
        
        .duel-vs {
            color: #888;
        }
        
        .duel-result {
            padding: 10px;
            border-radius: 5px;
            margin-top: 10px;
            text-align: center;
            font-weight: bold;
        }
        
        .duel-won {
            background: rgba(0, 255, 136, 0.2);
            color: #00ff88;
        }
        
        .duel-lost {
            background: rgba(255, 68, 68, 0.2);
            color: #ff4444;
        }
        
        .duel-draw {
            background: rgba(255, 215, 0, 0.2);
            color: #ffd700;
        }
        
        .loading {
            text-align: center;
            padding: 40px;
            color: #888;
        }
        
        .spinner {
            border: 4px solid rgba(0, 255, 136, 0.3);
            border-top: 4px solid #00ff88;
            border-radius: 50%;
            width: 40px;
            height: 40px;
            animation: spin 1s linear infinite;
            margin: 0 auto 20px;
        }
        
        @keyframes spin {
            0% { transform: rotate(0deg); }
            100% { transform: rotate(360deg); }
        }
        
        .nav-links {
            text-align: center;
            margin-bottom: 30px;
        }
        
        .nav-links a {
            color: #00d4ff;
            text-decoration: none;
            margin: 0 15px;
            font-weight: bold;
        }
        
        .nav-links a:hover {
            color: #00ff88;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🏆 Concours des Moteurs de Prédiction IA</h1>
        <p class="subtitle">Classement en temps réel des modèles d'IA</p>
        
        <div class="nav-links">
            <a href="/">Accueil</a>
            <a href="/suivi">Suivi</a>
            <a href="/coupon">Coupon</a>
            <a href="/contest">Concours</a>
        </div>
        
        <div class="stats-bar" id="stats-bar">
            <div class="stat-item">
                <div class="stat-value" id="total-picks">-</div>
                <div class="stat-label">Prédictions Totales</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" id="pending-picks">-</div>
                <div class="stat-label">En Attente</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" id="settled-picks">-</div>
                <div class="stat-label">Réglées</div>
            </div>
            <div class="stat-item">
                <div class="stat-value" id="settlement-rate">-</div>
                <div class="stat-label">Taux de Règlement</div>
            </div>
        </div>
        
        <div class="section">
            <h2 class="section-title">📊 Classement des Moteurs (All-Time)</h2>
            <div id="leaderboard-container">
                <div class="loading">
                    <div class="spinner"></div>
                    <p>Chargement du classement...</p>
                </div>
            </div>
        </div>
        
        <div class="section">
            <h2 class="section-title">⚔️ Derniers Duels</h2>
            <div id="duels-container">
                <div class="loading">
                    <div class="spinner"></div>
                    <p>Chargement des duels...</p>
                </div>
            </div>
        </div>
    </div>
    
    <script>
        // Charger le leaderboard
        async function loadLeaderboard() {
            try {
                const response = await fetch('/api/contest/leaderboard');
                const data = await response.json();
                
                const container = document.getElementById('leaderboard-container');
                
                if (data.success && data.leaderboard.length > 0) {
                    let html = '<table class="leaderboard-table">';
                    html += '<thead><tr><th>Rang</th><th>Moteur</th><th>Prédictions</th><th>Gagnées</th><th>Perdues</th><th>Taux de Réussite</th></tr></thead>';
                    html += '<tbody>';
                    
                    data.leaderboard.forEach((entry, index) => {
                        const rankClass = index < 3 ? `rank-${index + 1}` : '';
                        const winRateClass = entry.overall_win_rate >= 60 ? 'win-rate-high' : 
                                           entry.overall_win_rate >= 40 ? 'win-rate-medium' : 'win-rate-low';
                        const badge = entry.is_top_performer ? 
                            `<span class="badge badge-top">👑 En tête</span>` : '';
                        
                        html += `<tr>
                            <td class="rank ${rankClass}">#${index + 1}</td>
                            <td class="engine-name">${entry.engine_name} ${badge}</td>
                            <td>${entry.total_picks}</td>
                            <td style="color: #00ff88;">${entry.total_won}</td>
                            <td style="color: #ff4444;">${entry.total_lost}</td>
                            <td class="win-rate ${winRateClass}">${entry.overall_win_rate.toFixed(1)}%</td>
                        </tr>`;
                    });
                    
                    html += '</tbody></table>';
                    container.innerHTML = html;
                } else {
                    container.innerHTML = '<p style="text-align: center; color: #888;">Aucune donnée disponible</p>';
                }
            } catch (error) {
                console.error('Error loading leaderboard:', error);
                document.getElementById('leaderboard-container').innerHTML = 
                    '<p style="text-align: center; color: #ff4444;">Erreur lors du chargement</p>';
            }
        }
        
        // Charger les duels
        async function loadDuels() {
            try {
                const response = await fetch('/api/contest/duels');
                const data = await response.json();
                
                const container = document.getElementById('duels-container');
                
                if (data.success && data.duels.length > 0) {
                    let html = '<div class="duels-container">';
                    
                    data.duels.forEach(duel => {
                        const resultClass = duel.winner === duel.engine_1 ? 'duel-won' : 
                                         duel.winner === duel.engine_2 ? 'duel-lost' : 'duel-draw';
                        const resultText = duel.winner === duel.engine_1 ? 'Victoire' : 
                                          duel.winner === duel.engine_2 ? 'Défaite' : 'Match nul';
                        
                        html += `<div class="duel-card">
                            <div class="duel-header">
                                <span class="duel-engine">${duel.engine_1}</span>
                                <span class="duel-vs">vs</span>
                                <span class="duel-engine">${duel.engine_2}</span>
                            </div>
                            <div style="color: #888; font-size: 0.9em; margin-bottom: 10px;">
                                ${duel.engine_1_pick} vs ${duel.engine_2_pick}
                            </div>
                            <div style="color: #888; font-size: 0.9em;">
                                Résultat: ${duel.actual_result} (${duel.actual_home_score}-${duel.actual_away_score})
                            </div>
                            <div class="duel-result ${resultClass}">${resultText}</div>
                        </div>`;
                    });
                    
                    html += '</div>';
                    container.innerHTML = html;
                } else {
                    container.innerHTML = '<p style="text-align: center; color: #888;">Aucun duel disponible</p>';
                }
            } catch (error) {
                console.error('Error loading duels:', error);
                document.getElementById('duels-container').innerHTML = 
                    '<p style="text-align: center; color: #ff4444;">Erreur lors du chargement</p>';
            }
        }
        
        // Charger les statistiques
        async function loadStats() {
            try {
                const response = await fetch('/api/contest/stats');
                const data = await response.json();
                
                if (data.success) {
                    document.getElementById('total-picks').textContent = data.stats.total_picks || 0;
                    document.getElementById('pending-picks').textContent = data.stats.pending_picks || 0;
                    document.getElementById('settled-picks').textContent = data.stats.settled_picks || 0;
                    document.getElementById('settlement-rate').textContent = 
                        (data.stats.settlement_rate || 0).toFixed(1) + '%';
                }
            } catch (error) {
                console.error('Error loading stats:', error);
            }
        }
        
        // Charger toutes les données au chargement de la page
        document.addEventListener('DOMContentLoaded', () => {
            loadLeaderboard();
            loadDuels();
            loadStats();
            
            // Rafraîchir toutes les 30 secondes
            setInterval(() => {
                loadLeaderboard();
                loadDuels();
                loadStats();
            }, 30000);
        });
    </script>
</body>
</html>
"""
