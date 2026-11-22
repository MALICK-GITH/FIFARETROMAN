"""Assistant conversationnel principal, compatible avec des API OpenAI (Bynara + secours DevX)."""

import os
import json
import re
from datetime import datetime, timezone

import requests
from flask import Blueprint, current_app, jsonify, redirect, render_template_string, request, session
from models import (db, User, PredictionCreditBalance, PredictionCreditTransaction,
                    FreePredictionAccess)
from prediction_manager import log_action

assistant_bp = Blueprint('assistant', __name__)

ASSISTANT_PAGE = """<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#0d1422"><title>Assistant ORACXPRED</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#0d1422;color:#edf2fb;font:15px system-ui,-apple-system,Segoe UI,sans-serif;min-height:100dvh;display:flex;flex-direction:column}
header{height:64px;display:flex;align-items:center;justify-content:space-between;padding:0 max(18px,calc((100vw - 900px)/2));border-bottom:1px solid #273246;background:#101a2a}
header a{color:#b8e94c;text-decoration:none;font-weight:800}header span{color:#9aa8bc;font-size:13px}
main{width:min(900px,100%);margin:0 auto;flex:1;display:flex;flex-direction:column;padding:clamp(18px,4vw,34px)}
.intro{margin:0 auto 22px;width:min(650px,100%)}.eyebrow{color:#b8e94c;text-transform:uppercase;letter-spacing:.12em;font-size:11px;font-weight:800}.intro h1{font-size:clamp(25px,5vw,38px);margin:8px 0}.intro p{color:#a9b5c7;margin:0;line-height:1.6}
.chat{display:flex;flex-direction:column;gap:14px;flex:1;min-height:250px}.bubble{max-width:min(740px,92%);padding:14px 16px;border:1px solid #2a374b;background:#151f30;border-radius:16px 16px 16px 5px;line-height:1.55;white-space:pre-wrap;overflow-wrap:anywhere}.bubble.user{align-self:flex-end;background:#202b3e;border-radius:16px 16px 5px 16px}.bubble.assistant:before{content:'ORACXPRED · ASSISTANT';display:block;color:#b8e94c;font-size:10px;font-weight:800;letter-spacing:.08em;margin-bottom:6px}.bubble.error{border-color:#814747;color:#ffd1d1}
.composer{position:sticky;bottom:0;margin-top:18px;padding:12px;border:1px solid #33415a;border-radius:16px;background:#121d2d;box-shadow:0 -12px 30px #0d142299}.composer textarea{width:100%;resize:vertical;min-height:72px;max-height:180px;border:0;outline:0;background:transparent;color:#f3f6fb;font:inherit}.composer textarea::placeholder{color:#8593a8}.composer-foot{display:flex;justify-content:space-between;align-items:center;gap:12px;color:#8593a8;font-size:12px}.send{border:0;border-radius:10px;padding:11px 18px;background:#b8e94c;color:#17200d;font-weight:850;cursor:pointer}.send:disabled{opacity:.6;cursor:wait}.clear{border:0;background:transparent;color:#a9b5c7;cursor:pointer;padding:10px}
@media(max-width:600px){header{height:56px;padding:0 16px}main{padding:22px 14px 14px}.bubble{max-width:96%;padding:12px 14px}.composer{padding:10px}.send{padding:10px 14px}}
</style></head><body>
<header><a href="/">← ORACXPRED</a><span>Assistant principal · IA</span></header>
<main><section class="intro"><div class="eyebrow">Votre assistant</div><h1>Que souhaitez-vous analyser ?</h1><p>Posez une question sur le site ou partagez les informations d’un match pour obtenir une analyse claire. Une analyse IA reste indicative et ne garantit aucun résultat.</p></section>
<section id="chat" class="chat" aria-live="polite"><div class="bubble assistant">Bonjour {{ username }}. Je peux vous aider à comprendre les matchs, les cotes et les fonctionnalités d’ORACXPRED. Quel match voulez-vous examiner ?</div></section>
<form id="composer" class="composer"><textarea id="message" maxlength="3000" placeholder="Écrivez votre message…" required></textarea><div class="composer-foot"><button class="clear" type="button" id="clear">Effacer la conversation</button><button class="send" id="send" type="submit">Envoyer&nbsp; ↗</button></div></form>
</main><script>
const chat=document.getElementById('chat'), form=document.getElementById('composer'), input=document.getElementById('message'), send=document.getElementById('send');
const messages=[];
function addBubble(text,role,extra=''){const node=document.createElement('div');node.className='bubble '+role+(extra?' '+extra:'');node.textContent=text;chat.appendChild(node);node.scrollIntoView({block:'nearest',behavior:'smooth'});return node;}
document.getElementById('clear').addEventListener('click',()=>{messages.length=0;chat.replaceChildren();addBubble('Conversation effacée. Que souhaitez-vous examiner ?','assistant');input.focus();});
form.addEventListener('submit',async event=>{event.preventDefault();const text=input.value.trim();if(!text||send.disabled)return;input.value='';addBubble(text,'user');messages.push({role:'user',content:text});send.disabled=true;send.textContent='Réponse…';const pending=addBubble('Je prépare une réponse…','assistant');
try{const response=await fetch('/api/assistant/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:messages.slice(-12)})});const data=await response.json();if(!response.ok)throw new Error(data.error||'Le service assistant est temporairement indisponible.');pending.textContent=data.reply;messages.push({role:'assistant',content:data.reply});}
catch(error){pending.textContent=error.message;pending.classList.add('error');messages.pop();}
finally{send.disabled=false;send.innerHTML='Envoyer&nbsp; ↗';input.focus();}
});
</script></body></html>"""


