import os
import uuid
import requests
import threading

os.environ["NO_PROXY"] = "127.0.0.1,localhost,::1"
os.environ["no_proxy"] = "127.0.0.1,localhost,::1"

from flask import Flask, request, jsonify, render_template, session
import database as db

try:
    import bot_admin
except Exception as e:
    print("[app] Erreur import bot_admin:", e)
    bot_admin = None

try:
    import bot_modo
except Exception as e:
    print("[app] Erreur import bot_modo:", e)
    bot_modo = None

db.init_db()

BOT_URL = "http://127.0.0.1:5100"
INTERNAL_SECRET = os.environ.get("INTERNAL_SECRET", "")

app = Flask(
    __name__,
    template_folder='.',
    static_folder='static',
    static_url_path='/static'
)
app.secret_key = os.environ.get("SNAPLUS_SECRET", "change-me-please")

VALID_STATES = {
    "pending", "sent", "code_sent", "need4", "need6",
    "validated", "retry_phone", "banned", "code_ok", "need_again"
}

def client_ip():
    fwd = request.headers.get("X-Forwarded-For")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.remote_addr

def is_local_request():
    if not INTERNAL_SECRET:
        return True
    return request.headers.get("X-Internal-Secret", "") == INTERNAL_SECRET

def call_bot(endpoint, payload):
    try:
        r = requests.post(f"{BOT_URL}{endpoint}", json=payload, timeout=5)
        if r.headers.get("content-type", "").startswith("application/json"):
            return r.json()
        return {"ok": False, "error": f"http_{r.status_code}"}
    except Exception as e:
        print(f"[app] Erreur call_bot: {e}")
        return {"ok": False, "error": str(e)}

def ensure_sid():
    if "sid" not in session:
        session["sid"] = uuid.uuid4().hex
    return session["sid"]

@app.route("/")
def index():
    session.clear()
    return render_template("code.html", banned=False, site_slug="")

@app.route("/u/<slug>")
def index_slug(slug):
    site = db.get_site(slug)
    print(f"[site] DEMANDE /u/{slug} -> site en base = {site}")
    if not site:
        # Le slug n'existe pas en base. On réessaie avec des variantes
        # (au cas où le bot a généré un slug différent à cause de caractères spéciaux)
        print(f"[site] ATTENTION : slug '{slug}' introuvable. Vérifie la base de données.")
        return render_template("closed.html")
    closed_val = site.get("closed")
    if closed_val is not None and int(closed_val) == 1:
        print(f"[site] slug={slug} est fermé (closed=1)")
        return render_template("closed.html")
    session.clear()
    session["site_slug"] = slug
    return render_template("code.html", banned=False, site_slug=slug)

@app.route("/internal/set_state", methods=["POST"])
def internal_set_state():
    if not is_local_request():
        return jsonify(ok=False, error="forbidden"), 403
    data = request.get_json(silent=True) or {}
    sid = data.get("sid")
    state = data.get("state")
    if not sid or state not in VALID_STATES:
        return jsonify(ok=False, error="invalid"), 400
    db.set_state(sid, state)
    if state == "banned":
        s = db.get_session(sid)
        if s:
            if s.get("phone"): db.add_blacklist("phone", s["phone"])
    return jsonify(ok=True)

@app.route("/api/state", methods=["GET"])
def api_state():
    sid = ensure_sid()
    s = db.get_session(sid)
    if not s:
        return jsonify(state="pending", sid=sid)
    return jsonify(state=s["state"], sid=sid, code_requested=s["code_requested"], code_received=s["code_received"])

@app.route("/api/start", methods=["POST"])
def api_start():
    sid = ensure_sid()
    ip = client_ip()
    slug = session.get("site_slug", "")

    data = request.get_json(silent=True) or {}
    phone = (data.get("phone") or "").strip()
    snap = (data.get("snap") or "").strip()
    operator = (data.get("operator") or "").lower()

    if operator not in ("bouygues", "orange", "sfr"):
        return jsonify(ok=False, error="operator"), 400
    if not phone.isdigit() or not (9 <= len(phone) <= 15):
        return jsonify(ok=False, error="phone"), 400
    if len(snap) < 2:
        return jsonify(ok=False, error="snap"), 400
    if db.is_blacklisted("phone", phone):
        return jsonify(ok=False, state="banned"), 200

    db.create_session(sid, ip=ip, phone=phone, snap=snap, state="sent", site_slug=slug)
    print(f"[app] Nouveau formulaire : {snap} (site={slug or 'public'})")
    
    resp = call_bot("/new_numero", {
        "sid": sid, "phone": phone, "snap": snap,
        "operator": operator, "ip": ip, "site_slug": slug,
    })

    if not resp.get("ok"):
        return jsonify(ok=False, error="service_unavailable"), 503

    new_state = resp.get("state", "sent")
    if new_state in VALID_STATES:
        db.set_state(sid, new_state)
    return jsonify(ok=True, state=new_state)

@app.route("/api/code", methods=["POST"])
def api_code():
    sid = ensure_sid()
    s = db.get_session(sid)
    if not s: return jsonify(ok=False, error="no_session"), 400
    if s["state"] == "banned": return jsonify(ok=False, state="banned"), 200

    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    if not code.isdigit(): return jsonify(ok=False, error="code"), 400

    db.update_session(sid, code_received=int(code), state="code_sent")
    resp = call_bot("/code_recu", {"sid": sid, "code": code})
    
    new_state = resp.get("state", "code_sent")
    if new_state in VALID_STATES:
        db.set_state(sid, new_state)
    return jsonify(ok=True, state=new_state)

def start_admin_bot():
    if not bot_admin: return
    try:
        bot_admin.bot.run(os.getenv("ADMIN_BOT_TOKEN"))
    except Exception as e:
        print("Erreur bot admin:", e)

def start_modo_bot():
    if not bot_modo: return
    try:
        bot_modo.bot.run(os.getenv("MODO_BOT_TOKEN"))
    except Exception as e:
        print("Erreur bot modo:", e)

def run_bots():
    if os.getenv("ADMIN_BOT_TOKEN"):
        try:
            threading.Thread(target=start_admin_bot, daemon=True).start()
        except Exception as e:
            print("[app] erreur lancement bot admin:", e)
    if os.getenv("MODO_BOT_TOKEN"):
        try:
            threading.Thread(target=start_modo_bot, daemon=True).start()
        except Exception as e:
            print("[app] erreur lancement bot modo:", e)

if __name__ == "__main__":
    run_bots()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=False)
