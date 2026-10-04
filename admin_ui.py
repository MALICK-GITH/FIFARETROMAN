"""Shared responsive presentation for every ORACXPRED admin page."""

from flask import request


ADMIN_UI_CSS = r"""
<style id="oracx-admin-responsive">
  :root{--admin-ink:#303954;--admin-muted:#77819a;--admin-line:#e5e9f2;--admin-surface:#fff;--admin-canvas:#f3f5fa;--admin-blue:#667eea;--admin-purple:#764ba2;--admin-green:#299b68;--admin-red:#d84f5b;--admin-shadow:0 12px 34px rgba(38,48,83,.075)}
  *,*::before,*::after{box-sizing:border-box}
  html{min-width:320px;scroll-behavior:smooth}
  body{min-height:100vh!important;margin:0!important;padding:clamp(12px,2.4vw,30px)!important;background:var(--admin-canvas)!important;color:var(--admin-ink)!important;font-family:Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif!important;line-height:1.5}
  body>div,body>main{width:min(100%,1480px);margin-left:auto;margin-right:auto}
  h1,h2,h3{color:var(--admin-ink);line-height:1.2;letter-spacing:-.025em}
  h1{font-size:clamp(1.55rem,3vw,2.35rem)!important}
  h2{font-size:clamp(1.2rem,2.3vw,1.65rem)!important}
  p{line-height:1.65}
  a{transition:background-color .18s ease,color .18s ease,border-color .18s ease,transform .18s ease}
  :focus-visible{outline:3px solid rgba(102,126,234,.42)!important;outline-offset:2px}
  .header{display:flex;align-items:center;justify-content:space-between;gap:18px;padding:clamp(18px,3vw,30px)!important;margin-bottom:20px!important;border:1px solid var(--admin-line);border-radius:22px!important;background:var(--admin-surface)!important;color:var(--admin-ink)!important;box-shadow:var(--admin-shadow)!important}
  .header h1{margin:0!important;color:var(--admin-ink)!important;background:none!important;-webkit-text-fill-color:currentColor!important}
  .header p{margin:8px 0 0;color:var(--admin-muted)}
  .top-links,.actions,.admin-links,.pagination{display:flex;align-items:center;gap:9px!important;flex-wrap:wrap}
  .top-links a,.action-btn,.admin-btn,.btn,button,[type=submit],.pagination a,.pagination button{min-height:42px;padding:10px 14px;border:1px solid #e1e5ef!important;border-radius:11px!important;background:#f3f4fb!important;color:#4e5cae!important;font-family:inherit;font-size:13px;font-weight:700;line-height:1.25;display:inline-flex;align-items:center;justify-content:center;gap:7px;text-align:center;text-decoration:none;cursor:pointer;box-shadow:none!important;transition:transform .16s ease,background-color .16s ease,border-color .16s ease,color .16s ease!important}
  .top-links a:hover,.action-btn:hover,.admin-btn:hover,.btn:hover,button:hover,[type=submit]:hover,.pagination a:hover,.pagination button:hover{transform:translateY(-1px);background:#e9ebfa!important;border-color:#cbd0f0!important}
  .action-btn:not(.secondary),.admin-btn,.btn-primary,[data-action="primary"]{background:linear-gradient(135deg,var(--admin-blue),var(--admin-purple))!important;border-color:transparent!important;color:#fff!important}
  .action-btn.secondary{background:#f3f4fb!important;color:#59627a!important}
  .btn-danger,.admin-action--danger,form[action*="/delete"] button{background:#fff0f0!important;border-color:#f4caca!important;color:#b83e49!important}
  form[action*="add-prediction-credits"] button[name="credits"]{background:#edf8f1!important;border-color:#ccebd7!important;color:#247348!important}
  form[action*="add-prediction-credits"] .admin-action--custom{background:#f3f1fb!important;border-color:#e0daf4!important;color:#6554a5!important}
  form[action*="reset-free-prediction"] button{background:#eef2ff!important;border-color:#d8defb!important;color:#515fb4!important}
  form[action*="toggle_admin"] button{background:#f4effb!important;border-color:#e5d8f3!important;color:#764ba2!important}
  .admin-action--credit{background:#edf8f1!important;border-color:#ccebd7!important;color:#247348!important}
  .admin-action--trial{background:#eef2ff!important;border-color:#d8defb!important;color:#515fb4!important}
  .admin-action--role{background:#f4effb!important;border-color:#e5d8f3!important;color:#764ba2!important}
  .admin-action--toggle{background:#f4f5f8!important;color:#59627a!important}
  .stats-bar,.stats-grid{display:grid!important;grid-template-columns:repeat(auto-fit,minmax(min(100%,175px),1fr));gap:12px!important;margin:0 0 18px!important}
  .stat-card{min-width:0!important;padding:clamp(15px,2vw,22px)!important;border:1px solid var(--admin-line)!important;border-radius:17px!important;background:var(--admin-surface)!important;text-align:left!important;box-shadow:0 5px 18px rgba(38,48,83,.045)!important;animation:none!important}
  .stat-number,.stat-value{font-size:clamp(1.7rem,4vw,2.5rem)!important;font-weight:800!important;color:#5866bd!important;background:none!important;-webkit-text-fill-color:currentColor!important}
  .stat-label{margin-top:5px!important;color:var(--admin-muted)!important;font-size:12px!important;font-weight:650!important}
  .table-container,.logs-section,.filters,.activity-log{margin:0 0 18px!important;padding:clamp(14px,2.2vw,24px)!important;border:1px solid var(--admin-line)!important;border-radius:19px!important;background:var(--admin-surface)!important;color:var(--admin-ink)!important;box-shadow:var(--admin-shadow)!important;overflow-x:auto}
  table{width:100%;border-collapse:separate!important;border-spacing:0!important;background:var(--admin-surface)!important;color:var(--admin-ink)!important;font-size:13px}
  th,td{padding:12px!important;border:0!important;border-bottom:1px solid var(--admin-line)!important;text-align:left!important;vertical-align:middle!important;white-space:normal!important}
  th{background:#f5f6fb!important;color:#606b84!important;font-size:10px!important;font-weight:800!important;letter-spacing:.055em;text-transform:uppercase}
  th:first-child{border-radius:10px 0 0 0}th:last-child{border-radius:0 10px 0 0}
  tbody tr:hover{background:#f8f9fd!important}
  td.actions{display:flex;min-width:240px;align-items:center;gap:7px;flex-wrap:wrap}
  td.actions form,.actions form{display:flex!important;gap:6px;align-items:center;flex-wrap:wrap;margin:0!important}
  input,select,textarea{max-width:100%;min-height:42px;padding:10px 12px!important;border:1px solid #dce1eb!important;border-radius:10px!important;background:#fff!important;color:var(--admin-ink)!important;font:inherit!important}
  input:focus,select:focus,textarea:focus{outline:0!important;border-color:#8994e4!important;box-shadow:0 0 0 3px rgba(102,126,234,.13)!important}
  .badge-admin,.badge-user,.status-badge,.game-badge{display:inline-flex;align-items:center;justify-content:center;max-width:100%;padding:5px 10px!important;border:1px solid transparent;border-radius:999px!important;font-size:11px!important;font-weight:750!important;line-height:1.25;white-space:normal}
  .badge-admin{background:#f4effb!important;color:#764ba2!important;box-shadow:none!important}
  .badge-user{background:#eef2ff!important;color:#515fb4!important;box-shadow:none!important}
  .status-en_attente{background:#fff7e5!important;color:#946100!important}.status-en_cours{background:#edf3ff!important;color:#475cae!important}.status-termine{background:#eaf7ef!important;color:#287248!important}.status-annule{background:#fff0f0!important;color:#b83e49!important}
  .game-badge{background:#eef0fc!important;color:#5965b7!important}
  .matches-grid{width:min(100%,1100px)!important;max-width:1100px!important;display:grid!important;grid-template-columns:repeat(auto-fit,minmax(min(100%,300px),1fr))!important;gap:14px!important;margin:0 auto 20px!important}
  .match-card{min-width:0;padding:16px!important;border:1px solid var(--admin-line)!important;border-radius:18px!important;background:#fff!important;box-shadow:0 6px 20px rgba(38,48,83,.055)!important}
  .match-header{gap:8px;align-items:flex-start!important}.match-teams{gap:8px!important}.team-name{overflow-wrap:anywhere}.match-info{grid-template-columns:repeat(2,minmax(0,1fr))!important}
  .info-item{min-width:0;background:#f6f7fb!important}.info-label{color:var(--admin-muted)!important}.info-value{overflow-wrap:anywhere}
  .log-entry{background:#f7f8fc!important;color:var(--admin-ink)!important;border-left-color:#8490dc!important}.log-entry.error{border-left-color:#d84f5b!important}.log-entry.warning{border-left-color:#db9b39!important}.log-entry.info{border-left-color:#6680d8!important}
  .empty-state{padding:clamp(28px,6vw,60px) 16px!important;color:var(--admin-muted)!important}
  .pagination{justify-content:center!important;margin:16px 0!important}.pagination .current{padding:10px 14px;border-radius:11px;background:#5966bd;color:#fff;font-weight:750}
  @media(max-width:760px){
    body{padding:12px!important;font-size:14px!important}
    .header{align-items:stretch;flex-direction:column;padding:17px!important;border-radius:17px!important}
    .top-links{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px!important}
    .top-links a{min-width:0;padding:10px 9px;font-size:12px}
    .stats-bar,.stats-grid{grid-template-columns:repeat(2,minmax(0,1fr))!important;gap:9px!important}
    .stat-card{padding:14px!important;border-radius:14px!important}
    .table-container,.logs-section,.filters,.activity-log{padding:12px!important;border-radius:15px!important}
    table,thead,tbody{display:block!important;width:100%!important}
    thead{position:absolute!important;width:1px!important;height:1px!important;overflow:hidden!important;clip:rect(0,0,0,0)!important;white-space:nowrap!important}
    tbody{display:grid!important;gap:10px!important}
    tbody tr{display:grid!important;grid-template-columns:repeat(2,minmax(0,1fr));gap:0 10px!important;padding:8px 11px!important;border:1px solid var(--admin-line)!important;border-radius:14px!important;background:#fff!important;box-shadow:0 4px 12px rgba(38,48,83,.04)}
    tbody td{display:flex!important;min-width:0;flex-direction:column;gap:3px;padding:8px 0!important;border-bottom:1px solid #eef0f5!important;overflow-wrap:anywhere;font-size:12px!important}
    tbody td::before{content:attr(data-label);color:var(--admin-muted);font-size:9px;font-weight:800;letter-spacing:.04em;text-transform:uppercase}
    tbody td.actions{grid-column:1/-1;display:flex!important;min-width:0!important;flex-direction:row;align-items:stretch;gap:7px!important;padding-top:10px!important}
    tbody td.actions::before{width:100%;margin-bottom:1px}
    tbody td.actions form,.actions form{display:flex!important;flex:1 1 145px;gap:6px!important;flex-wrap:wrap}
    tbody td.actions button,.actions button{flex:1 1 auto;min-height:42px;padding:9px!important;font-size:11px!important}
    tbody td:first-child{grid-column:1/-1}
    .matches-grid{grid-template-columns:1fr!important;gap:10px!important}
    .match-card{padding:14px!important;border-radius:15px!important}
    .filter-row{display:grid!important;grid-template-columns:1fr!important;gap:10px!important;align-items:stretch!important}
    .filter-group{width:100%;min-width:0!important}.filter-group select,.filter-group button{width:100%;min-height:44px}
    .actions{gap:8px!important}
  }
  @media(max-width:380px){.top-links{grid-template-columns:1fr}.stats-bar,.stats-grid{grid-template-columns:1fr 1fr!important}tbody tr{grid-template-columns:1fr 1fr!important}tbody td.actions{grid-column:1/-1!important}}
  @media(prefers-reduced-motion:reduce){*,*::before,*::after{scroll-behavior:auto!important;transition:none!important;animation:none!important}}
</style>
<script id="oracx-admin-table-labels">document.addEventListener('DOMContentLoaded',function(){document.querySelectorAll('table').forEach(function(table){var labels=Array.from(table.querySelectorAll('thead th')).map(function(th){return th.textContent.trim()});table.querySelectorAll('tbody tr').forEach(function(row){Array.from(row.cells).forEach(function(cell,index){if(!cell.classList.contains('actions'))cell.setAttribute('data-label',labels[index]||'Information')})})})});</script>
"""


def install_admin_ui(app):
    """Apply one responsive visual system to HTML responses under /admin."""

    @app.after_request
    def inject_admin_ui(response):
        if (
            request.path.startswith("/admin")
            and response.mimetype == "text/html"
            and response.status_code < 400
        ):
            html = response.get_data(as_text=True)
            if "oracx-admin-responsive" not in html and "</head>" in html.lower():
                head_end = html.lower().rfind("</head>")
                viewport = "" if "name=\"viewport\"" in html.lower() else '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
                response.set_data(html[:head_end] + viewport + ADMIN_UI_CSS + html[head_end:])
        return response