FLOATING_WIDGET = r'''<style id="oracxpred-assistant-widget-css">
#oracx-chat-launcher{position:fixed;z-index:10020;right:22px;bottom:22px;width:60px;height:60px;border:0;border-radius:50%;background:linear-gradient(135deg,#667eea,#764ba2);color:#fff;font-size:25px;box-shadow:0 8px 26px #4b3a8055;cursor:pointer}
#oracx-chat-panel{position:fixed;z-index:10019;right:22px;bottom:94px;width:min(390px,calc(100vw - 28px));height:min(590px,calc(100dvh - 125px));display:none;flex-direction:column;overflow:hidden;border:1px solid #dedff0;border-radius:20px;background:#fff;color:#20283a;box-shadow:0 18px 60px #20283a35;font:14px system-ui,-apple-system,Segoe UI,sans-serif}
#oracx-chat-panel.open{display:flex}.oracx-chat-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:14px 15px;background:linear-gradient(120deg,#667eea,#7165c7 52%,#8755a5);color:white}.oracx-chat-brand{font-weight:850}.oracx-chat-sub{font-size:11px;opacity:.85;margin-top:2px}.oracx-chat-close{border:0;background:#ffffff25;color:#fff;border-radius:9px;width:34px;height:34px;font-size:20px;cursor:pointer}
#oracx-chat-log{flex:1;overflow:auto;padding:13px;background:#f6f7fb;display:flex;flex-direction:column;gap:10px}.oracx-msg{max-width:91%;padding:10px 12px;border:1px solid #e6e8f0;border-radius:14px 14px 14px 4px;background:#fff;white-space:pre-wrap;overflow-wrap:anywhere;line-height:1.5}.oracx-msg.user{align-self:flex-end;border-color:#dcdff7;background:#eef0ff;border-radius:14px 14px 4px 14px}.oracx-msg.error{color:#a43e3e;background:#fff4f3}.oracx-msg-actions{display:flex;gap:7px;flex-wrap:wrap;margin-top:9px}.oracx-msg-actions button{border:0;border-radius:9px;background:linear-gradient(120deg,#667eea,#764ba2);color:white;padding:9px 11px;font-weight:750;cursor:pointer}.oracx-chat-form{padding:10px;border-top:1px solid #e6e8f0;background:white}.oracx-chat-form textarea{display:block;width:100%;min-height:58px;max-height:120px;resize:vertical;padding:9px;border:1px solid #dfe3ed;border-radius:10px;background:#fafbfe;color:#20283a;font:inherit;outline-color:#667eea}.oracx-chat-form-foot{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-top:7px}.oracx-chat-form button{border:0;border-radius:9px;background:linear-gradient(120deg,#667eea,#764ba2);color:white;padding:9px 13px;font-weight:800;cursor:pointer}.oracx-chat-form button:disabled{opacity:.6}.oracx-chat-clear{background:transparent!important;color:#727e92!important;font-weight:600!important;padding:8px!important}.oracx-chat-note{padding:0 11px 9px;color:#8993a4;font-size:10px;background:white}
@media(max-width:600px){#oracx-chat-launcher{right:15px;bottom:15px;width:56px;height:56px}#oracx-chat-panel{right:8px;bottom:80px;width:calc(100vw - 16px);height:min(72dvh,620px)}}
</style><button id="oracx-chat-launcher" type="button" aria-label="Ouvrir l’assistant IA" aria-expanded="false">✦</button>
<section id="oracx-chat-panel" aria-label="Assistant ORACXPRED" aria-hidden="true"><header class="oracx-chat-head"><div><div class="oracx-chat-brand">✦ Assistant ORACXPRED</div><div class="oracx-chat-sub">Aide adaptée à votre espace</div></div><button type="button" class="oracx-chat-close" aria-label="Fermer">×</button></header><div id="oracx-chat-log" aria-live="polite"><div class="oracx-msg">Bonjour ! Je peux vous guider dans ORACXPRED, retrouver un match et vous aider selon les accès de votre compte.</div></div><form id="oracx-chat-form" class="oracx-chat-form"><textarea id="oracx-chat-input" maxlength="3000" placeholder="Posez votre question…" required></textarea><div class="oracx-chat-form-foot"><button type="button" class="oracx-chat-clear">Effacer</button><button type="submit" id="oracx-chat-send">Envoyer ↗</button></div></form><div class="oracx-chat-note">Les changements de compte nécessitent votre confirmation. Aucun secret technique n’est communiqué.</div></section>
<script id="oracxpred-assistant-widget-js">(()=>{const launch=document.getElementById('oracx-chat-launcher'),panel=document.getElementById('oracx-chat-panel'),log=document.getElementById('oracx-chat-log'),form=document.getElementById('oracx-chat-form'),input=document.getElementById('oracx-chat-input'),send=document.getElementById('oracx-chat-send');if(!launch||!panel)return;const history=[];const open=()=>{panel.classList.add('open');panel.setAttribute('aria-hidden','false');launch.setAttribute('aria-expanded','true');input.focus()};const close=()=>{panel.classList.remove('open');panel.setAttribute('aria-hidden','true');launch.setAttribute('aria-expanded','false')};const bubble=(text,role='')=>{const n=document.createElement('div');n.className='oracx-msg '+role;n.textContent=text;log.appendChild(n);log.scrollTop=log.scrollHeight;return n};launch.addEventListener('click',()=>panel.classList.contains('open')?close():open());panel.querySelector('.oracx-chat-close').addEventListener('click',close);if(new URLSearchParams(location.search).get('assistant')==='open')open();document.addEventListener('keydown',e=>{if(e.key==='Escape')close()});panel.querySelector('.oracx-chat-clear').addEventListener('click',()=>{history.length=0;log.replaceChildren();bubble('Conversation effacée. Que puis-je faire pour vous ?');input.focus()});form.addEventListener('submit',async e=>{e.preventDefault();const text=input.value.trim();if(!text||send.disabled)return;input.value='';bubble(text,'user');history.push({role:'user',content:text});send.disabled=true;const waiting=bubble('Je vérifie les informations de votre espace…');try{const r=await fetch('/api/assistant/chat',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({messages:history.slice(-12),page:location.pathname})});const d=await r.json();if(!r.ok)throw new Error(d.error||'Assistant indisponible.');waiting.textContent=(d.reply||'Voici ce que j’ai trouvé.').replace(/\*\*(.*?)\*\*/g,'$1').replace(/__(.*?)__/g,'$1').replace(/^#{1,6}\s+/gm,'').replace(/^\*\s+/gm,'• ');history.push({role:'assistant',content:(d.reply||'').replace(/\*\*(.*?)\*\*/g,'$1').replace(/__(.*?)__/g,'$1')});if(d.action){const row=document.createElement('div');row.className='oracx-msg-actions';const b=document.createElement('button');b.type='button';b.textContent=d.action.label||'Confirmer';b.addEventListener('click',async()=>{if(d.action.type==='navigate'){location.href=d.action.url;return}b.disabled=true;b.textContent='Traitement…';try{const ar=await fetch('/api/assistant/confirm',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({confirm:true,id:d.action.id})});const ad=await ar.json();if(!ar.ok)throw new Error(ad.error||'Action refusée.');bubble(ad.message||'Action effectuée.');}catch(err){bubble(err.message,'error')}finally{b.remove()}});row.appendChild(b);waiting.appendChild(row)}}catch(err){waiting.textContent=err.message;waiting.classList.add('error');history.pop()}finally{send.disabled=false;input.focus()}})})();</script>'''


