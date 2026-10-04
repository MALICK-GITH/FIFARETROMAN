"""Assistant conversationnel principal, compatible avec l'API OpenAI de Bynara."""

import os

import requests
from flask import Blueprint, jsonify, render_template_string, request, session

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
<header><a href="/">← ORACXPRED</a><span>Assistant principal · Bynara</span></header>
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


@assistant_bp.get('/assistant')
def assistant_page():
    user_id = session.get('user_id')
    if not user_id:
        from flask import redirect, url_for
        return redirect(url_for('user.user_login', next='/assistant'))
    return render_template_string(ASSISTANT_PAGE, username=session.get('username', ''))


@assistant_bp.post('/api/assistant/chat')
def assistant_chat():
    if not session.get('user_id'):
        return jsonify(error='Connectez-vous pour utiliser l’assistant.'), 401

    api_key = os.getenv('BYNARA_API_KEY', '').strip()
    if not api_key:
        return jsonify(error='Assistant non configuré : ajoutez BYNARA_API_KEY dans les variables d’environnement du serveur.'), 503

    payload = request.get_json(silent=True) or {}
    messages = _assistant_messages(payload.get('messages'))
    if messages is None:
        return jsonify(error='Message invalide. Envoyez un texte et réessayez.'), 400

    system_prompt = (
        "Tu es l’assistant principal d’ORACXPRED, une application de suivi de matchs de football virtuel. "
        "Réponds en français, clairement et avec concision. Tu peux expliquer l’interface, les cotes et analyser "
        "les informations fournies par l’utilisateur. N’invente jamais de données en direct, de statistiques, "
        "de pronostics officiels ou de résultats. Signale quand une donnée manque. Présente toute analyse comme "
        "indicative, sans garantie de gain, et encourage un usage responsable. Tu ne peux pas consulter le flux "
        "de matchs ni le compte de l’utilisateur à moins que les données soient explicitement fournies dans la conversation."
    )
    base_url = os.getenv('BYNARA_API_BASE', 'https://router.bynara.id/v1').strip().rstrip('/')
    model = os.getenv('BYNARA_MODEL', 'laguna-s-2.1').strip()
    try:
        response = requests.post(
            f'{base_url}/chat/completions',
            headers={'Authorization': f'Bearer {api_key}', 'Content-Type': 'application/json'},
            json={'model': model, 'messages': [{'role': 'system', 'content': system_prompt}, *messages],
                  'temperature': 0.4, 'max_tokens': 800},
            timeout=(5, 45),
        )
        response.raise_for_status()
        data = response.json()
        reply = data['choices'][0]['message']['content']
        if not isinstance(reply, str) or not reply.strip():
            raise ValueError('Réponse vide du fournisseur')
        return jsonify(reply=reply.strip())
    except requests.Timeout:
        return jsonify(error='Le service assistant met trop de temps à répondre. Réessayez dans un instant.'), 504
    except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
        # Ne jamais exposer la clé ni les détails complets de la réponse fournisseur au navigateur.
        print(f'[assistant] Bynara request failed: {type(exc).__name__}: {exc}')
        return jsonify(error='Impossible de joindre l’assistant pour le moment. Vérifiez la configuration Bynara ou réessayez plus tard.'), 502
