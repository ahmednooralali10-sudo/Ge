import hashlib
import hmac
import json
import os
import random
import string
import time
from datetime import datetime

from flask import Flask, jsonify, request
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__)

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
GUEST_JSON_FILE = os.path.join(CURRENT_DIR, "guest_accounts.json")
GUEST_TXT_FILE = os.path.join(CURRENT_DIR, "guest_accounts.txt")

APP_ID = 100067
CLIENT_SECRET = "2ee44819e9b4598845141067b281621874d0d5d7af9d8f7e00c1e54715b7d1e3"
REGISTER_ENDPOINT = "https://100067.connect.garena.com/api/v2/oauth/guest:register"
TOKEN_ENDPOINT = "https://100067.connect.garena.com/oauth/guest/token/grant"

CLIENT_AGENTS = [
    "GarenaMSDK/4.0.42(KB2003 ;Android 13;en;HK;app 2.130.1 2019118332;)",
    "GarenaMSDK/4.0.42(SM-G998B ;Android 14;en;IN;app 2.131.0 2019118527;)",
    "GarenaMSDK/4.0.42(CPH2095 ;Android 12;en;ID;app 2.129.1 2019118142;)",
    "GarenaMSDK/4.0.42(Redmi 2404ARN45A ;Android 13;en;IN;app 2.132.0 2019118721;)",
]

ALLOWED_REGIONS = {"BD", "IND"}


def build_password(region: str) -> str:
    pool = string.ascii_uppercase + string.digits
    p1 = "".join(random.choice(pool) for _ in range(5))
    p2 = "".join(random.choice(pool) for _ in range(5))
    return f"ZX_{region}_{p1}_{p2}"


def build_account_name(base_name: str, region: str, index: int, count: int) -> str:
    cleaned = " ".join(base_name.strip().split())
    if not cleaned:
        return f"Account_{region}_{index}"
    if count > 1:
        return f"{cleaned} #{index}"
    return cleaned