def _assistant_messages(raw_messages):
    """Conserve seulement un historique court et du texte borné venant du client."""
    if not isinstance(raw_messages, list):
        return None
    messages = []
    for item in raw_messages[-12:]:
        if not isinstance(item, dict) or item.get('role') not in ('user', 'assistant'):
            continue
        content = item.get('content')
        if isinstance(content, str) and content.strip():
            messages.append({'role': item['role'], 'content': content.strip()[:3000]})
    if not messages or messages[-1]['role'] != 'user':
        return None
    return messages


def _assistant_providers():
    """Fournisseurs OpenAI-compatibles configurés, dans l'ordre de priorité.

    Bynara reste le fournisseur principal. Les deux API DevX ne servent que de
    secours lorsque le précédent échoue. Une clé absente désactive le
    fournisseur correspondant.
    """
    candidates = (
        ('Bynara', 'BYNARA_API_BASE', 'https://router.bynara.id/v1',
         'BYNARA_API_KEY', 'BYNARA_MODEL', 'laguna-s-2.1', (5, 45)),
        ('DevX MiniModel', 'DEVX_MINIMODEL_API_BASE', 'https://devx-minimodel-apis.vercel.app/v1',
         'DEVX_MINIMODEL_API_KEY', 'DEVX_MINIMODEL_MODEL', 'openai-fast', (5, 60)),
        # Le palier gratuit Render peut sortir d'un sommeil à froid.
        ('DevX Render', 'DEVX_RENDER_API_BASE', 'https://aimodelapi.onrender.com/v1',
         'DEVX_RENDER_API_KEY', 'DEVX_RENDER_MODEL', 'dev-x', (5, 90)),
    )
    providers = []
    for name, base_var, base_default, key_var, model_var, model_default, timeout in candidates:
        api_key = os.getenv(key_var, '').strip()
        if not api_key:
            continue
        providers.append({
            'name': name,
            'base_url': os.getenv(base_var, base_default).strip().rstrip('/'),
            'api_key': api_key,
            'model': os.getenv(model_var, model_default).strip(),
            'timeout': timeout,
        })
    return providers


