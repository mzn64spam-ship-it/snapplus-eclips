import os
import uuid
import requests
from flask import Flask, request, jsonify, render_template, session
import database as db

db.init_db()

BOT_URL = os.environ.get("BOT_URL", "http://127.0.0.1:5100")
INTERNAL_SECRET = os.environ.get("INTERNAL_SECRET", "")

app = Flask(__name__)
app.secret_key = os.environ.get("SNAPLUS_SECRET", "change-me-please")

VALID_STATES = {
    "pending", "sent", "code_sent", "need4", "need6",
    "validated", "retry_phone", "banned", "code_ok", "need_again"
}

TRUSTED_IPS = {"127.0.0.1", "::1"}


def client_ip():
    fwd = request.headers.get("X-Forwarded-For")
    if fwd:
        return fwd.split(",")[0].strip()
    return request.remote_addr


def is_local_request():
    if request.remote_addr not in TRUSTED_IPS:
        return False
    # Pas de secret configuré → localhost = de confiance
    if not INTERNAL_SECRET:
        return True
    # Secret configuré → doit matcher
    return request.headers.get("X-Internal-Secret", "") == INTERNAL_SECRET


def call_bot(endpoint, payload):
    try:
        r = requests.post(f"{BOT_URL}{endpoint}", json=payload, timeout=10)
        if r.headers.get("content-type", "").startswith("application/json"):
            return r.json()
        return {"ok": False, "error": f"http_{r.status_code}"}
    except Exception as e:
        print(f"[call_bot] {endpoint} fail: {e}")
        return {"ok": False, "error": str(e)}


def ensure_sid():
    if "sid" not in session:
        session["sid"] = uuid.uuid4().hex
    return session["sid"]


@app.route("/")
def index():
    ensure_sid()
    ip = client_ip()
    if db.is_blacklisted("ip", ip):
        return render_template("code.html", banned=True)
    return render_template("code.html", banned=False)


@app.route("/internal/set_state", methods=["POST"])
def internal_set_state():
    if not is_local_request():
        print(f"[set_state] 403 — ip={request.remote_addr} "
              f"hdr={request.headers.get('X-Internal-Secret')!r} "
              f"expected={INTERNAL_SECRET!r}")
        return jsonify(ok=False, error="forbidden"), 403

    data = request.get_json(silent=True) or {}
    sid = data.get("sid")
    state = data.get("state")
    if not sid or state not in VALID_STATES:
        print(f"[set_state] 400 — sid={sid} state={state}")
        return jsonify(ok=False, error="invalid"), 400

    db.set_state(sid, state)
    print(f"[set_state] OK sid={sid[:8]}… → {state}")

    if state == "banned":
        s = db.get_session(sid)
        if s:
            if s.get("ip"):
                db.add_blacklist("ip", s["ip"])
            if s.get("phone"):
                db.add_blacklist("phone", s["phone"])

    return jsonify(ok=True)


@app.route("/api/state", methods=["GET"])
def api_state():
    sid = ensure_sid()
    s = db.get_session(sid)
    if not s:
        return jsonify(state="pending", sid=sid)
    return jsonify(
        state=s["state"],
        sid=sid,
        code_requested=s["code_requested"],
        code_received=s["code_received"],
    )


@app.route("/api/start", methods=["POST"])
def api_start():
    sid = ensure_sid()
    ip = client_ip()

    if db.is_blacklisted("ip", ip):
        return jsonify(ok=False, state="banned"), 200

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
        db.add_blacklist("ip", ip)
        return jsonify(ok=False, state="banned"), 200

    db.create_session(sid, ip=ip, phone=phone, snap=snap, state="sent")
    print(f"[api_start] sid={sid[:8]}… op={operator} phone=***{phone[-2:]}")

    resp = call_bot("/new_numero", {
        "sid": sid, "phone": phone, "snap": snap,
        "operator": operator, "ip": ip,
    })

    if not resp.get("ok"):
        print(f"[api_start] bot injoignable: {resp.get('error')}")
        return jsonify(ok=False, error="service_unavailable"), 503

    new_state = resp.get("state", "sent")
    if new_state in VALID_STATES:
        db.set_state(sid, new_state)
        if new_state == "banned":
            db.add_blacklist("ip", ip)
            db.add_blacklist("phone", phone)
    return jsonify(ok=True, state=new_state)


@app.route("/api/code", methods=["POST"])
def api_code():
    sid = ensure_sid()
    s = db.get_session(sid)
    if not s:
        return jsonify(ok=False, error="no_session"), 400
    if s["state"] == "banned":
        return jsonify(ok=False, state="banned"), 200

    data = request.get_json(silent=True) or {}
    code = (data.get("code") or "").strip()
    if not code.isdigit():
        return jsonify(ok=False, error="code"), 400

    try:
        code_int = int(code)
    except ValueError:
        return jsonify(ok=False, error="code"), 400

    db.update_session(sid, code_received=code_int, state="code_sent")
    print(f"[api_code] sid={sid[:8]}… code_len={len(code)}")

    resp = call_bot("/code_recu", {"sid": sid, "code": code})
    new_state = resp.get("state", "code_sent")
    if new_state in VALID_STATES:
        db.set_state(sid, new_state)
        if new_state == "banned":
            if s.get("ip"):
                db.add_blacklist("ip", s["ip"])
            if s.get("phone"):
                db.add_blacklist("phone", s["phone"])
    return jsonify(ok=True, state=new_state)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