def create_signature(body: str) -> str:
    return hmac.new(
        CLIENT_SECRET.encode("utf-8"),
        body.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def request_guest_uid(sess: requests.Session, password: str, agent: str) -> str:
    payload = {
        "app_id": APP_ID,
        "client_type": 2,
        "password": password,
        "source": 2,
    }
    body = json.dumps(payload, separators=(",", ":"))
    sig = create_signature(body)
    headers = {
        "User-Agent": agent,
        "Accept": "application/json",
        "Content-Type": "application/json; charset=utf-8",
        "Connection": "Keep-Alive",
        "Accept-Encoding": "gzip",
        "Authorization": f"Signature {sig}",
    }
    res = sess.post(REGISTER_ENDPOINT, data=body, headers=headers, timeout=15)
    res.raise_for_status()
    data = res.json()
    if (
        data.get("code") != 0
        or not isinstance(data.get("data"), dict)
        or "uid" not in data["data"]
    ):
        raise RuntimeError(f"Register failed: {data}")
    return str(data["data"]["uid"])


def request_guest_auth(
    sess: requests.Session, uid: str, password: str, agent: str
) -> dict:
    form = {
        "uid": str(uid),
        "password": password,
        "response_type": "token",
        "client_type": "2",
        "client_secret": CLIENT_SECRET,
        "client_id": str(APP_ID),
    }
    headers = {
        "User-Agent": agent,
        "Accept": "application/json",
        "Accept-Encoding": "gzip",
        "Connection": "Keep-Alive",
    }
    res = sess.post(TOKEN_ENDPOINT, data=form, headers=headers, timeout=20)
    res.raise_for_status()
    data = res.json()
    return {
        "open_id": str(data.get("open_id") or ""),
        "access_token": str(data.get("access_token") or ""),
    }


def persist_account(entry: dict):
    records = []
    if os.path.exists(GUEST_JSON_FILE):
        try:
            with open(GUEST_JSON_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                if isinstance(loaded, list):
                    records = loaded
        except Exception:
            records = []

    if not any(str(item.get("uid")) == str(entry["uid"]) for item in records):
        records.append(entry)
        with open(GUEST_JSON_FILE, "w", encoding="utf-8") as f:
            json.dump(records, f, indent=2, ensure_ascii=False)

    with open(GUEST_TXT_FILE, "a", encoding="utf-8") as tf:
        tf.write(f"{entry['name']} | {entry['uid']}:{entry['password']}\n")


def generate_accounts(region: str, count: int, base_name: str = "") -> tuple[list, list]:
    sess = requests.Session()
    sess.verify = False
    created = []
    errors = []

    try:
        for idx in range(1, count + 1):
            agent = random.choice(CLIENT_AGENTS)
            password = build_password(region)
            account_name = build_account_name(base_name, region, idx, count)
            try:
                uid = request_guest_uid(sess, password, agent)
                auth = request_guest_auth(sess, uid, password, agent)
                entry = {
                    "index": idx,
                    "name": account_name,
                    "uid": uid,
                    "password": password,
                    "region": region,
                    "open_id": auth["open_id"],
                    "access_token": auth["access_token"],
                    "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                }
                persist_account(entry)
                created.append(entry)
            except Exception as err:
                errors.append(
                    {
                        "index": idx,
                        "name": account_name,
                        "error": str(err),
                    }
                )

            if idx < count:
                time.sleep(random.uniform(1.0, 1.6))
    finally:
        sess.close()

    return created, errors


def extract_params():
    json_data = request.get_json(silent=True) or {}

    raw_server = (
        request.args.get("server")
        or request.args.get("&server")
        or request.form.get("server")
        or json_data.get("server")
        or "BD"
    )
    region = str(raw_server).strip().upper()
    if region == "IN":
        region = "IND"

    raw_count = (
        request.args.get("count")
        or request.args.get("nuonect")
        or request.args.get("&nuonect")
        or request.form.get("count")
        or request.form.get("nuonect")
        or json_data.get("count")
        or json_data.get("nuonect")
        or "1"
    )

    try:
        count = int(str(raw_count).strip())
    except ValueError:
        count = 0

    raw_name = (
        request.args.get("name")
        or request.args.get("&name")
        or request.form.get("name")
        or json_data.get("name")
        or ""
    )

    return region, count, str(raw_name).strip()


@app.route("/", methods=["GET"])
def home():
    return jsonify(
        {
            "status": "ok",
            "endpoint": "/gen",
            "methods": ["POST", "GET"],
            "params": {
                "server": "BD | IND",
                "count": "integer (1..20)",
                "name": "optional account label",
            },
            "example": "/gen?count=1&server=BD&name=Mahdi",
        }
    )


@app.route("/gen", methods=["POST", "GET"])
@app.route("/gen&<path:extra>", methods=["POST", "GET"])
def gen_endpoint(extra=None):
    region, count, base_name = extract_params()

    if region not in ALLOWED_REGIONS:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid server. Use BD or IND.",
                    "server": region,
                }
            ),
            400,
        )

    if count < 1 or count > 20:
        return (
            jsonify(
                {
                    "status": "error",
                    "message": "Invalid count. Provide an integer between 1 and 20.",
                    "count": count,
                }
            ),
            400,
        )

    t0 = time.time()
    created, errors = generate_accounts(
        region=region, count=count, base_name=base_name
    )
    elapsed = round(time.time() - t0, 2)

    formatted_accounts = [
        {
            "number": item["index"],
            "name": item["name"],
            "uid": item["uid"],
            "password": item["password"],
            "region": item["region"],
            "open_id": item["open_id"],
            "access_token": item["access_token"],
            "created_at": item["created_at"],
        }
        for item in created
    ]

    return jsonify(
        {
            "status": "success" if len(formatted_accounts) > 0 else "failed",
            "summary": {
                "name": base_name or "Default",
                "server": region,
                "requested": count,
                "created": len(formatted_accounts),
                "failed": len(errors),
                "elapsed_seconds": elapsed,
            },
            "accounts": formatted_accounts,
            "errors": errors,
        }
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