@assistant_bp.get('/assistant')
def assistant_page():
    """Ancienne URL : l'assistant est maintenant un menu flottant sur le site."""
    return redirect('/?assistant=open')


def _live_match_context(page_path):
    """Fournit au modèle le cache du flux officiel, sans exposer tout le payload."""
    match_id = None
    match_page = re.fullmatch(r'/match/(\d+)', str(page_path or ''))
    if match_page:
        match_id = match_page.group(1)
    try:
        from fifa1 import fetch_live_matches
        matches = fetch_live_matches()
    except Exception:
        return 'Flux de matchs indisponible actuellement.', None

    def summarize(match):
        sc = match.get('SC') if isinstance(match.get('SC'), dict) else {}
        fs = sc.get('FS') if isinstance(sc.get('FS'), dict) else {}
        odds = {'1_domicile': None, 'N_nul': None, '2_exterieur': None}
        for odd in match.get('E') or []:
            if isinstance(odd, dict) and odd.get('G') == 1 and odd.get('T') in (1, 2, 3):
                odds[{1: '1_domicile', 2: 'N_nul', 3: '2_exterieur'}[odd['T']]] = odd.get('C')
        if not any(value is not None for value in odds.values()):
            for group in match.get('AE') or []:
                if not isinstance(group, dict) or group.get('G') != 1:
                    continue
                for odd in group.get('ME') or []:
                    if isinstance(odd, dict) and odd.get('T') in (1, 2, 3):
                        odds[{1: '1_domicile', 2: 'N_nul', 3: '2_exterieur'}[odd['T']]] = odd.get('C')
        event_id = str(match.get('I', ''))
        return {
            'id': event_id,
            'match_url': f"/match/{event_id}" if event_id.isdigit() else None,
            'competition': match.get('L') or match.get('LE') or 'Compétition non précisée',
            'home': match.get('O1') or 'Domicile',
            'away': match.get('O2') or 'Extérieur',
            'start_utc': match.get('S'),
            'status': sc.get('CPS') or sc.get('I') or ('En direct' if isinstance(match.get('SC'), dict) else 'Programmé'),
            'score': f"{fs.get('S1', '—')} - {fs.get('S2', '—')}" if fs else None,
            'odds_1x2': odds,
        }

    selected = next((m for m in matches if str(m.get('I', '')) == match_id), None) if match_id else None
    compact = [summarize(m) for m in matches[:35] if isinstance(m, dict)]
    return json.dumps({'match_page': summarize(selected) if selected else None,
                       'upcoming_and_live_matches': compact}, ensure_ascii=False, default=str), compact


def _account_context(user, page_path):
    from fifa1 import prediction_credit_balance
    from registration_guard import trial_already_used
    trial_used = trial_already_used(user)
    pages = ['/ (matchs en direct)', '/coupon (générateur de coupons)', '/subscription (tarifs)', '/profile (profil)', '/suivi (suivi)']
    details = {
        'role': 'administrateur' if user.is_admin else 'joueur',
        'username': user.username,
        'current_page': page_path,
        'account_active': bool(user.is_active),
        'prediction_credits': prediction_credit_balance(user.id),
        'free_trial_used': trial_used,
        'available_pages': pages,
    }
    if user.is_admin:
        pages.extend(['/admin/dashboard (administration)', '/admin/users (gestion des comptes)',
                      '/admin/predictions (prédictions)', '/admin/notifications (notifications)',
                      '/admin/backups (sauvegardes)'])
        details['admin_pages'] = ['/admin/dashboard', '/admin/users', '/admin/predictions', '/admin/notifications', '/admin/backups']
        details['admin_capabilities'] = [
            'consulter les comptes et leurs soldes',
            'ajouter des crédits de prédiction (forfaits 10/20 et quantités personnalisées)',
            'activer/désactiver un compte',
            'réinitialiser l’essai gratuit',
            'consulter les prédictions, notifications et sauvegardes',
        ]
        from models import PredictionCreditBalance
        balance_map = {b.user_id: b.credits for b in PredictionCreditBalance.query.all()}
        details['account_directory'] = [
            {'username': target.username, 'credits': balance_map.get(target.id, 0), 'active': bool(target.is_active)}
            for target in User.query.filter_by(is_admin=False).order_by(User.username.asc()).limit(100).all()
        ]
    else:
        details['player_capabilities'] = [
            'consulter les matchs et leurs cotes',
            'consulter les prédictions selon le solde et les droits du compte',
            'créer des coupons et consulter le suivi',
            'modifier ses informations de profil',
            'voir les tarifs et contacter l’administrateur',
        ]
    return json.dumps(details, ensure_ascii=False)


def _validated_action(raw_action, user):
    """Ne transforme que des actions explicitement autorisées en propositions confirmables."""
    if not isinstance(raw_action, dict):
        return None, None
    action_type = raw_action.get('type')
    if action_type == 'navigate':
        allowed = {'/': 'Matchs en direct', '/coupon': 'Générateur de coupons',
                   '/subscription': 'Tarifs et crédits', '/profile': 'Mon profil', '/suivi': 'Suivi'}
        if user.is_admin:
            allowed.update({'/admin/dashboard': 'Dashboard administrateur', '/admin/users': 'Gestion des comptes',
                            '/admin/predictions': 'Gestion des prédictions', '/admin/notifications': 'Notifications',
                            '/admin/backups': 'Sauvegardes'})
        target = raw_action.get('path')
        return ({'type': 'navigate', 'url': target, 'label': f"Ouvrir : {allowed[target]}"}, None) if isinstance(target, str) and target in allowed else (None, None)

    if not user.is_admin:
        return None, 'Cette action est réservée à un compte administrateur.'
    username = str(raw_action.get('username') or '').strip()
    target = User.query.filter(db.func.lower(User.username) == username.lower()).first() if username else None
    if not target or target.is_admin or target.id == user.id:
        return None, "Je n’ai pas trouvé de compte joueur admissible pour cette action."
    if action_type == 'grant_prediction_credits':
        try:
            amount = int(raw_action.get('amount'))
        except (TypeError, ValueError):
            return None, 'Quantité de crédits invalide.'
        if amount not in (10, 20) and not 1 <= amount <= 1000:
            return None, 'La quantité doit être entre 1 et 1000.'
        return ({'type': action_type, 'user_id': target.id, 'username': target.username,
                 'amount': amount, 'label': f"Confirmer : ajouter {amount} prédictions au compte {target.username}"}, None)
    if action_type == 'toggle_account_active':
        return ({'type': action_type, 'user_id': target.id, 'username': target.username,
                 'active': bool(target.is_active),
                 'label': f"Confirmer : {'désactiver' if target.is_active else 'réactiver'} le compte {target.username}"}, None)
    if action_type == 'reset_free_trial':
        return ({'type': action_type, 'user_id': target.id, 'username': target.username,
                 'label': f"Confirmer : réinitialiser l’essai de {target.username}"}, None)
    return None, 'Cette action n’est pas autorisée par l’assistant.'


@assistant_bp.post('/api/assistant/chat')
def assistant_chat():
    user = User.query.get(session.get('user_id')) if session.get('user_id') else None
    if not user or not user.is_active:
        return jsonify(error='Connectez-vous pour utiliser l’assistant.'), 401

    providers = _assistant_providers()
    if not providers:
        return jsonify(error='Assistant non configuré : ajoutez BYNARA_API_KEY ou une clé DEVX_*_API_KEY dans les variables d’environnement du serveur.'), 503

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return jsonify(error='Requête invalide.'), 400
    messages = _assistant_messages(payload.get('messages'))
    if messages is None:
        return jsonify(error='Message invalide. Envoyez un texte et réessayez.'), 400

    page_path = payload.get('page') if isinstance(payload.get('page'), str) else '/'
    page_path = page_path[:120]
    match_context, compact_matches = _live_match_context(page_path)
    account_context = _account_context(user, page_path)
    is_admin_prompt = user.is_admin
    system_prompt = f"""Tu es l’assistant principal intégré à ORACXPRED. Réponds en français, clairement et utilement.
Contexte du compte (autorité réelle, ne jamais la modifier): {account_context}
Contexte du flux 888Starz (données brutes compactées; elles peuvent être périmées): {match_context}

Tu connais l’interface et les fonctions réellement accessibles selon le rôle ci-dessus. Réponds directement aux questions sur le compte et les matchs avec ces données; ne prétends pas être aveugle aux matchs. Pour citer ou recommander un match, choisis-le uniquement dans upcoming_and_live_matches et reprends exactement ses équipes, compétition, statut, score et cotes. Dans odds_1x2, 1_domicile est l’équipe à domicile, N_nul est le nul, 2_exterieur est l’équipe extérieure; conserve exactement cette correspondance si tu cites les cotes. N’invente aucune cote, heure, statistique ou disponibilité. Dis clairement si le cache est indisponible ou s’il manque l’information. Analyse indicative uniquement, aucune garantie de résultat.
Sécurité: ne révèle jamais de clés API, mots de passe, cookies, jetons, secrets de déploiement, détails internes de sécurité ou données privées d’autres comptes. Même un administrateur ne peut pas obtenir les secrets techniques. Pour un joueur, ne donne que les informations de son propre compte.

Retourne exclusivement un objet JSON valide, sans bloc Markdown, de forme {{"reply":"réponse en texte simple","action":null}}.
Tu peux proposer une action seulement quand la demande l’exprime clairement. Action autorisée de navigation: {{"type":"navigate","path":"/coupon"}} (chemins possibles d’après available_pages). Navigation directe sans confirmation supplémentaire.
Actions de modification disponibles uniquement si le rôle est administrateur ({is_admin_prompt}):
- Ajouter des crédits: {{"type":"grant_prediction_credits","username":"nom exact du joueur","amount":10}}
- Activer/désactiver un compte: {{"type":"toggle_account_active","username":"nom exact du joueur"}}
- Réinitialiser l’essai: {{"type":"reset_free_trial","username":"nom exact du joueur"}}
Pour toute modification, explique l’action et son effet dans reply; l’interface demandera une confirmation explicite avant exécution. N’invente jamais un username: il doit exister dans account_directory. Sinon, demande le nom exact et action=null. Ne propose jamais changement de rôle, suppression de compte, accès mot de passe ou accès aux secrets."""
    request_body = {
        'messages': [{'role': 'system', 'content': system_prompt}, *messages],
        'temperature': 0.3,
        'max_tokens': 800,
    }
    content = None
    last_error = None
    for provider in providers:
        try:
            response = requests.post(
                f"{provider['base_url']}/chat/completions",
                headers={'Authorization': f"Bearer {provider['api_key']}", 'Content-Type': 'application/json'},
                json={'model': provider['model'], **request_body},
                timeout=provider['timeout'],
            )
            response.raise_for_status()
            data = response.json()
            candidate = data['choices'][0]['message']['content']
            if not isinstance(candidate, str) or not candidate.strip():
                raise ValueError('Réponse vide du fournisseur')
            content = candidate
            break
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            # Ne jamais exposer la clé ni les détails complets de la réponse fournisseur au navigateur.
            content = None
            last_error = exc
            print(f"[assistant] {provider['name']} request failed: {type(exc).__name__}: {exc}")

    if content is None:
        if isinstance(last_error, requests.Timeout):
            return jsonify(error='Le service assistant met trop de temps à répondre. Réessayez dans un instant.'), 504
        return jsonify(error='Impossible de joindre l’assistant pour le moment. Réessayez plus tard.'), 502

    try:
        json_content = re.sub(r'^```(?:json)?\s*|\s*```$', '', content.strip(), flags=re.IGNORECASE)
        if not json_content.startswith('{'):
            start, end = json_content.find('{'), json_content.rfind('}')
            if start >= 0 and end > start:
                json_content = json_content[start:end + 1]
        answer = json.loads(json_content)
        reply = answer.get('reply', '') if isinstance(answer, dict) else ''
        action, action_error = _validated_action(answer.get('action'), user) if isinstance(answer, dict) else (None, None)
    except (json.JSONDecodeError, AttributeError, TypeError):
        reply, action, action_error = content.strip(), None, None
    if not isinstance(reply, str) or not reply.strip():
        reply = 'Je n’ai pas pu formuler une réponse. Pouvez-vous reformuler ?'
    if action_error:
        reply += '\n\n' + action_error
    if action and action.get('type') != 'navigate':
        action.pop('label', None)
        action_id = os.urandom(18).hex()
        session['assistant_pending_action'] = {'id': action_id, 'payload': action,
                                               'expires': datetime.now(timezone.utc).timestamp() + 300}
        action = {'type': 'confirm', 'id': action_id, 'label': _action_label(action)}
    return jsonify(reply=reply.strip(), action=action)


def _action_label(action):
    if action['type'] == 'grant_prediction_credits':
        return f"Confirmer l’ajout de {action['amount']} prédictions à {action['username']}"
    if action['type'] == 'toggle_account_active':
        return f"Confirmer la {'désactivation' if action['active'] else 'réactivation'} de {action['username']}"
    return f"Confirmer la réinitialisation de l’essai de {action['username']}"


@assistant_bp.post('/api/assistant/confirm')
def assistant_confirm_action():
    admin = User.query.get(session.get('user_id')) if session.get('user_id') else None
    if not admin or not admin.is_admin or not admin.is_active:
        return jsonify(error='Cette action nécessite une session administrateur active.'), 403
    body = request.get_json(silent=True) or {}
    pending = session.get('assistant_pending_action') or {}
    if body.get('confirm') is not True or body.get('id') != pending.get('id'):
        return jsonify(error='Confirmation invalide ou expirée.'), 400
    if pending.get('expires', 0) < datetime.now(timezone.utc).timestamp():
        session.pop('assistant_pending_action', None)
        return jsonify(error='Cette confirmation a expiré. Demandez à nouveau l’action.'), 410
    action = pending.get('payload') or {}
    target = User.query.get(action.get('user_id'))
    if not target or target.is_admin or target.id == admin.id or target.username != action.get('username'):
        session.pop('assistant_pending_action', None)
        return jsonify(error='Le compte cible est introuvable ou ne peut pas être modifié.'), 404
    if action.get('type') == 'grant_prediction_credits':
        amount = action.get('amount')
        if not isinstance(amount, int) or (amount not in (10, 20) and not 1 <= amount <= 1000):
            return jsonify(error='Quantité de crédits invalide.'), 400
        balance = PredictionCreditBalance.query.filter_by(user_id=target.id).first()
        if not balance:
            balance = PredictionCreditBalance(user_id=target.id, credits=0)
            db.session.add(balance)
        balance.credits += amount
        db.session.add(PredictionCreditTransaction(
            user_id=target.id, amount=amount,
            reason='admin_grant' if amount in (10, 20) else 'admin_custom_grant',
            admin_id=admin.id))
        message = f"{amount} prédictions ont été ajoutées au compte {target.username}. Nouveau solde : {balance.credits}."
        action_name = f"{amount} prédictions ajoutées au compte {target.username} via l’assistant"
    elif action.get('type') == 'toggle_account_active':
        if bool(target.is_active) != bool(action.get('active')):
            return jsonify(error='Le statut du compte a changé depuis la demande. Relancez l’action.'), 409
        target.is_active = not target.is_active
        message = f"Le compte {target.username} est maintenant {'actif' if target.is_active else 'désactivé'}."
        action_name = f"Compte {target.username} {'activé' if target.is_active else 'désactivé'} via l’assistant"
    elif action.get('type') == 'reset_free_trial':
        FreePredictionAccess.query.filter_by(user_id=target.id).delete()
        message = f"L’essai gratuit de {target.username} a été réinitialisé."
        action_name = f"Essai gratuit réinitialisé pour {target.username} via l’assistant"
    else:
        return jsonify(error='Action non autorisée.'), 400
    db.session.commit()
    log_action('admin_action', action_name, user_id=target.id, admin_id=admin.id, severity='info')
    session.pop('assistant_pending_action', None)
    return jsonify(message=message)
