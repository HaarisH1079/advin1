"""
AssetDesk - Office Hardware Inventory
Python backend (standard library only, no pip install needed).

Run:   python server.py            (then open http://localhost:8000)
       python server.py 9000       (use another port)

MongoDB Atlas (optional): put your connection string in .env as MONGODB_URI=... (or set the
       MONGODB_URI environment variable, as on Vercel) and run  pip install -r requirements.txt.
       Then every record is stored in Atlas (database "assetdesk": assets, people, movements, ...,
       users) and invoice files as binary data in the "invoice_files" collection. Without it, ./data is used.

Vercel: api/index.py imports the WSGI "app" defined at the end of this file; vercel.json builds the React
       app (frontend/) and sends /api/* here. Set MONGODB_URI (and SECRET_KEY) in Vercel > Environment Variables.

- Serves the React frontend from ./static
- Stores all inventory data in ./data/data.json (created from ./data/demo_data.json on first run)
- Every rule (IDs, statuses, assignments, repairs, validation, reports, Excel export) lives here.
- Reports: GET /api/reports (list), /api/reports/<name> (table as JSON), /api/reports/<name>.xlsx, /api/reports/all.xlsx
- Login: users are kept in ./data/users.json (passwords stored as salted PBKDF2 hashes).
  Default accounts on first run: admin / admin123 (full access) and staff / adv123 (no "Manage" section).
- Every assignment, shift, stock transaction and maintenance record stores who made it ("by").
- Staff cannot add products directly: their Add Product becomes a request that an admin approves or rejects.
- Invoice files are stored in ./data/uploads.
- Trash: dead products (POST /api/trash) keep their full lifetime: alive period, cost, repairs and usage.
"""
import base64
import copy
import zipfile
import hashlib
import hmac
import io
import json
import secrets
import os
import re
import sys
import threading
import time
import traceback
import webbrowser
from datetime import date
from xml.sax.saxutils import escape as xml_escape
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs, unquote

BASE = os.path.dirname(os.path.abspath(__file__))
STATIC_DIR = os.path.join(BASE, "static")
DATA_DIR = os.path.join(BASE, "data")
DATA_FILE = os.path.join(DATA_DIR, "data.json")
DEMO_FILE = os.path.join(BASE, "data", "demo_data.json")  # shipped with the code, read-only
USERS_FILE = os.path.join(DATA_DIR, "users.json")
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
UPLOAD_TYPES = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
                ".webp": "image/webp", ".gif": "image/gif"}
MAX_UPLOAD = 10 * 1024 * 1024  # 10 MB per invoice file (3 MB on Vercel, its request limit is 4.5 MB)


def load_env_file(path):
    """Read KEY=value lines from .env into the environment (real environment variables win)."""
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            k, v = k.strip(), v.strip()
            if k.startswith("export "):
                k = k[7:].strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                v = v[1:-1]
            if k and k not in os.environ:
                os.environ[k] = v


load_env_file(os.path.join(BASE, ".env"))
ON_VERCEL = bool(os.environ.get("VERCEL"))
if ON_VERCEL:
    MAX_UPLOAD = 3 * 1024 * 1024
MAX_BULK = 500
DEFAULT_USERS = [("admin", "Administrator", "admin", "admin123"), ("staff", "Staff", "staff", "adv123")]

STORE = "Inventory"  # where every new / returned product waits until it is assigned
STATUSES = ["Available", "Live", "Assigned", "Repair", "Dead"]
ASSIGN_ACTIONS = ["Assign to employee", "Transfer location", "Return to store"]
TX_TYPES = ["Purchase / Stock In", "Return to Store", "Stock Adjustment", "Stock Out"]
MAINT_STATUSES = ["Open", "In Progress", "Resolved"]
ASSET_CATS = ["Laptop", "Desktop Computer", "Server", "Monitor", "Printer", "Scanner", "Projector",
              "Network Switch", "Router", "UPS (Power Backup)", "Smart TV", "Biometric Device"]
COMPONENT_CATS = ["Mouse", "Keyboard", "RAM", "SSD", "HDD", "CPU", "Motherboard", "Graphics Card (GPU)",
                  "Power Supply (PSU)", "Cooling Fan", "Heat Sink", "Network Card", "Wi-Fi Adapter", "Webcam",
                  "Microphone", "Headset", "Speakers", "Display Cable (HDMI, DP, VGA)", "USB Hub",
                  "Docking Station", "Laptop Battery", "Adapter / Charger", "CMOS Battery", "Processor Cooler",
                  "Memory Card"]
CAT_RENAMES = {"Desktop / CPU": "Desktop Computer", "UPS": "UPS (Power Backup)", "Networking": "Network Switch"}

LOCK = threading.Lock()
SESSION_DAYS = 7

# ----------------------------------------------------------------- storage backend
# Files in ./data by default. With a MongoDB Atlas connection string everything goes to Atlas instead.
STORE_FILES = {"data": "data.json", "users": "users.json", "secret": "secret.key"}
MONGO_URI_FILE = os.path.join(BASE, "mongodb_uri.txt")


def _mongo_uri():
    uri = os.environ.get("MONGODB_URI", "").strip()
    if not uri and os.path.isfile(MONGO_URI_FILE):  # older versions used mongodb_uri.txt
        with open(MONGO_URI_FILE, encoding="utf-8") as f:
            uri = next((ln.strip() for ln in f if ln.strip() and not ln.strip().startswith("#")), "")
    if "<" in uri or "xxxxx" in uri:  # still the example from .env
        print("MONGODB_URI in .env still has the example value; using local files until you paste your real one.")
        uri = ""
    return uri


MONGO_URI = _mongo_uri()
USE_MONGO = bool(MONGO_URI)
STORAGE_NAME = "MongoDB Atlas" if USE_MONGO else "Local files"
_MONGO = {}
_SNAP = {}   # last saved JSON of each collection, so a save only rewrites what changed


class MongoProblem(Exception):
    pass


def mongo():
    """The Atlas database (connects on first use)."""
    if "db" not in _MONGO:
        try:
            import gridfs
            import pymongo
        except ImportError:
            raise MongoProblem("pymongo is not installed. Stop the server, run:  pip install -r requirements.txt  and start it again.")
        client = pymongo.MongoClient(MONGO_URI, serverSelectionTimeoutMS=10000, appname="AssetDesk")
        mdb = client.get_default_database(default=os.environ.get("MONGODB_DB") or "assetdesk")
        _MONGO.update(db=mdb, fs=gridfs.GridFS(mdb, collection="invoices"))
    return _MONGO["db"]


def _clean(doc):
    doc.pop("_id", None)
    doc.pop("_order", None)
    return doc


def _write_coll(name, items):
    snap = json.dumps(items, sort_keys=True, ensure_ascii=False, default=str)
    if _SNAP.get(name) == snap:
        return
    coll = mongo()[name]
    coll.delete_many({})
    if items:
        coll.insert_many([dict(x, _order=i) for i, x in enumerate(items)])
    _SNAP[name] = snap


def _read_coll(name):
    items = [_clean(d) for d in mongo()[name].find({}).sort("_order", 1)]
    _SNAP[name] = json.dumps(items, sort_keys=True, ensure_ascii=False, default=str)
    return items


def mongo_load_db():
    """Rebuild the inventory from Atlas: one collection per record type plus a "settings" document."""
    meta = mongo()["settings"].find_one({"_id": "data"})
    if not meta:
        return None
    db = json.loads(meta["settings"])
    for k in meta.get("lists", []):
        db[k] = _read_coll(k)
    return db


def mongo_save_db(db):
    lists = [k for k, v in db.items() if isinstance(v, list) and v and all(isinstance(x, dict) for x in v)
             or k in ("assets", "people", "systems", "transactions", "maintenance", "movements", "requests")]
    for k in lists:
        _write_coll(k, db.get(k) or [])
    others = {k: v for k, v in db.items() if k not in lists}
    mongo()["settings"].replace_one({"_id": "data"}, {"_id": "data", "lists": lists,
                                    "settings": json.dumps(others, ensure_ascii=False)}, upsert=True)


def store_get(name):
    """Read a stored text document ("data", "users", "secret"); None if it does not exist yet."""
    if USE_MONGO:
        if name == "data":
            db = mongo_load_db()
            if db is None and os.path.isfile(DATA_FILE):  # first run on Atlas: bring the local data across
                with open(DATA_FILE, encoding="utf-8") as f:
                    return f.read()
            return None if db is None else json.dumps(db, ensure_ascii=False)
        if name == "users":
            users = _read_coll("users")
            if not users and os.path.isfile(USERS_FILE):
                with open(USERS_FILE, encoding="utf-8") as f:
                    return f.read()
            return json.dumps(users) if users else None
        doc = mongo()["settings"].find_one({"_id": name})
        return doc["value"] if doc else None
    path = os.path.join(DATA_DIR, STORE_FILES[name])
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def store_put(name, text):
    if USE_MONGO:
        if name == "data":
            mongo_save_db(json.loads(text))
        elif name == "users":
            _write_coll("users", json.loads(text))
        else:
            mongo()["settings"].replace_one({"_id": name}, {"_id": name, "value": text}, upsert=True)
        return
    os.makedirs(DATA_DIR, exist_ok=True)
    path = os.path.join(DATA_DIR, STORE_FILES[name])
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)


def upload_put(fid, raw, name=""):
    """Atlas: one document per file in "invoice_files", the file itself stored as BSON binary (data field)."""
    if USE_MONGO:
        from bson.binary import Binary
        mongo()["invoice_files"].replace_one({"_id": fid}, {
            "_id": fid, "name": name or fid, "contentType": UPLOAD_TYPES.get(os.path.splitext(fid)[1], "application/octet-stream"),
            "size": len(raw), "uploadedBy": actor(), "uploadedOn": today(), "data": Binary(raw)}, upsert=True)
        return
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with open(os.path.join(UPLOAD_DIR, fid), "wb") as f:
        f.write(raw)


def upload_get(fid):
    if USE_MONGO:
        doc = mongo()["invoice_files"].find_one({"_id": fid})
        if doc:
            return bytes(doc["data"])
        f = _MONGO["fs"].find_one({"_id": fid})  # files saved by v2.4 (GridFS)
        return f.read() if f else None
    path = os.path.join(UPLOAD_DIR, fid)
    if not os.path.isfile(path):
        return None
    with open(path, "rb") as f:
        return f.read()


def upload_exists(fid):
    if USE_MONGO:
        return bool(mongo()["invoice_files"].count_documents({"_id": fid}, limit=1)) or _MONGO["fs"].exists(fid)
    return os.path.isfile(os.path.join(UPLOAD_DIR, fid))


def copy_local_uploads_to_mongo():
    """On Atlas: invoice files from ./data/uploads (or GridFS, used by v2.4) are copied into "invoice_files"."""
    if not USE_MONGO:
        return 0
    n = 0
    files = mongo()["invoice_files"]
    for g in list(_MONGO["fs"].find()):
        if not files.count_documents({"_id": g._id}, limit=1):
            upload_put(g._id, g.read())
            n += 1
    if not os.path.isdir(UPLOAD_DIR):
        return n
    for fid in os.listdir(UPLOAD_DIR):
        if re.match(r"^[0-9a-f]{24}\.[a-z]+$", fid) and not upload_exists(fid):
            with open(os.path.join(UPLOAD_DIR, fid), "rb") as f:
                upload_put(fid, f.read())
            n += 1
    return n


ACTOR = {"name": "", "role": ""}   # who is making the current change (set per request while LOCK is held)


def actor():
    return ACTOR["name"] or "—"


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.message = message
        self.code = code


# ----------------------------------------------------------------- users & login

def hash_pw(password, salt=None):
    salt = salt or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000).hex()
    return salt, h


def load_users():
    text = store_get("users")
    if text is None:
        users = []
        for u, name, role, pw in DEFAULT_USERS:
            salt, h = hash_pw(pw)
            users.append({"username": u, "name": name, "role": role, "salt": salt, "hash": h})
        save_users(users)
        return users
    return json.loads(text)


def save_users(users):
    store_put("users", json.dumps(users, indent=2))


_SECRET = {}


def secret_key():
    """Signs login cookies: SECRET_KEY from .env / the environment, else generated once and stored."""
    if "k" not in _SECRET:
        k = os.environ.get("SECRET_KEY", "").strip()
        if k.startswith("change-me"):  # the example value from .env
            k = ""
        k = k or store_get("secret")
        if not k:
            k = secrets.token_hex(32)
            store_put("secret", k)
        _SECRET["k"] = k
    return _SECRET["k"].encode("utf-8")


def token_sig(u, exp):
    msg = "%s|%s|%s" % (u["username"], exp, u["hash"][:16])  # a password change ends old sessions
    return hmac.new(secret_key(), msg.encode("utf-8"), hashlib.sha256).hexdigest()[:40]


def make_token(u):
    exp = str(int(time.time()) + SESSION_DAYS * 86400)
    name = base64.urlsafe_b64encode(u["username"].encode("utf-8")).decode("ascii").rstrip("=")
    return "%s.%s.%s" % (name, exp, token_sig(u, exp))


def public_user(u):
    return {"username": u["username"], "name": u["name"], "role": u["role"]}


def check_login(username, password):
    for u in load_users():
        if u["username"].lower() == (username or "").strip().lower():
            if hmac.compare_digest(hash_pw(password or "", u["salt"])[1], u["hash"]):
                return u
    return None


def user_for_token(token):
    """Login cookies are signed, so a login survives a server restart."""
    try:
        name, exp, sig = (token or "").split(".")
        name = base64.urlsafe_b64decode(name + "=" * (-len(name) % 4)).decode("utf-8")
        if int(exp) < time.time():
            return None
    except (ValueError, TypeError):
        return None
    u = next((x for x in load_users() if x["username"] == name), None)
    return u if u and hmac.compare_digest(token_sig(u, exp), sig) else None


def users_api(method, p, body, me):
    users = load_users()
    find = lambda name: next((u for u in users if u["username"] == name), None)
    if method == "GET" and len(p) == 1:
        return {"ok": True, "users": [public_user(u) for u in users]}
    if method == "POST" and len(p) == 1:
        username = s(body.get("username")).lower()
        if not re.match(r"^[a-z0-9._-]{3,30}$", username):
            raise ApiError("Username: 3-30 letters, numbers, dot, dash or underscore")
        if find(username):
            raise ApiError("That username already exists")
        if len(s(body.get("password"))) < 6:
            raise ApiError("Password must be at least 6 characters")
        salt, h = hash_pw(s(body.get("password")))
        users.append({"username": username, "name": s(body.get("name")) or username,
                      "role": "admin" if body.get("role") == "admin" else "staff", "salt": salt, "hash": h})
        save_users(users)
        return {"ok": True, "message": "User added", "users": [public_user(u) for u in users]}
    u = find(p[1]) if len(p) == 2 else None
    if not u:
        raise ApiError("User not found", 404)
    admins = [x for x in users if x["role"] == "admin"]
    if method == "PUT":
        if s(body.get("name")):
            u["name"] = s(body.get("name"))
        role = "admin" if body.get("role") == "admin" else "staff" if body.get("role") == "staff" else u["role"]
        if u["role"] == "admin" and role != "admin" and len(admins) == 1:
            raise ApiError("Keep at least one admin")
        u["role"] = role
        if s(body.get("password")):
            if len(s(body.get("password"))) < 6:
                raise ApiError("Password must be at least 6 characters")
            u["salt"], u["hash"] = hash_pw(s(body.get("password")))
        save_users(users)
        return {"ok": True, "message": "User updated", "users": [public_user(x) for x in users]}
    if method == "DELETE":
        if u["username"] == me["username"]:
            raise ApiError("You cannot delete your own account")
        if u["role"] == "admin" and len(admins) == 1:
            raise ApiError("Keep at least one admin")
        users = [x for x in users if x is not u]
        save_users(users)  # their login cookie stops working: the user no longer exists
        return {"ok": True, "message": "User deleted", "users": [public_user(x) for x in users]}
    raise ApiError("Not found", 404)


# Parts of the API only an admin may use (the "Manage" section: employees, locations, reports, settings).
ADMIN_ONLY = {"employees", "locations", "categories", "systems", "restore", "wipe", "reset", "users", "reports", "backup"}
STAFF_REPORTS = {"trash", "stock", "storage"}   # reports staff may open from the Trash tab and the Stock Transactions page


# ----------------------------------------------------------------- invoice uploads

def save_upload(body):
    name = os.path.basename(s(body.get("name"))) or "invoice"
    ext = os.path.splitext(name)[1].lower()
    if ext not in UPLOAD_TYPES:
        raise ApiError("Invoice must be a PDF or an image (PNG, JPG, WEBP, GIF)")
    try:
        raw = base64.b64decode(s(body.get("data")).split(",")[-1], validate=True)
    except (ValueError, TypeError):
        raise ApiError("Could not read the file")
    if not raw:
        raise ApiError("The file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ApiError("File is larger than %d MB" % (MAX_UPLOAD // (1024 * 1024)))
    fid = secrets.token_hex(12) + ext
    upload_put(fid, raw, name)
    return {"ok": True, "file": {"id": fid, "name": name}}


def upload_file(fid):
    if not re.match(r"^[0-9a-f]{24}\.[a-z]+$", fid or ""):
        raise ApiError("File not found", 404)
    raw = upload_get(fid)
    if raw is None:
        raise ApiError("File not found", 404)
    return raw


IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".webp", ".gif")


def clean_photo(v):
    """A product photo is an uploaded file (kept in MongoDB / data/uploads like invoices) that must be an image."""
    f = clean_file(v)
    if f and os.path.splitext(f["id"])[1] not in IMAGE_EXTS:
        raise ApiError("The product photo must be an image (PNG, JPG, WEBP, GIF)")
    return f


def clean_file(v):
    """Keep only a valid {id, name} reference to an uploaded invoice file."""
    if isinstance(v, dict) and re.match(r"^[0-9a-f]{24}\.[a-z]+$", s(v.get("id"))) and upload_exists(s(v.get("id"))):
        return {"id": s(v.get("id")), "name": s(v.get("name")) or "invoice"}
    return None


# ----------------------------------------------------------------- storage

def today():
    return date.today().isoformat()


def load_db():
    text = store_get("data")
    if text is None:  # first run: start from the demo data
        with open(DEMO_FILE, encoding="utf-8") as f:
            text = f.read()
        store_put("data", text)
    db = json.loads(text)
    migrate(db)
    return db


def save_db(db):
    migrate(db)
    store_put("data", json.dumps(db, indent=2, ensure_ascii=False))


# ----------------------------------------------------------------- data rules

def cat_type(db, c):
    return db.get("catTypes", {}).get(c, "Asset")


def is_location(db, loc):
    return loc in db["labs"]


def derive_status(db, a):
    """Available = in Inventory, Live = at a location, Assigned = with an employee.
    Repair and Dead are set manually / by maintenance and are kept."""
    if a.get("status") not in ("Repair", "Dead"):
        a["status"] = "Assigned" if a.get("employee") else ("Live" if is_location(db, a.get("location")) else "Available")


def migrate(d):
    """Bring any older data file up to the current shape. Safe to run many times."""
    for k in ["categories", "people", "assets", "systems", "transactions", "maintenance", "movements", "labs", "requests",
              "storage", "storeItems", "dailyEntries", "dayStatus"]:
        d.setdefault(k, [])
    dd = d.setdefault("dropdowns", {})
    for k, v in DEFAULT_DROPDOWNS.items():
        dd.setdefault(k, list(v))
    d.setdefault("catTypes", {})
    # Labs and office locations are one thing now: every place lives in d["labs"]; d["locations"] is only the store.
    for loc in d.get("locations", []):
        if loc != STORE and loc not in d["labs"]:
            d["labs"].append(loc)
    d["locations"] = [STORE]
    if not d["catTypes"]:
        d["categories"] = [CAT_RENAMES.get(c, c) for c in d["categories"]]
        for a in d["assets"]:
            a["category"] = CAT_RENAMES.get(a.get("category"), a.get("category"))
        for c in ASSET_CATS + COMPONENT_CATS:
            if c not in d["categories"]:
                d["categories"].append(c)
        d["categories"] = list(dict.fromkeys(d["categories"]))
        for c in d["categories"]:
            d["catTypes"][c] = "Component" if (c in COMPONENT_CATS or c == "Accessories") else "Asset"
    for c in d["categories"]:
        d["catTypes"].setdefault(c, "Asset")
    # records made before logins existed have no "by"; anything new without it is stamped in handle_api
    for k in ["movements", "transactions", "maintenance"]:
        for rec in d[k]:
            rec.setdefault("by", "")
    for a in d["assets"]:
        if a.get("status") == "Under Repair":
            a["status"] = "Repair"
        if a.get("status") == "Retired":
            a["status"] = "Dead"
        if not a.get("condition"):
            a["condition"] = "Not Working" if a.get("status") in ("Repair", "Dead") else "Working"
        if "warrantyYears" not in a:  # older data kept an end date: turn it into years from the purchase date
            a["warrantyYears"] = years_between(a.get("purchaseDate"), a.get("warranty"))
            start = to_date(a.get("purchaseDate"))
            a["warranty"] = add_years(start, a["warrantyYears"]).isoformat() if start and a["warrantyYears"] else ""
        derive_status(d, a)
        prune_systems(d, a)  # drop stale system parts left behind by older versions
        if a.get("status") == "Dead" and not a.get("deadDate"):
            moves = [m.get("date") for m in d["movements"] if m.get("assetId") == a["id"] and m.get("date")]
            a["deadDate"] = max(moves) if moves else (a.get("purchaseDate") or today())


def next_product_id(db, pcat):
    prefix = "CMP-" if pcat == "COMPONENT" else "AST-"
    rx = re.compile("^" + prefix + r"(\d+)$")
    nums = [int(m.group(1)) for a in db["assets"] for m in [rx.match(a.get("id", ""))] if m]
    return prefix + str(max([1000] + nums) + 1)


def find_asset(db, asset_id):
    for a in db["assets"]:
        if a["id"] == asset_id:
            return a
    raise ApiError("Product not found", 404)


def find_person(db, name=None, pid=None):
    for p in db["people"]:
        if (name is not None and p["name"] == name) or (pid is not None and p["id"] == pid):
            return p
    return None


def place_of(a):
    return a["employee"] + " · " + a["location"] if a.get("employee") else a.get("location", "")


def sync_repair(db, asset_id):
    """An open / in-progress case puts the product in Repair (Not Working); closing the last one restores it."""
    a = next((x for x in db["assets"] if x["id"] == asset_id), None)
    if not a or a.get("status") == "Dead":
        return
    open_case = any(m["assetId"] == asset_id and m["status"] != "Resolved" for m in db["maintenance"])
    if open_case:
        a["status"] = "Repair"
        a["condition"] = "Not Working"
    elif a.get("status") == "Repair":
        a["condition"] = "Working"
        a["status"] = ""
        derive_status(db, a)


def s(v):
    return str(v if v is not None else "").strip()


def num(v):
    try:
        return float(v) if "." in str(v) else int(v or 0)
    except (TypeError, ValueError):
        return 0


# ----------------------------------------------------------------- products

PRODUCT_FIELDS = ["name", "category", "brand", "model", "serial", "purchaseDate", "vendor", "invoice", "notes"]
MAX_WARRANTY_YEARS = 20


def add_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def years_between(start, end):
    a, b = to_date(start), to_date(end)
    return max(0, round((b - a).days / 365.25)) if a and b else 0


def warranty_state(a):
    left = days_to(a.get("warranty")) if a.get("warranty") else None
    return "No warranty" if left is None else ("Expired" if left < 0 else "Active")


def apply_warranty(a, body, old=None):
    """Warranty is kept as a number of years that starts on the purchase date. The end date
    ("warranty") is worked out from it and only used inside the app (expiry alerts, trash report)."""
    if "warrantyYears" in body:
        try:
            years = int(float(body.get("warrantyYears") or 0))
        except (TypeError, ValueError):
            raise ApiError("Warranty must be a number of years")
    elif old is not None:
        years = int(old.get("warrantyYears") or 0)
    else:  # older clients sent an end date
        years = years_between(a.get("purchaseDate"), body.get("warranty"))
    if years < 0 or years > MAX_WARRANTY_YEARS:
        raise ApiError("Warranty must be between 0 and %d years" % MAX_WARRANTY_YEARS)
    start = to_date(a.get("purchaseDate"))
    if years and not start:
        raise ApiError("Enter the purchase date: the warranty starts from it")
    a["warrantyYears"] = years
    a["warranty"] = add_years(start, years).isoformat() if years else ""


def add_product(db, body):
    pcat = "COMPONENT" if body.get("pcat") == "COMPONENT" else "ASSET"
    a = {k: s(body.get(k)) for k in PRODUCT_FIELDS}
    a["id"] = s(body.get("id")) or next_product_id(db, pcat)
    a["purchaseCost"] = num(body.get("purchaseCost"))
    a["invoiceFile"] = clean_file(body.get("invoiceFile"))
    a["photo"] = clean_photo(body.get("photo"))
    a["starOff"] = bool(body.get("starOff"))
    if not a["name"]:
        raise ApiError("Product name is required")
    if not a["category"]:
        raise ApiError("Select a product type")
    apply_warranty(a, body)
    want = "Component" if pcat == "COMPONENT" else "Asset"
    if a["category"] not in db["categories"]:
        db["categories"].append(a["category"])
        db["catTypes"][a["category"]] = want
    elif cat_type(db, a["category"]) != want:
        raise ApiError(a["category"] + " is not a " + want.lower() + " type")
    if any(x["id"] == a["id"] for x in db["assets"]):
        raise ApiError("That ID already exists")
    # A new product is never assigned: it waits in Inventory, Available (Working unless switched off).
    cond = "Not Working" if body.get("condition") == "Not Working" else "Working"
    a.update(location=STORE, status="Available", condition=cond, employee="", dept="", assignedDate="",
             addedBy=actor(), addedOn=today())
    db["assets"].append(a)
    db["movements"].append({"date": today(), "assetId": a["id"], "action": "Added to register",
                            "from": "—", "to": STORE, "notes": s(body.get("bulkNote"))})
    return "Product added successfully"


def add_products_bulk(db, body):
    """Add many identical products at once (e.g. 10 × RAM). Each gets its own ID; serials are optional, one per line."""
    try:
        qty = int(body.get("quantity") or 0)
    except (TypeError, ValueError):
        qty = 0
    if qty < 2 or qty > MAX_BULK:
        raise ApiError("Quantity must be between 2 and %d" % MAX_BULK)
    serials = [s(x) for x in (body.get("serials") or []) if s(x)]
    if len(serials) > qty:
        raise ApiError("More serial numbers (%d) than the quantity (%d)" % (len(serials), qty))
    if len(set(serials)) != len(serials):
        raise ApiError("Serial numbers must be different")
    pcat = "COMPONENT" if body.get("pcat") == "COMPONENT" else "ASSET"
    ids = []
    for i in range(qty):
        one = dict(body, id=next_product_id(db, pcat), serial=serials[i] if i < len(serials) else "",
                   bulkNote="Bulk add of %d" % qty)
        add_product(db, one)
        ids.append(one["id"])
    return "Added %d products (%s to %s)" % (qty, ids[0], ids[-1])


# ----------------------------------------------------------------- storage: cupboards > shelves > boxes > items
# db["storage"]: flat list of places {id, kind: cupboard|shelf|box, name, parent, location, notes}
# db["storeItems"]: what is kept there {id, place, name, quantity, remarks, productId, ...}
STORE_KINDS = {"cupboard": ("CB", None), "shelf": ("SH", "cupboard"), "box": ("BX", "shelf")}


def _place(db, pid, kind=None):
    for x in db["storage"]:
        if x["id"] == pid and (kind is None or x["kind"] == kind):
            return x
    raise ApiError("%s not found" % (kind or "Place").capitalize(), 404)


def _next_store_id(db, prefix, key="storage"):
    nums = [int(x["id"][len(prefix) + 1:]) for x in db[key] if re.match("^" + prefix + r"-\d+$", x.get("id", ""))]
    return "%s-%03d" % (prefix, max([0] + nums) + 1)


def place_path(db, pid):
    """(cupboard, shelf, box) records for a place id (missing levels are None)."""
    out = {"cupboard": None, "shelf": None, "box": None}
    x = next((y for y in db["storage"] if y["id"] == pid), None)
    while x:
        out[x["kind"]] = x
        x = next((y for y in db["storage"] if y["id"] == x.get("parent")), None)
    return out["cupboard"], out["shelf"], out["box"]


def place_label(db, pid):
    return " / ".join(x["name"] for x in place_path(db, pid) if x)


def storage_add(db, kind, body):
    if kind not in STORE_KINDS:
        raise ApiError("Unknown storage level")
    prefix, parent_kind = STORE_KINDS[kind]
    name = s(body.get("name"))
    if not name:
        raise ApiError("Enter a name")
    parent = ""
    if parent_kind:
        parent = _place(db, s(body.get("parent")), parent_kind)["id"]
    if any(x["kind"] == kind and x.get("parent", "") == parent and x["name"].lower() == name.lower() for x in db["storage"]):
        raise ApiError("%s '%s' already exists here" % (kind.capitalize(), name))
    rec = {"id": _next_store_id(db, prefix), "kind": kind, "name": name, "parent": parent,
           "location": s(body.get("location")) if kind == "cupboard" else "", "notes": s(body.get("notes")),
           "addedBy": actor(), "addedOn": today()}
    db["storage"].append(rec)
    return "%s '%s' added" % (kind.capitalize(), name)


def storage_rename(db, pid, body):
    x = _place(db, pid)
    name = s(body.get("name"))
    if not name:
        raise ApiError("Enter a name")
    x["name"] = name
    if "notes" in body:
        x["notes"] = s(body.get("notes"))
    if x["kind"] == "cupboard" and "location" in body:
        x["location"] = s(body.get("location"))
    x["updatedBy"] = actor()
    return "%s renamed to '%s'" % (x["kind"].capitalize(), name)


def storage_delete(db, pid):
    x = _place(db, pid)
    ids, grow = {x["id"]}, True
    while grow:
        more = {y["id"] for y in db["storage"] if y.get("parent") in ids} - ids
        grow = bool(more)
        ids |= more
    n_items = sum(1 for it in db["storeItems"] if it.get("place") in ids)
    db["storage"] = [y for y in db["storage"] if y["id"] not in ids]
    db["storeItems"] = [it for it in db["storeItems"] if it.get("place") not in ids]
    return "%s '%s' deleted%s" % (x["kind"].capitalize(), x["name"], (" with %d item(s)" % n_items) if n_items else "")


def _item_fields(db, it, body):
    place = _place(db, s(body.get("place", it.get("place"))))
    if place["kind"] == "cupboard":
        raise ApiError("Choose a shelf (or a box on a shelf) for the item")
    pid = s(body.get("productId", it.get("productId", "")))
    if pid:
        prod = find_asset(db, pid)
        other = next((o for o in db["storeItems"] if o.get("productId") == pid and o.get("id") != it.get("id")), None)
        if other:
            raise ApiError("%s is already stored in %s" % (pid, place_label(db, other["place"])))
        if prod.get("status") == "Dead":
            raise ApiError("%s is in Dead stock" % pid)
    name = s(body.get("name", it.get("name"))) or (find_asset(db, pid)["name"] if pid else "")
    if not name:
        raise ApiError("Enter the item name")
    it.update(place=place["id"], name=name, productId=pid,
              quantity=s(body.get("quantity", it.get("quantity", "1"))) or ("1" if pid else ""),
              remarks=s(body.get("remarks", it.get("remarks", ""))),
              category=s(body.get("category", it.get("category", ""))),
              condition=s(body.get("condition", it.get("condition", ""))))
    return it


def store_item_add(db, body):
    it = _item_fields(db, {"id": _next_store_id(db, "ITM", "storeItems")}, body)
    it.update(addedBy=actor(), addedOn=today())
    db["storeItems"].append(it)
    if it["productId"]:
        db["movements"].append({"date": today(), "assetId": it["productId"], "action": "Put in storage",
                                "from": "—", "to": place_label(db, it["place"]), "notes": ""})
    return "%s stored in %s" % (it["name"], place_label(db, it["place"]))


def store_item_update(db, iid, body):
    it = next((x for x in db["storeItems"] if x["id"] == iid), None)
    if not it:
        raise ApiError("Item not found", 404)
    old = it.get("place")
    _item_fields(db, it, body)
    it["updatedBy"] = actor()
    if it["productId"] and old != it["place"]:
        db["movements"].append({"date": today(), "assetId": it["productId"], "action": "Moved in storage",
                                "from": place_label(db, old), "to": place_label(db, it["place"]), "notes": ""})
    return "%s updated" % it["name"]


def store_item_delete(db, iid):
    it = next((x for x in db["storeItems"] if x["id"] == iid), None)
    if not it:
        raise ApiError("Item not found", 404)
    db["storeItems"].remove(it)
    return "%s removed from %s" % (it["name"], place_label(db, it["place"]))


def storage_rows(db, cupboard_id=None):
    """Rows for the storage report, in cupboard > shelf > box order (items directly on a shelf first)."""
    assets = {a["id"]: a for a in db["assets"]}
    kids = lambda pid, kind: [x for x in db["storage"] if x.get("parent") == pid and x["kind"] == kind]
    rows = []

    def item_row(cb, sh, bx, it):
        a = assets.get(it.get("productId")) or {}
        return [cb["name"], cb.get("location", ""), sh["name"], bx["name"] if bx else "", it["name"], it.get("quantity", ""),
                it.get("remarks", ""), it.get("productId", ""), it.get("category") or a.get("category", ""),
                " ".join(v for v in [a.get("brand", ""), a.get("model", "")] if v), a.get("serial", ""),
                it.get("condition") or a.get("condition", ""), a.get("status", ""), it.get("addedBy", ""), it.get("addedOn", "")]
    for cb in [x for x in db["storage"] if x["kind"] == "cupboard" and (not cupboard_id or x["id"] == cupboard_id)]:
        for sh in kids(cb["id"], "shelf"):
            for it in [i for i in db["storeItems"] if i.get("place") == sh["id"]]:
                rows.append(item_row(cb, sh, None, it))
            for bx in kids(sh["id"], "box"):
                items = [i for i in db["storeItems"] if i.get("place") == bx["id"]]
                for it in items:
                    rows.append(item_row(cb, sh, bx, it))
    return rows


STORAGE_COLS = [("cupboard", "Cupboard"), ("cbLocation", "Cupboard location"), ("shelf", "Shelf"), ("box", "Box"),
                ("name", "Name"), ("quantity", "Quantity"), ("remarks", "Remarks"), ("productId", "Product ID"),
                ("category", "Product type"), ("brandModel", "Brand / model"), ("serial", "Serial number"),
                ("condition", "Condition"), ("status", "Status"), ("addedBy", "Added by"), ("addedOn", "Added on")]


def storage_xlsx(db, qs):
    """Storage report workbook: one sheet per cupboard laid out like the paper register
    (shelf written once, then its items), plus an "All cupboards" sheet."""
    g = lambda k: (qs.get(k) or [""])[0]
    cols = [col(k, l, "date" if k == "addedOn" else "text") for k, l in STORAGE_COLS]
    sheets = []
    full = filter_report({"name": "storage", "title": "All cupboards", "columns": cols, "rows": storage_rows(db)}, qs)
    for cb in [x for x in db["storage"] if x["kind"] == "cupboard"]:
        rows = [r_ for r_ in full["rows"] if r_[0] == cb["name"]]
        filtered = any(g(k) for k in ("q", "df", "dt")) or any(k.startswith("f_") and g(k) for k in qs)
        if (g("cupboard") and g("cupboard") != cb["id"]) or (filtered and not rows):
            continue
        out, last = [], None
        for r_ in rows:
            out.append([r_[2] if r_[2] != last else ""] + r_[3:])
            last = r_[2]
        sheets.append({"title": cb["name"], "columns": cols[2:], "rows": out})
    sheets.append(dict(full, title="All cupboards"))
    return "assetdesk-storage-%s.xlsx" % today(), xlsx_bytes(sheets)


# ----------------------------------------------------------------- daily activity entry
ACTIVITIES = ["Class", "Seminar / Work Shop", "Marketing Support", "Course Preparation", "Self Learning / Knowledge Sharing",
              "Faculty Development", "Travelling Time", "Others", "Raise Complaint"]
PLACES = ["Center", "College", "Corporate", "Work from home"]
DAY_START = "09:00"
DEFAULT_DROPDOWNS = {  # admin edits these in Settings > Dropdown values
    "colleges": ["Head Office", "Partner College 1"],
    "depts": ["CSE", "IT", "ECE", "EEE", "MECH", "MBA", "MCA"],
    "sections": ["A", "B", "C", "D"],
    "yop": ["2025", "2026", "2027", "2028"],
    "courses": ["Python", "Java", "Networking (CCNA)", "Web Development", "Data Science"],
    "sessionTypes": ["Theory", "Lab / Practical", "Assessment", "Project"],
    "materialTypes": ["PPT", "Notes / PDF", "Lab manual", "Question bank", "Video"],
    "fdTypes": ["Team meeting", "Training attended", "Review meeting", "Break"],
    "travelModes": ["Bike", "Car", "Bus", "Train", "Auto / Cab", "Walk"],
    "othersHeadings": ["Lab maintenance", "System installation", "Inventory work", "Admin work", "Other"],
    "issueNames": ["System not working", "Network / Internet", "Power / UPS", "Projector / Display", "Software licence", "Other"],
}
ACTIVITY_REQUIRED = {  # field: label, per activity
    "Class": {"college": "College name", "dept": "Dept", "course": "Course", "topic": "Topic covered"},
    "Seminar / Work Shop": {"semType": "Type", "college": "College name", "dept": "Dept"},
    "Marketing Support": {"mktType": "Marketing type", "college": "College name / Database name", "totalCalls": "Total calls"},
    "Course Preparation": {"course": "Course ID", "details": "Session details"},
    "Self Learning / Knowledge Sharing": {"slType": "Type", "course": "Course ID", "details": "Session details"},
    "Faculty Development": {"fdType": "Type", "remarks": "Remarks"},
    "Travelling Time": {"fromPlace": "From place", "toPlace": "To place", "mode": "Mode of travel"},
    "Others": {"heading": "Heading"},
    "Raise Complaint": {"issueName": "Issue name", "issueRemarks": "Issue remarks"},
}


def _mins(t):
    m = re.match(r"^(\d{1,2}):(\d{2})$", s(t))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    return int(m.group(1)) * 60 + int(m.group(2))


def _who(body):
    """Whose entries: staff always themselves; an admin may pick another login."""
    u = s(body.get("user")) or ACTOR.get("username", "")
    if u != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only enter your own activities", 403)
    found = next((x for x in load_users() if x["username"] == u), None)
    if not found:
        raise ApiError("Unknown user")
    return found


def day_status(db, user, d):
    return next((x for x in db["dayStatus"] if x["user"] == user and x["date"] == d), None)


def _check_entry(db, e, ignore_id=None):
    if e["activity"] not in ACTIVITIES:
        raise ApiError("Choose an activity")
    if not to_date(e["date"]):
        raise ApiError("Choose the activity date")
    if e["date"] > today():
        raise ApiError("You cannot enter activities for a future date")
    a, b = _mins(e["timeFrom"]), _mins(e["timeTo"])
    if a is None:
        raise ApiError("Enter Time From as HH:MM")
    if b is None:
        raise ApiError("Enter Time To as HH:MM")
    if b <= a:
        raise ApiError("Time To must be after Time From")
    if e["place"] not in PLACES:
        raise ApiError("Choose where you worked (Center, College, Corporate or Work from home)")
    st = day_status(db, e["user"], e["date"])
    if st and st.get("declare") in ("Leave", "Week off"):
        raise ApiError("%s is declared as %s. Change Declare to None first." % (e["date"], st["declare"]))
    for k, label in ACTIVITY_REQUIRED[e["activity"]].items():
        if not s(e["fields"].get(k)):
            raise ApiError("%s is required" % label)
    if e["activity"] == "Travelling Time" and e["fields"].get("fromPlace") == e["fields"].get("toPlace"):
        raise ApiError("From place and To place must be different")
    if e.get("issue") == "Yes" and not s(e.get("issueText")):
        raise ApiError("Describe the issue you faced")
    for o in db["dailyEntries"]:
        if o["user"] == e["user"] and o["date"] == e["date"] and o["id"] != ignore_id:
            oa, ob = _mins(o["timeFrom"]), _mins(o["timeTo"])
            if a < ob and oa < b:
                raise ApiError("%s-%s overlaps your %s entry (%s-%s)" % (e["timeFrom"], e["timeTo"], o["activity"], o["timeFrom"], o["timeTo"]))
    e["minutes"] = b - a


def _entry_from(body, user):
    f = body.get("fields") if isinstance(body.get("fields"), dict) else {}
    return {"user": user["username"], "userName": user["name"], "date": s(body.get("date"))[:10], "activity": s(body.get("activity")),
            "timeFrom": s(body.get("timeFrom")).zfill(5), "timeTo": s(body.get("timeTo")).zfill(5), "place": s(body.get("place")) or "Center",
            "fields": {k: (s(v) if not isinstance(v, (int, float)) else v) for k, v in f.items() if k and len(k) < 40},
            "issue": "Yes" if body.get("issue") == "Yes" else "No", "issueText": s(body.get("issueText"))[:500]}


def daily_add(db, body):
    user = _who(body)
    e = _entry_from(body, user)
    e["id"] = _next_store_id(db, "DAY", "dailyEntries")
    _check_entry(db, e)
    e.update(addedBy=actor(), addedOn=today())
    db["dailyEntries"].append(e)
    return "%s %s-%s saved" % (e["activity"], e["timeFrom"], e["timeTo"])


def daily_update(db, eid, body):
    o = next((x for x in db["dailyEntries"] if x["id"] == eid), None)
    if not o:
        raise ApiError("Entry not found", 404)
    if o["user"] != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only change your own entries", 403)
    user = next((x for x in load_users() if x["username"] == o["user"]), {"username": o["user"], "name": o.get("userName", "")})
    e = _entry_from(dict(body, date=o["date"]), user)
    e["id"] = eid
    _check_entry(db, e, ignore_id=eid)
    o.update(e, updatedBy=actor(), updatedOn=today())
    return "%s %s-%s updated" % (e["activity"], e["timeFrom"], e["timeTo"])


def daily_delete(db, eid):
    o = next((x for x in db["dailyEntries"] if x["id"] == eid), None)
    if not o:
        raise ApiError("Entry not found", 404)
    if o["user"] != ACTOR.get("username") and ACTOR["role"] != "admin":
        raise ApiError("You can only delete your own entries", 403)
    db["dailyEntries"].remove(o)
    return "%s %s-%s deleted" % (o["activity"], o["timeFrom"], o["timeTo"])


def daily_declare(db, body):
    user = _who(body)
    d, dec = s(body.get("date"))[:10], s(body.get("declare"))
    if not to_date(d):
        raise ApiError("Choose the date")
    if dec not in ("", "None", "Leave", "Week off"):
        raise ApiError("Declare must be None, Leave or Week off")
    db["dayStatus"] = [x for x in db["dayStatus"] if not (x["user"] == user["username"] and x["date"] == d)]
    if dec in ("Leave", "Week off"):
        if any(x["user"] == user["username"] and x["date"] == d for x in db["dailyEntries"]):
            raise ApiError("Delete the entries of %s before declaring %s" % (d, dec))
        db["dayStatus"].append({"user": user["username"], "userName": user["name"], "date": d, "declare": dec, "by": actor()})
        return "%s declared as %s" % (d, dec)
    return "%s is a working day" % d


def set_dropdown(db, key, body):
    if key not in DEFAULT_DROPDOWNS:
        raise ApiError("Unknown list", 404)
    vals = [s(v) for v in (body.get("values") or []) if s(v)]
    db["dropdowns"][key] = list(dict.fromkeys(vals))
    return "List saved (%d values)" % len(db["dropdowns"][key])


def entry_details(e):
    f = e.get("fields", {})
    order = ["college", "dept", "section", "yop", "course", "session", "topic", "students", "semType", "role", "mktType", "totalCalls",
             "fresh", "gradeA", "gradeBplus", "gradeBminus", "gradeC", "gradeNR", "database", "slType", "sessionType", "materialType",
             "quantity", "stored", "details", "fdType", "fromPlace", "toPlace", "mode", "purpose", "heading", "issueName", "issueRemarks", "remarks"]
    names = {"semType": "type", "mktType": "type", "slType": "type", "fdType": "type", "gradeA": "A", "gradeBplus": "B+",
             "gradeBminus": "B-", "gradeC": "C", "gradeNR": "NR", "totalCalls": "calls", "stored": "stored at"}
    parts = [("%s: %s" % (names.get(k, k), f[k])) for k in order if s(f.get(k))]
    return "; ".join(parts)


def set_star(db, asset_id, body):
    """The gold warranty star can be hidden (or shown again) by hand for one product."""
    a = find_asset(db, asset_id)
    a["starOff"] = not body.get("on")
    return ("Warranty star shown for " if body.get("on") else "Warranty star removed from ") + a["name"]


# ----------------------------------------------------------------- import products from Excel / JSON / CSV
IMPORT_FIELDS = [  # (field, column title in the template, example, required)
    ("name", "Product name", "Dell Latitude 5440", True),
    ("category", "Product type", "Laptop", True),
    ("pcat", "Category (ASSET or COMPONENT)", "ASSET", False),
    ("brand", "Brand", "Dell", False),
    ("model", "Model", "Latitude 5440", False),
    ("serial", "Serial number", "DL-LT-55120", False),
    ("purchaseDate", "Purchase date (YYYY-MM-DD)", "2025-04-10", False),
    ("purchaseCost", "Purchase cost", 68500, False),
    ("vendor", "Vendor", "Dell India", False),
    ("invoice", "Invoice number", "INV-2291", False),
    ("warrantyYears", "Warranty (years)", 3, False),
    ("condition", "Condition (Working / Not Working)", "Working", False),
    ("notes", "Notes", "", False),
]
HEADER_ALIASES = {
    "name": ["productname", "name", "product", "item", "itemname", "device", "devicename"],
    "category": ["producttype", "type", "category", "devicetype", "itemtype"],
    "pcat": ["categoryassetorcomponent", "assetorcomponent", "pcat", "kind", "class", "group"],
    "brand": ["brand", "make", "manufacturer"],
    "model": ["model", "modelno", "modelnumber"],
    "serial": ["serialnumber", "serial", "serialno", "sn"],
    "purchaseDate": ["purchasedateyyyymmdd", "purchasedate", "purchasedon", "dateofpurchase", "date"],
    "purchaseCost": ["purchasecost", "cost", "price", "amount", "value"],
    "vendor": ["vendor", "supplier", "vendorsupplier"],
    "invoice": ["invoicenumber", "invoice", "invoiceno", "billno", "billnumber"],
    "warrantyYears": ["warrantyyears", "warranty", "warrantyyrs", "warrantyinyears"],
    "condition": ["conditionworkingnotworking", "condition", "working", "state"],
    "notes": ["notes", "note", "remarks", "comments", "description"],
}
MAX_IMPORT = 2000


def _key(h):
    return re.sub(r"[^a-z0-9]", "", str(h).lower())


def read_xlsx_rows(raw):
    """Rows (lists of cell values) of the first sheet of an .xlsx file, with the standard library only."""
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    rid = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id"
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile:
        raise ApiError("That is not a valid Excel .xlsx file (old .xls files: open in Excel and Save As .xlsx)")
    names = z.namelist()
    shared = []
    if "xl/sharedStrings.xml" in names:
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
    sheet = "xl/worksheets/sheet1.xml"
    try:  # the first sheet in workbook order
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        first = wb.find("m:sheets/m:sheet", ns).get(rid)
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        for rel in rels:
            if rel.get("Id") == first:
                t = rel.get("Target").lstrip("/")
                sheet = t if t.startswith("xl/") else "xl/" + t
    except (KeyError, AttributeError, ET.ParseError):
        pass
    if sheet not in names:
        raise ApiError("Could not find a sheet in that Excel file")
    rows = []
    for row in ET.fromstring(z.read(sheet)).iter("{%s}row" % ns["m"]):
        vals = {}
        for c in row.findall("m:c", ns):
            ref, t = c.get("r") or "", c.get("t")
            col = 0
            for ch in re.sub(r"\d", "", ref):
                col = col * 26 + ord(ch.upper()) - 64
            col = (col - 1) if col else len(vals)
            v = c.find("m:v", ns)
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
            elif t == "b" and v is not None:
                val = v.text == "1"
            elif v is not None and v.text is not None:
                val = v.text
                if t not in ("str", "e"):
                    try:
                        f = float(val)
                        val = int(f) if f.is_integer() else f
                    except ValueError:
                        pass
            else:
                val = ""
            vals[col] = val
        if vals:
            rows.append([vals.get(i, "") for i in range(max(vals) + 1)])
    return rows


def import_records(name, raw):
    """Turn an uploaded .xlsx / .json / .csv file into a list of {header: value} records."""
    ext = os.path.splitext(name.lower())[1]
    if ext == ".json":
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (ValueError, UnicodeDecodeError) as e:
            raise ApiError("The JSON file could not be read: %s" % e)
        if isinstance(data, dict):
            data = data.get("products") or data.get("items") or data.get("data") or [data]
        if not isinstance(data, list) or not all(isinstance(x, dict) for x in data):
            raise ApiError('JSON must be a list of products, e.g. [{"name": "...", "type": "Laptop"}]')
        return data
    if ext == ".csv":
        import csv
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig", errors="replace"))))
    elif ext in (".xlsx", ".xlsm"):
        rows = read_xlsx_rows(raw)
    else:
        raise ApiError("Upload an Excel (.xlsx), JSON (.json) or CSV (.csv) file")
    rows = [r_ for r_ in rows if any(str(x).strip() for x in r_)]
    if len(rows) < 2:
        raise ApiError("The file needs a header row and at least one product row")
    head = [str(h).strip() for h in rows[0]]
    return [{head[i]: (row[i] if i < len(row) else "") for i in range(len(head)) if head[i]} for row in rows[1:]]


def excel_date(v):
    if v in (None, ""):
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        from datetime import timedelta
        return (date(1899, 12, 30) + timedelta(days=int(v))).isoformat()
    t = s(v)
    m = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", t)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.match(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", t)  # dd/mm/yyyy (India)
        if not m:
            raise ApiError("Purchase date '%s' is not a date (use YYYY-MM-DD)" % t)
        d, mo, y = map(int, m.groups())
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        raise ApiError("Purchase date '%s' is not a real date" % t)


def map_record(db, rec):
    """One imported row -> the body that the Add Product form would send."""
    keys = {_key(k): v for k, v in rec.items()}
    body = {}
    for field, aliases in HEADER_ALIASES.items():
        for a in aliases:
            if a in keys and str(keys[a]).strip() != "":
                body[field] = keys[a]
                break
    body = {k: (v.strip() if isinstance(v, str) else v) for k, v in body.items()}
    if not body:
        return None
    if "purchaseDate" in body:
        body["purchaseDate"] = excel_date(body["purchaseDate"])
    if "purchaseCost" in body:
        try:
            body["purchaseCost"] = float(re.sub(r"[^0-9.]", "", str(body["purchaseCost"])) or 0)
        except ValueError:
            raise ApiError("Purchase cost '%s' is not a number" % body["purchaseCost"])
    if "warrantyYears" in body:
        m = re.match(r"^\s*(\d+(\.\d+)?)", str(body["warrantyYears"]))
        if not m:
            raise ApiError("Warranty '%s' must be a number of years" % body["warrantyYears"])
        body["warrantyYears"] = int(float(m.group(1)))
    # match the product type to an existing one, ignoring case
    cat = s(body.get("category"))
    for c in db["categories"]:
        if c.lower() == cat.lower():
            cat = c
    body["category"] = cat
    want = s(body.get("pcat")).upper()
    if want.startswith("COMP"):
        body["pcat"] = "COMPONENT"
    elif want.startswith("ASS"):
        body["pcat"] = "ASSET"
    else:
        body["pcat"] = "COMPONENT" if cat in db["categories"] and cat_type(db, cat) == "Component" else "ASSET"
    cond = s(body.get("condition")).lower().replace("-", " ")
    body["condition"] = "Not Working" if cond in ("not working", "no", "false", "0", "broken", "dead", "faulty") else "Working"
    body["bulkNote"] = "Imported from file"
    return body


def import_products(db, body):
    name = os.path.basename(s(body.get("name"))) or "products.xlsx"
    try:
        raw = base64.b64decode(s(body.get("data")).split(",")[-1], validate=True)
    except (ValueError, TypeError):
        raise ApiError("Could not read the file")
    if not raw:
        raise ApiError("The file is empty")
    if len(raw) > MAX_UPLOAD:
        raise ApiError("File is larger than %d MB" % (MAX_UPLOAD // (1024 * 1024)))
    records = import_records(name, raw)
    if len(records) > MAX_IMPORT:
        raise ApiError("At most %d products per file" % MAX_IMPORT)
    added, skipped = [], []
    admin = ACTOR["role"] == "admin"
    for i, rec in enumerate(records):
        row_no = i + 2 if not name.lower().endswith(".json") else i + 1
        try:
            one = map_record(db, rec)
            if one is None:
                continue
            if admin:
                add_product(db, one)
                added.append(db["assets"][-1]["id"])
            else:
                request_product(db, one, "single")
                added.append(db["requests"][-1]["id"])
        except ApiError as e:
            nm = next((v for k, v in rec.items() if _key(k) in HEADER_ALIASES["name"] and str(v).strip()), "")
            skipped.append({"row": row_no, "name": s(nm), "error": e.message})
    if not added and not skipped:
        raise ApiError("No products found in the file")
    what = "added to Inventory" if admin else "sent to the admin as requests"
    msg = "%d product%s %s" % (len(added), "" if len(added) == 1 else "s", what)
    if skipped:
        msg += ", %d row%s skipped" % (len(skipped), "" if len(skipped) == 1 else "s")
    return {"message": msg, "imported": added, "skipped": skipped}


def import_template():
    """The Excel template offered in the Import popup (headers, two example rows and a list of product types)."""
    cols = [{"key": f, "label": t, "type": "number" if isinstance(ex, (int, float)) else "text"} for f, t, ex, _ in IMPORT_FIELDS]
    rows = [[ex for _, _, ex, _ in IMPORT_FIELDS],
            ["Logitech K120 Keyboard", "Keyboard", "COMPONENT", "Logitech", "K120", "", "2025-05-02", 700, "Logitech", "INV-2302", 1, "Working", "for Lab 1"]]
    return xlsx_bytes([{"title": "Products", "columns": cols, "rows": rows}])


def set_condition(db, asset_id, body):
    a = find_asset(db, asset_id)
    cond = "Not Working" if body.get("condition") == "Not Working" else "Working"
    if a.get("status") == "Dead" and cond == "Working":
        raise ApiError("A dead product cannot be marked working")
    if a.get("status") == "Repair" and cond == "Working":
        raise ApiError("Resolve the open maintenance case to mark it working")
    a["condition"] = cond
    a["conditionBy"] = actor()
    return a["name"] + " marked " + cond.lower()


def update_product(db, asset_id, body):
    o = find_asset(db, asset_id)
    a = dict(o)
    for k in PRODUCT_FIELDS:
        if k in body:
            a[k] = s(body.get(k))
    a["purchaseCost"] = num(body.get("purchaseCost", o.get("purchaseCost")))
    a["location"] = s(body.get("location", o.get("location"))) or STORE
    a["status"] = s(body.get("status", o.get("status"))) or "Available"
    a["condition"] = s(body.get("condition", o.get("condition"))) or "Working"
    a["employee"] = s(body.get("employee", o.get("employee")))
    if "invoiceFile" in body:
        a["invoiceFile"] = clean_file(body.get("invoiceFile"))
    if "photo" in body:
        a["photo"] = clean_photo(body.get("photo"))
    if "starOff" in body:
        a["starOff"] = bool(body.get("starOff"))
    a["updatedBy"] = actor()
    if not a["name"]:
        raise ApiError("Product name is required")
    if not a["category"]:
        raise ApiError("Select a product type")
    apply_warranty(a, body, o)
    if a["category"] not in db["categories"]:
        db["categories"].append(a["category"])
        db["catTypes"][a["category"]] = "Component" if body.get("pcat") == "COMPONENT" else "Asset"
    if a["location"] != STORE and a["location"] not in db["labs"]:
        raise ApiError("Unknown location")
    if a["status"] not in STATUSES:
        raise ApiError("Unknown status")
    if a["status"] == "Dead":
        a["condition"] = "Not Working"
        if o.get("status") != "Dead":
            a.update(deadDate=today(), deadBy=actor(), deadReason=a.get("deadReason") or "Marked dead in the edit form")
    elif o.get("status") == "Dead":
        for k in ("deadDate", "deadBy", "deadReason"):
            a.pop(k, None)
    if a["employee"]:
        p = find_person(db, name=a["employee"])
        if not p:
            raise ApiError("Unknown employee")
        a["dept"] = p.get("dept", "")
    else:
        a["dept"] = ""
    derive_status(db, a)
    if o.get("location") != a["location"] or (o.get("employee") or "") != a["employee"]:
        if a["employee"] and o.get("employee") != a["employee"]:
            a["assignedDate"] = today()
            action = "Assigned"
        elif not a["employee"] and o.get("employee"):
            action = "Returned to store"
        else:
            action = "Transferred"
        if not a["employee"]:
            a["assignedDate"] = ""
        to = a["employee"] + " · " + a["dept"] + " · " + a["location"] if a["employee"] else a["location"]
        db["movements"].append({"date": today(), "assetId": asset_id, "action": action, "from": place_of(o),
                                "to": to, "notes": "Changed from product edit form"})
    o.update(a)
    return "Product updated"


def delete_product(db, asset_id):
    find_asset(db, asset_id)
    db["assets"] = [x for x in db["assets"] if x["id"] != asset_id]
    for sy in db["systems"]:
        sy["assetIds"] = [i for i in sy["assetIds"] if i != asset_id]
    return "Product deleted"


def assign(db, body):
    a = find_asset(db, s(body.get("assetId")))
    if a.get("status") == "Dead":
        raise ApiError("A dead product cannot be moved")
    act = s(body.get("action"))
    if act not in ASSIGN_ACTIONS:
        raise ApiError("Unknown action")
    dt = s(body.get("date")) or today()
    notes = s(body.get("notes"))
    frm = place_of(a)
    if act == "Assign to employee":
        p = find_person(db, name=s(body.get("person")))
        if not p:
            raise ApiError("Choose an employee")
        if a.get("status") == "Repair":
            raise ApiError("Device is under repair — resolve the maintenance case first")
        # an employee without a location keeps the device where it is
        a.update(employee=p["name"], dept=p.get("dept", ""), location=p.get("location") or a.get("location") or STORE,
                 status="Assigned", assignedDate=dt)
        to = p["name"] + " · " + p.get("dept", "") + " · " + a["location"]
    else:
        loc = STORE if act == "Return to store" else s(body.get("location"))
        if not loc:
            raise ApiError("Choose the new location")
        if loc != STORE and loc not in db["labs"]:
            raise ApiError("Unknown location")
        if act == "Transfer location" and loc == a.get("location"):
            raise ApiError("New location is the same as the current location")
        a["location"] = loc
        if act == "Return to store":
            a.update(employee="", dept="", assignedDate="")
            to = "Store · " + loc
        else:
            to = loc
        derive_status(db, a)
    db["movements"].append({"date": dt, "assetId": a["id"], "action": act, "from": frm, "to": to, "notes": notes})
    prune_systems(db, a)
    return "Asset movement recorded"


def system_of(db, asset_id):
    return next((x for x in db["systems"] if asset_id in x["assetIds"]), None)


def prune_systems(db, a):
    """Keep systems honest: a part must sit, unassigned, in the system's own lab."""
    for sy in db["systems"]:
        if a["id"] in sy["assetIds"] and (a.get("employee") or a.get("location") != sy["lab"]):
            sy["assetIds"] = [i for i in sy["assetIds"] if i != a["id"]]


def place_in_lab(db, a):
    sy = system_of(db, a["id"])
    return a["location"] + (" · " + sy["name"] if sy else "")


def shift_in_lab(db, a, sy, dt, notes):
    """Move a product between systems of the same lab (sy = None means 'Not in a system')."""
    frm = place_in_lab(db, a)
    for x in db["systems"]:
        x["assetIds"] = [i for i in x["assetIds"] if i != a["id"]]
    if sy:
        sy["assetIds"].append(a["id"])
    to = place_in_lab(db, a)
    if frm != to:
        db["movements"].append({"date": dt, "assetId": a["id"], "action": "Shift system", "from": frm, "to": to, "notes": notes})
    return frm != to


def move_many(db, body):
    """Basket drop on the Assignments page: move several products at once.
    target = {"type": "employee", "id": EMP} | {"type": "location", "name": LOC} | {"type": "inventory"}
             | {"type": "system", "id": SYS}  (put the products into that system, moving them to its lab first).
    Dropping on a location the product is already in takes it out of its system ("Not in a system").
    All or nothing: if any product cannot move, nothing is saved."""
    ids = [s(i) for i in body.get("assetIds") or []]
    if not ids:
        raise ApiError("The basket is empty")
    t = body.get("target") or {}
    kind = s(t.get("type"))
    dt = s(body.get("date")) or today()
    notes = s(body.get("notes")) or "Moved with the basket"
    if kind == "employee":
        p = find_person(db, pid=s(t.get("id")))
        if not p:
            raise ApiError("Unknown employee")
        req = {"action": "Assign to employee", "person": p["name"]}
        dest = p["name"]
    elif kind == "location":
        loc = s(t.get("name"))
        if loc not in db["labs"]:
            raise ApiError("Unknown location")
        req = {"action": "Transfer location", "location": loc}
        dest = loc
    elif kind == "inventory":
        req = {"action": "Return to store"}
        dest = STORE
    elif kind == "system":
        target_sys = next((x for x in db["systems"] if x["id"] == s(t.get("id"))), None)
        if not target_sys:
            raise ApiError("Unknown system")
        req = {"action": "Transfer location", "location": target_sys["lab"]}
        dest = target_sys["lab"] + " · " + target_sys["name"]
    else:
        raise ApiError("Unknown drop target")
    moved = 0
    target_sys = target_sys if kind == "system" else None
    for i in ids:
        a = find_asset(db, i)
        if kind == "employee" and a.get("employee") == req["person"]:
            continue
        if kind == "location" and a.get("location") == dest and not a.get("employee"):
            if system_of(db, i):  # same lab: take it out of its system
                if a.get("status") == "Dead":
                    raise ApiError(a["name"] + ": A dead product cannot be moved")
                shift_in_lab(db, a, None, dt, notes)
                moved += 1
            continue
        if kind == "system":
            if i in target_sys["assetIds"]:
                continue
            if a.get("status") == "Dead":
                raise ApiError(a["name"] + ": A dead product cannot be moved")
            if a.get("location") != target_sys["lab"] or a.get("employee"):
                had = a.get("employee")
                orig_from = place_of(a)
                if had and a.get("location") == target_sys["lab"]:
                    a["location"] = STORE
                try:
                    assign(db, dict(req, assetId=i, date=dt, notes=notes))
                except ApiError as e:
                    raise ApiError(a["name"] + ": " + e.message)
                if had:
                    db["movements"][-1]["from"] = orig_from
                    a.update(employee="", dept="", assignedDate="")
                    derive_status(db, a)
                db["movements"][-1]["to"] = dest
                for x in db["systems"]:
                    x["assetIds"] = [k for k in x["assetIds"] if k != i]
                target_sys["assetIds"].append(i)
            else:
                shift_in_lab(db, a, target_sys, dt, notes)
            moved += 1
            continue
        if kind == "inventory" and a.get("location") == STORE and not a.get("employee"):
            continue
        had_employee = kind == "location" and a.get("employee")
        orig_from = place_of(a)
        if had_employee and a.get("location") == dest:
            a["location"] = STORE  # same room: only taking it off the employee
        try:
            assign(db, dict(req, assetId=i, date=dt, notes=notes))
        except ApiError as e:
            raise ApiError(a["name"] + ": " + e.message)
        if had_employee:
            # moving a device into a location takes it off the employee
            db["movements"][-1]["from"] = orig_from
            a.update(employee="", dept="", assignedDate="")
            derive_status(db, a)
            prune_systems(db, a)
        moved += 1
    if not moved:
        raise ApiError("Those products are already at " + dest)
    return "%d product%s moved to %s" % (moved, "" if moved == 1 else "s", dest)


# ----------------------------------------------------------------- trash (dead stock) and lifetime

def to_date(v):
    try:
        return date.fromisoformat(s(v)[:10])
    except ValueError:
        return None


def span_text(days):
    y, rest = divmod(max(0, days), 365)
    m, d = divmod(rest, 30)
    parts = [("%d yr" % y) if y else "", ("%d mo" % m) if m else "", ("%d d" % d) if d and not y else ""]
    return " ".join(x for x in parts if x) or "0 d"


def place_kind(db, v):
    """What a "from" / "to" text in the movement log means: inventory, a location (or a system in it) or an employee."""
    v = s(v)
    head = v.split(" · ")[0]
    if not v or v in ("—", "-", "Trash") or head == STORE or head.startswith("Store"):
        return "inventory"
    if head in db["labs"]:
        return "location"
    return "employee" if " · " in v else "location"


def move_kind(db, m):
    act = m.get("action", "")
    if act == "Moved to Trash":
        return "dead"
    if act in ("Assign to employee", "Assigned"):
        return "employee"
    if act in ("Return to store", "Restored from Trash"):
        return "inventory"
    return place_kind(db, m.get("to"))


def lifetime(db, a):
    """Alive period, cost and usage of one product, worked out from its purchase date, movements and repairs."""
    moves = [m for m in db["movements"] if m.get("assetId") == a["id"] and to_date(m.get("date"))]
    moves.sort(key=lambda m: m["date"])
    start = to_date(a.get("purchaseDate")) or (to_date(moves[0]["date"]) if moves else None) or date.today()
    end = (to_date(a.get("deadDate")) if a.get("status") == "Dead" else None) or date.today()
    end = max(end, start)
    alive = (end - start).days
    days = {"inventory": 0, "location": 0, "employee": 0}
    # before its first recorded movement the product was where that movement took it from
    t, st = start, place_kind(db, moves[0].get("from")) if moves else ("employee" if a.get("employee") else
                                                                   "inventory" if a.get("location") == STORE else "location")
    for m in moves:
        d = min(max(to_date(m["date"]), start), end)
        if st in days:
            days[st] += (d - t).days
        t, st = d, move_kind(db, m)
    if st in days:
        days[st] += (end - t).days
    people = []
    for m in moves:
        for side in ("from", "to"):
            v = s(m.get(side))
            if (side == "to" and move_kind(db, m) == "employee") or (side == "from" and place_kind(db, v) == "employee"):
                n = v.split(" · ")[0]
                if n and n not in people:
                    people.append(n)
    if a.get("employee") and a["employee"] not in people:
        people.append(a["employee"])
    repairs = [x for x in db["maintenance"] if x.get("assetId") == a["id"]]
    repair_cost = sum(num(x.get("cost")) for x in repairs)
    cost = num(a.get("purchaseCost"))
    used = days["location"] + days["employee"]
    return {"start": start.isoformat(), "end": end.isoformat(), "aliveDays": alive, "alive": span_text(alive),
            "cost": cost, "repairs": len(repairs), "repairCost": repair_cost, "totalCost": cost + repair_cost,
            "costPerMonth": round((cost + repair_cost) / max(1, alive) * 30, 2),
            "days": days, "usedDays": used, "usagePct": round(100 * used / alive) if alive else 0,
            "employees": people, "moves": len(moves),
            "warrantyLeft": bool(a.get("warranty") and to_date(a.get("warranty")) and to_date(a.get("warranty")) > end)}


def trash_products(db, body):
    ids = [s(i) for i in body.get("assetIds") or []]
    if not ids:
        raise ApiError("Nothing to move to Trash")
    reason = s(body.get("reason")) or "Not working / end of life"
    dt = s(body.get("date")) or today()
    done = 0
    for i in ids:
        a = find_asset(db, i)
        if a.get("status") == "Dead":
            continue
        frm = place_of(a)
        a.update(status="Dead", condition="Not Working", employee="", dept="", assignedDate="", location=STORE,
                 deadDate=dt, deadReason=reason, deadBy=actor())
        prune_systems(db, a)
        db["movements"].append({"date": dt, "assetId": a["id"], "action": "Moved to Trash", "from": frm, "to": "Trash",
                                "notes": reason})
        done += 1
    if not done:
        raise ApiError("Those products are already in Trash")
    return "%d product%s moved to Trash" % (done, "" if done == 1 else "s")


def restore_product(db, asset_id):
    a = find_asset(db, asset_id)
    if a.get("status") != "Dead":
        raise ApiError("This product is not in Trash")
    for k in ("deadDate", "deadBy", "deadReason"):
        a.pop(k, None)
    a.update(status="Available", condition="Working", location=STORE, employee="", dept="")
    derive_status(db, a)
    db["movements"].append({"date": today(), "assetId": a["id"], "action": "Restored from Trash", "from": "Trash",
                            "to": STORE, "notes": "Back in service"})
    return a["name"] + " restored to Inventory"


# ----------------------------------------------------------------- staff product requests

def next_request_id(db):
    nums = [int(x["id"][4:]) for x in db["requests"] if re.match(r"^REQ-\d+$", x.get("id", ""))]
    return "REQ-" + str(max([0] + nums) + 1).zfill(3)


def request_product(db, body, kind):
    """Staff cannot add products directly: the form is checked, then saved as a request for an admin."""
    payload = {k: v for k, v in body.items() if k not in ("bulkNote",)}
    if kind == "single":
        payload.pop("id", None)  # the ID is given when the admin approves
    trial = copy.deepcopy(db)
    (add_products_bulk if kind == "bulk" else add_product)(trial, dict(payload))  # raises ApiError if invalid
    req = {"id": next_request_id(db), "kind": kind, "payload": payload, "status": "Pending",
           "requestedBy": actor(), "requestedOn": today(), "decidedBy": "", "decidedOn": "", "note": "", "result": ""}
    db["requests"].append(req)
    qty = int(body.get("quantity") or 0) if kind == "bulk" else 1
    return "Request %s sent to admin for approval (%s%s)" % (req["id"], ("%d × " % qty) if qty > 1 else "", s(body.get("name")))


def decide_request(db, rid, approve, body):
    req = next((x for x in db["requests"] if x["id"] == rid), None)
    if not req:
        raise ApiError("Request not found", 404)
    if req["status"] != "Pending":
        raise ApiError("This request was already " + req["status"].lower())
    req.update(decidedBy=actor(), decidedOn=today(), note=s(body.get("note")))
    if not approve:
        req["status"] = "Rejected"
        return "Request %s rejected" % rid
    before = {a["id"] for a in db["assets"]}
    payload = dict(req["payload"])
    try:
        if req["kind"] == "bulk":
            add_products_bulk(db, payload)
        else:
            add_product(db, payload)
    except ApiError as e:
        raise ApiError("Cannot approve: " + e.message)
    new_ids = [a["id"] for a in db["assets"] if a["id"] not in before]
    for a in db["assets"]:
        if a["id"] in new_ids:
            a["addedBy"], a["approvedBy"] = req["requestedBy"], actor()
    for m in db["movements"]:
        if m.get("assetId") in new_ids and m.get("action") == "Added to register" and "by" not in m:
            m["notes"] = ((m.get("notes") or "") + " · " if m.get("notes") else "") + \
                "Requested by %s (%s), approved by %s" % (req["requestedBy"], rid, actor())
    req["status"] = "Approved"
    req["result"] = new_ids[0] if len(new_ids) == 1 else "%s to %s" % (new_ids[0], new_ids[-1])
    return "Request %s approved: %s added" % (rid, req["result"])


# ----------------------------------------------------------------- stock transactions

def tx_from_body(body):
    t = {"type": s(body.get("type")) or TX_TYPES[0], "date": s(body.get("date")) or today(),
         "item": s(body.get("item")), "quantity": num(body.get("quantity")),
         "reference": s(body.get("reference")), "vendor": s(body.get("vendor")), "notes": s(body.get("notes"))}
    if not t["item"] or not t["quantity"] or t["quantity"] < 1:
        raise ApiError("Enter item and valid quantity")
    return t


def tx_index(db, i):
    i = int(i)
    if i < 0 or i >= len(db["transactions"]):
        raise ApiError("Transaction not found", 404)
    return i


# ----------------------------------------------------------------- maintenance

def maint_from_body(db, body):
    m = {"assetId": s(body.get("assetId")), "issue": s(body.get("issue")), "date": s(body.get("date")) or today(),
         "vendor": s(body.get("vendor")), "cost": num(body.get("cost")),
         "status": s(body.get("status")) or "Open", "resolution": s(body.get("resolution"))}
    find_asset(db, m["assetId"])
    if not m["issue"]:
        raise ApiError("Enter the issue description")
    if m["status"] not in MAINT_STATUSES:
        raise ApiError("Unknown status")
    return m


def find_maint(db, mid):
    m = next((x for x in db["maintenance"] if x["id"] == mid), None)
    if not m:
        raise ApiError("Maintenance case not found", 404)
    return m


def next_maint_id(db):
    nums = [int(x["id"][4:]) for x in db["maintenance"] if re.match(r"^MNT-\d+$", x.get("id", ""))]
    return "MNT-" + str(max([0] + nums) + 1).zfill(3)


# ----------------------------------------------------------------- employees, locations, categories, systems

def person_from_body(db, body):
    p = {"id": s(body.get("id")), "name": s(body.get("name")), "dept": s(body.get("dept")),
         "location": s(body.get("location"))}
    if not p["name"]:
        raise ApiError("Name is required")
    if p["location"] and p["location"] not in db["labs"]:
        raise ApiError("Unknown location")
    return p


def rename_location(db, old, new):
    for a in db["assets"]:
        if a.get("location") == old:
            a["location"] = new
    for p in db["people"]:
        if p.get("location") == old:
            p["location"] = new
    for sy in db["systems"]:
        if sy.get("lab") == old:
            sy["lab"] = new


def system_from_body(db, body, current=None):
    loc = current["lab"] if current else s(body.get("location"))
    if loc not in db["labs"]:
        raise ApiError("Unknown location")
    name = s(body.get("name"))
    if not name:
        raise ApiError("System name required")
    if any(x["lab"] == loc and x is not current and x["name"].lower() == name.lower() for x in db["systems"]):
        raise ApiError("A system with this name already exists at this location")
    taken = {i for x in db["systems"] if x is not current for i in x["assetIds"]}
    ids = [s(i) for i in body.get("assetIds") or []]
    for i in ids:
        a = find_asset(db, i)
        if a.get("location") != loc:
            raise ApiError(a["name"] + " is not at " + loc)
        if i in taken:
            raise ApiError(a["name"] + " is already in another system")
    return loc, name, ids


# ----------------------------------------------------------------- reports

def days_to(d):
    try:
        return (date.fromisoformat(d) - date.today()).days
    except (TypeError, ValueError):
        return None


def log_entries(db):
    o = []
    for m in db["movements"]:
        o.append({"k": "Movement", "date": m.get("date", ""), "event": m.get("action", ""), "id": m.get("assetId", ""),
                  "move": (m.get("from") or "—") + " → " + (m.get("to") or "—"), "info": m.get("notes", ""),
                  "by": m.get("by", "")})
    for i, t in enumerate(db["transactions"]):
        o.append({"k": "Stock", "date": t.get("date", ""), "event": t.get("type", ""),
                  "item": t.get("item", "") + (" × " + str(t["quantity"]) if t.get("quantity") else ""),
                  "move": "—", "info": " · ".join(x for x in [t.get("reference"), t.get("vendor"), t.get("notes")] if x),
                  "tx": i, "by": t.get("by", "")})
    for m in db["maintenance"]:
        o.append({"k": "Maintenance", "date": m.get("date", ""), "event": "Maintenance · " + m.get("status", ""),
                  "id": m.get("assetId", ""), "move": "—",
                  "info": " · ".join(x for x in [m.get("issue"), m.get("vendor"), ("₹" + str(m["cost"])) if m.get("cost") else ""] if x),
                  "by": m.get("updatedBy") or m.get("by", "")})
    o.reverse()
    o.sort(key=lambda e: e["date"] or "", reverse=True)
    return o


def filter_logs(db, logs, q="", kind="", frm="", to="", status=""):
    q = (q or "").lower()
    assets = {a["id"]: a for a in db["assets"]}
    out = []
    for e in logs:
        a = assets.get(e.get("id"))
        if status and not (a and a["status"] == status):
            continue
        if kind and e["k"] != kind:
            continue
        if frm and e["date"] < frm:
            continue
        if to and e["date"] > to:
            continue
        hay = " ".join(str(x or "") for x in [e["event"], a and a["name"], a and a.get("serial"), a and a.get("employee"),
                                               e.get("id"), e.get("item"), e["move"], e["info"]]).lower()
        if q and q not in hay:
            continue
        out.append(e)
    return out


def stats(db):
    a = db["assets"]
    cnt = lambda f: sum(1 for x in a if f(x))
    t = date.today()
    months = []
    for i in range(6, -1, -1):
        y, m = t.year, t.month - i
        while m <= 0:
            m += 12
            y -= 1
        months.append((f"{y}-{m:02d}", date(y, m, 1).strftime("%b")))
    chart = []
    for key, label in months:
        received = sum(num(x.get("quantity")) for x in db["transactions"]
                       if (x.get("date") or "").startswith(key) and re.search("Purchase|Stock In", x.get("type", ""), re.I))
        received += sum(1 for x in db["movements"] if (x.get("date") or "").startswith(key) and x.get("action") == "Added to register")
        assigned = sum(1 for x in db["movements"] if (x.get("date") or "").startswith(key) and re.match("assign", x.get("action", ""), re.I))
        chart.append({"label": label, "received": received, "assigned": assigned})
    summary = []
    for typ in ["Asset", "Component"]:
        for c in db["categories"]:
            if cat_type(db, c) != typ:
                continue
            items = [x for x in a if x.get("category") == c]
            row = {"category": c, "type": typ, "total": len(items),
                   "working": sum(1 for x in items if x.get("condition") != "Not Working"),
                   "notWorking": sum(1 for x in items if x.get("condition") == "Not Working")}
            for st in STATUSES:
                row[st] = sum(1 for x in items if x.get("status") == st)
            summary.append(row)
    return {
        "total": len(a),
        "assets": cnt(lambda x: cat_type(db, x.get("category")) == "Asset"),
        "components": cnt(lambda x: cat_type(db, x.get("category")) == "Component"),
        "working": cnt(lambda x: x.get("condition") != "Not Working"),
        "notWorking": cnt(lambda x: x.get("condition") == "Not Working"),
        "byStatus": {st: cnt(lambda x, st=st: x.get("status") == st) for st in STATUSES},
        "maintOpen": sum(1 for m in db["maintenance"] if m.get("status") != "Resolved"),
        "maintDone": sum(1 for m in db["maintenance"] if m.get("status") == "Resolved"),
        "warrantySoon": cnt(lambda x: x.get("warranty") and days_to(x["warranty"]) is not None and 0 <= days_to(x["warranty"]) <= 60),
        "chart": chart,
        "categorySummary": summary,
    }


def state(db):
    return {"db": db, "stats": stats(db), "logs": log_entries(db), "store": STORE, "today": today(), "maxUpload": MAX_UPLOAD, "storage": STORAGE_NAME,
            "life": {a["id"]: lifetime(db, a) for a in db["assets"] if a.get("status") == "Dead"},
            "nextIds": {"ASSET": next_product_id(db, "ASSET"), "COMPONENT": next_product_id(db, "COMPONENT")},
            "users": [public_user(u) for u in load_users()] if ACTOR.get("role") == "admin" else [],
            "activities": ACTIVITIES, "places": PLACES, "dayStart": DAY_START}


# ----------------------------------------------------------------- reports (shown in the app, exported to Excel)

REPORTS = [
    ("summary", "Inventory summary", "Products per type: total, working, not working, each status and value."),
    ("assets", "Asset register", "Every product with ID, serial, type, purchase details, location, assignment and status."),
    ("assignments", "Employee allocation", "Products currently with an employee, with department and location."),
    ("locations", "Products by location", "Each location (and Inventory): systems, products, working / not working and value."),
    ("maintenance", "Maintenance", "Repair cases: issue, vendor, cost, status and who logged / resolved them."),
    ("transactions", "Stock transactions", "Purchases, receipts, returns and adjustments with references."),
    ("movements", "Movement history", "Every add, assign, shift, return and trash move, newest first, with who did it."),
    ("stock", "Stock log", "All device logs together: movements, stock transactions and maintenance."),
    ("trash", "Dead stock", "Products in Trash: life span, cost, repairs and usage."),
    ("requests", "Product requests", "Staff requests and the admin decisions."),
    ("daily", "Daily activity", "Everyone's daily entries: date, person, time slot, hours, activity, place, details and issues."),
    ("storage", "Storage (cupboards)", "Everything kept in cupboards: cupboard, shelf, box, name, quantity, remarks and product details."),
]
REPORT_NAMES = {k: t for k, t, _ in REPORTS}


def col(key, label, typ="text"):
    return {"key": key, "label": label, "type": typ}


def build_report(db, kind, qs=None):
    """One report as {name, title, description, columns, rows}; the same data feeds the screen and the Excel file."""
    qs = qs or {}
    assets = {a["id"]: a for a in db["assets"]}
    aname = lambda i: (assets.get(i) or {}).get("name", "")
    if kind == "summary":
        cols = [col("type", "Product type"), col("category", "Category"), col("total", "Total", "number"),
                col("working", "Working", "number"), col("notWorking", "Not working", "number")] + \
               [col(st, st, "number") for st in STATUSES] + [col("value", "Purchase value", "money")]
        rows = []
        for r_ in stats(db)["categorySummary"]:
            value = sum(num(a.get("purchaseCost")) for a in db["assets"] if a.get("category") == r_["category"])
            rows.append([r_["type"], r_["category"], r_["total"], r_["working"], r_["notWorking"]] +
                        [r_[st] for st in STATUSES] + [value])
    elif kind == "assets":
        cols = [col("id", "ID"), col("name", "Name"), col("ptype", "Product type"), col("category", "Category"),
                col("brand", "Brand"), col("model", "Model"), col("serial", "Serial"), col("status", "Status"),
                col("condition", "Condition"), col("location", "Location"), col("employee", "Employee"),
                col("dept", "Department"), col("purchaseDate", "Purchase date", "date"), col("cost", "Purchase cost", "money"),
                col("vendor", "Vendor"), col("invoice", "Invoice no."), col("invoiceFile", "Invoice file", "file"),
                col("photo", "Photo", "image"),
                col("warrantyYears", "Warranty (years)", "number"), col("warrantyState", "Warranty"), col("addedBy", "Added by"), col("approvedBy", "Approved by")]
        rows = [[a["id"], a.get("name"), cat_type(db, a.get("category")), a.get("category"), a.get("brand"), a.get("model"),
                 a.get("serial"), a.get("status"), a.get("condition"), a.get("location"), a.get("employee"), a.get("dept"),
                 a.get("purchaseDate"), num(a.get("purchaseCost")), a.get("vendor"), a.get("invoice"),
                 a.get("invoiceFile") or "", a.get("photo") or "", a.get("warrantyYears") or 0, warranty_state(a), a.get("addedBy"), a.get("approvedBy")]
                for a in reversed(db["assets"])]
    elif kind == "assignments":
        cols = [col("id", "Asset ID"), col("name", "Asset"), col("category", "Category"), col("employee", "Employee"),
                col("dept", "Department"), col("location", "Location"), col("assignedDate", "Assigned on", "date"),
                col("cost", "Value", "money")]
        rows = [[a["id"], a.get("name"), a.get("category"), a.get("employee"), a.get("dept"), a.get("location"),
                 a.get("assignedDate"), num(a.get("purchaseCost"))] for a in db["assets"] if a.get("employee")]
        rows.sort(key=lambda x: (x[3] or "", x[0]))
    elif kind == "locations":
        cols = [col("location", "Location"), col("systems", "Systems", "number"), col("products", "Products", "number"),
                col("assets", "Assets", "number"), col("components", "Components", "number"),
                col("withEmp", "With employees", "number"), col("working", "Working", "number"),
                col("notWorking", "Not working", "number"), col("value", "Value", "money")]
        rows = []
        for loc in [STORE] + db["labs"]:
            items = [a for a in db["assets"] if a.get("location") == loc and a.get("status") != "Dead"]
            rows.append([loc, sum(1 for x in db["systems"] if x.get("lab") == loc), len(items),
                         sum(1 for a in items if cat_type(db, a.get("category")) == "Asset"),
                         sum(1 for a in items if cat_type(db, a.get("category")) == "Component"),
                         sum(1 for a in items if a.get("employee")),
                         sum(1 for a in items if a.get("condition") != "Not Working"),
                         sum(1 for a in items if a.get("condition") == "Not Working"),
                         sum(num(a.get("purchaseCost")) for a in items)])
    elif kind == "maintenance":
        cols = [col("id", "Case"), col("assetId", "Asset ID"), col("asset", "Asset"), col("issue", "Issue"),
                col("date", "Date", "date"), col("vendor", "Vendor"), col("cost", "Cost", "money"), col("status", "Status"),
                col("resolution", "Resolution"), col("by", "Logged by"), col("resolvedBy", "Resolved by")]
        rows = [[m.get("id"), m.get("assetId"), aname(m.get("assetId")), m.get("issue"), m.get("date"), m.get("vendor"),
                 num(m.get("cost")), m.get("status"), m.get("resolution"), m.get("by"), m.get("resolvedBy")]
                for m in reversed(db["maintenance"])]
    elif kind == "transactions":
        cols = [col("date", "Date", "date"), col("type", "Type"), col("item", "Item"), col("quantity", "Quantity", "number"),
                col("reference", "Reference"), col("vendor", "Vendor"), col("notes", "Notes"), col("by", "By")]
        rows = [[t.get("date"), t.get("type"), t.get("item"), num(t.get("quantity")), t.get("reference"), t.get("vendor"),
                 t.get("notes"), t.get("by")] for t in sorted(db["transactions"], key=lambda t: t.get("date") or "", reverse=True)]
    elif kind == "movements":
        cols = [col("date", "Date", "date"), col("assetId", "Asset ID"), col("asset", "Asset"), col("action", "Action"),
                col("from", "From"), col("to", "To"), col("notes", "Notes"), col("by", "By")]
        ms = list(enumerate(db["movements"]))
        ms.sort(key=lambda x: (x[1].get("date") or "", x[0]), reverse=True)
        rows = [[m.get("date"), m.get("assetId"), aname(m.get("assetId")), m.get("action"), m.get("from"), m.get("to"),
                 m.get("notes"), m.get("by")] for _, m in ms]
    elif kind == "stock":
        g = lambda k: (qs.get(k) or [""])[0]
        logs = filter_logs(db, log_entries(db), g("q"), g("kind"), g("from"), g("to"), g("status"))
        cols = [col("date", "Date", "date"), col("event", "Event"), col("by", "By"), col("item", "Device / Item"),
                col("id", "Asset ID"), col("move", "From → To"), col("info", "Details"), col("status", "Current status")]
        rows = [[e["date"], e["event"], e.get("by", ""), aname(e.get("id")) or e.get("item", ""), e.get("id", ""), e["move"],
                 e["info"], (assets.get(e.get("id")) or {}).get("status", "")] for e in logs]
    elif kind == "trash":
        cols = [col("id", "ID"), col("name", "Product"), col("category", "Category"), col("purchaseDate", "Purchased", "date"),
                col("deadDate", "Dead on", "date"), col("aliveDays", "Alive (days)", "number"), col("alive", "Alive"),
                col("cost", "Purchase cost", "money"), col("repairs", "Repairs", "number"), col("repairCost", "Repair cost", "money"),
                col("totalCost", "Total cost", "money"), col("costPerMonth", "Cost per month", "money"),
                col("usagePct", "Usage", "pct"), col("employees", "Used by"), col("reason", "Reason"), col("deadBy", "Marked dead by")]
        dead = sorted([a for a in db["assets"] if a.get("status") == "Dead"], key=lambda a: a.get("deadDate") or "", reverse=True)
        rows = []
        for a in dead:
            lf = lifetime(db, a)
            rows.append([a["id"], a.get("name"), a.get("category"), a.get("purchaseDate"), a.get("deadDate"), lf["aliveDays"],
                         lf["alive"], lf["cost"], lf["repairs"], lf["repairCost"], lf["totalCost"], lf["costPerMonth"],
                         lf["usagePct"], ", ".join(lf["employees"]), a.get("deadReason"), a.get("deadBy")])
    elif kind == "requests":
        cols = [col("id", "Request"), col("kind", "Kind"), col("product", "Product"), col("category", "Category"),
                col("qty", "Quantity", "number"), col("requestedBy", "Requested by"), col("requestedOn", "Requested on", "date"),
                col("status", "Status"), col("decidedBy", "Decided by"), col("decidedOn", "Decided on", "date"),
                col("note", "Note"), col("result", "Product IDs")]
        rows = [[q.get("id"), "Bulk" if q.get("kind") == "bulk" else "Single", q.get("payload", {}).get("name"),
                 q.get("payload", {}).get("category"), num(q.get("payload", {}).get("quantity")) or 1, q.get("requestedBy"),
                 q.get("requestedOn"), q.get("status"), q.get("decidedBy"), q.get("decidedOn"), q.get("note"), q.get("result")]
                for q in reversed(db["requests"])]
    elif kind == "daily":
        cols = [col("date", "Date", "date"), col("person", "Person"), col("timeFrom", "From"), col("timeTo", "To"),
                col("hours", "Hours", "number"), col("activity", "Activity"), col("place", "Worked at"),
                col("details", "Details"), col("issue", "Issue faced"), col("issueText", "Issue details")]
        ents = sorted(db["dailyEntries"], key=lambda e: (e["date"], e.get("userName", ""), e["timeFrom"]), reverse=True)
        rows = [[e["date"], e.get("userName") or e["user"], e["timeFrom"], e["timeTo"], round(e.get("minutes", 0) / 60.0, 2),
                 e["activity"], e["place"], entry_details(e), e.get("issue", "No"), e.get("issueText", "")] for e in ents]
        rows += [[x["date"], x.get("userName") or x["user"], "", "", 0, x["declare"], "", "Declared by " + x.get("by", ""), "", ""]
                 for x in db["dayStatus"]]
        rows.sort(key=lambda r_: (r_[0], r_[1], r_[2]), reverse=True)
    elif kind == "storage":
        cols = [col(k, l, "date" if k == "addedOn" else "text") for k, l in STORAGE_COLS]
        rows = storage_rows(db, (qs.get("cupboard") or [""])[0] or None)
    else:
        raise ApiError("Unknown report", 404)
    rows = [["" if v is None else v for v in row] for row in rows]
    return {"name": kind, "title": REPORT_NAMES[kind], "description": next(d for k, _, d in REPORTS if k == kind),
            "columns": cols, "rows": rows}


def report_list(db):
    return [{"name": k, "title": t, "description": d, "count": len(build_report(db, k)["rows"])} for k, t, d in REPORTS]


def xlsx_col(i):
    name = ""
    i += 1
    while i:
        i, rem = divmod(i - 1, 26)
        name = chr(65 + rem) + name
    return name


def xlsx_bytes(reports):
    """A real .xlsx workbook (one sheet per report) built with the standard library only."""
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
              '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<numFmts count="2"><numFmt numFmtId="164" formatCode="&quot;₹&quot;#,##0.00"/>'
              '<numFmt numFmtId="165" formatCode="0&quot;%&quot;"/></numFmts>'
              '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>'
              '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
              '<font><b/><sz val="14"/><name val="Calibri"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF2D79DF"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="6"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/>'
              '<xf numFmtId="164" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="3" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="165" fontId="0" fillId="0" borderId="0" xfId="0" applyNumberFormat="1"/>'
              '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    style_of = {"money": 2, "number": 3, "pct": 4}
    used, sheets = set(), []
    for rep in reports:
        title = re.sub(r"[\[\]:*?/\\]", " ", rep["title"])[:31] or "Sheet"
        base, n = title, 2
        while title.lower() in used:
            title = (base[:28] + " " + str(n)); n += 1
        used.add(title.lower())
        cols, rows = rep["columns"], rep["rows"]

        def cell(ref, v, typ, header=False):
            if header:
                return '<c r="%s" t="inlineStr" s="1"><is><t>%s</t></is></c>' % (ref, xml_escape(str(v)))
            if isinstance(v, (int, float)) and not isinstance(v, bool) and typ in style_of:
                return '<c r="%s" s="%d"><v>%s</v></c>' % (ref, style_of[typ], repr(float(v)) if isinstance(v, float) else v)
            if v == "" or v is None:
                return ""
            text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(v))
            return '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, xml_escape(text))
        xml_rows = ['<row r="1">' + "".join(cell(xlsx_col(i) + "1", c["label"], "", True) for i, c in enumerate(cols)) + "</row>"]
        for ri, row in enumerate(rows, start=2):
            xml_rows.append('<row r="%d">' % ri + "".join(cell(xlsx_col(i) + str(ri), v, cols[i]["type"]) for i, v in enumerate(row)) + "</row>")
        widths = []
        for i, c in enumerate(cols):
            w = max([len(c["label"])] + [len(str(r_[i])) for r_ in rows[:500]]) + 3
            widths.append('<col min="%d" max="%d" width="%d" customWidth="1"/>' % (i + 1, i + 1, min(max(w, 9), 60)))
        last = xlsx_col(max(len(cols) - 1, 0)) + str(max(len(rows) + 1, 1))
        sheets.append((title, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                       '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                       '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
                       '</sheetView></sheetViews><cols>%s</cols><sheetData>%s</sheetData><autoFilter ref="A1:%s"/></worksheet>'
                       % ("".join(widths), "".join(xml_rows), last)))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join('<Override PartName="/xl/worksheets/sheet%d.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' % (i + 1)
                             for i in range(len(sheets))) + '</Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
                   '</Relationships>')
        z.writestr("xl/workbook.xml", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join('<sheet name="%s" sheetId="%d" r:id="rId%d"/>' % (xml_escape(t, {'"': "&quot;"}), i + 1, i + 1)
                             for i, (t, _) in enumerate(sheets)) + '</sheets><definedNames>'
                   + "".join('<definedName name="_xlnm._FilterDatabase" localSheetId="%d" hidden="1">\'%s\'!$A$1:$%s$%d</definedName>'
                             % (i, xml_escape(t).replace("'", "''"), xlsx_col(max(len(rep["columns"]) - 1, 0)), max(len(rep["rows"]) + 1, 1))
                             for i, ((t, _), rep) in enumerate(zip(sheets, reports))) + '</definedNames></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels", '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join('<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet%d.xml"/>' % (i + 1, i + 1)
                             for i in range(len(sheets)))
                   + '<Relationship Id="rId%d" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' % (len(sheets) + 1)
                   + '</Relationships>')
        z.writestr("xl/styles.xml", styles)
        for i, (_, xml) in enumerate(sheets):
            z.writestr("xl/worksheets/sheet%d.xml" % (i + 1), xml)
    return buf.getvalue()


def cell_text(v):
    return v.get("name", "") if isinstance(v, dict) else v


def filter_report(rep, qs):
    """Apply the Reports page filters: f_<column>=value, a date range (dcol, df, dt) and a search text (q)."""
    g = lambda k: (qs.get(k) or [""])[0]
    cols = rep["columns"]
    keep = []
    want = {c["key"]: g("f_" + c["key"]) for c in cols if g("f_" + c["key"])}
    dcol = next((i for i, c in enumerate(cols) if c["key"] == g("dcol")), None)
    df, dt, q = g("df"), g("dt"), g("q").strip().lower()
    for row in rep["rows"]:
        vals = {c["key"]: row[i] for i, c in enumerate(cols)}
        if any(str(cell_text(vals.get(k)) or "") != v for k, v in want.items()):
            continue
        if dcol is not None:
            d = str(row[dcol] or "")[:10]
            if (df and (not d or d < df)) or (dt and (not d or d > dt)):
                continue
        if q and not any(q in str(cell_text(v) or "").lower() for v in row):
            continue
        keep.append(row)
    return dict(rep, rows=keep)


def report_xlsx(db, name, qs):
    plain = lambda rep: dict(rep, rows=[[cell_text(v) for v in row] for row in rep["rows"]])
    if name == "all":
        reps = [plain(build_report(db, k)) for k, _, _ in REPORTS if k != "stock"]
        return "assetdesk-all-reports-%s.xlsx" % today(), xlsx_bytes(reps)
    if name == "storage":
        return storage_xlsx(db, qs)
    rep = plain(filter_report(build_report(db, name, qs), qs))
    return "assetdesk-%s-%s.xlsx" % (name, today()), xlsx_bytes([rep])


# ----------------------------------------------------------------- bulk delete (Settings > Delete data)

WIPE_SCOPES = {
    "employees": "All employees",
    "locations": "All locations",
    "products": "All products (assets and components)",
    "assets": "All assets",
    "components": "All components",
    "shiftlogs": "All shift logs",
    "all": "All data",
}


def remove_assets(db, keep):
    """Delete every product for which keep(a) is False, plus its systems links, repairs and shift logs."""
    gone = {a["id"] for a in db["assets"] if not keep(a)}
    db["assets"] = [a for a in db["assets"] if a["id"] not in gone]
    for sy in db["systems"]:
        sy["assetIds"] = [i for i in sy["assetIds"] if i not in gone]
    db["maintenance"] = [m for m in db["maintenance"] if m.get("assetId") not in gone]
    db["movements"] = [m for m in db["movements"] if m.get("assetId") not in gone]
    return len(gone)


def wipe(db, body):
    """Delete one or more kinds of data (multi-select). Requires the word "delete" as confirmation."""
    scopes = body.get("scopes") or ([body["scope"]] if body.get("scope") else [])
    scopes = [s(x) for x in scopes]
    if not scopes or any(x not in WIPE_SCOPES for x in scopes):
        raise ApiError("Choose what to delete")
    if s(body.get("confirm")).lower() != "delete":
        raise ApiError('Type "delete" to confirm')
    if "all" in scopes:
        return wipe_one(db, "all")
    # products first, so "locations"/"employees" messages count what is left
    order = ["products", "assets", "components", "shiftlogs", "employees", "locations"]
    return " · ".join(wipe_one(db, x) for x in order if x in scopes)


def wipe_one(db, scope):
    if scope == "employees":
        n = len(db["people"])
        for a in db["assets"]:
            if a.get("employee"):
                a.update(employee="", dept="", assignedDate="")
                derive_status(db, a)
        db["people"] = []
        return "Deleted %d employees; their products stay where they are, unassigned" % n
    if scope == "locations":
        n = len(db["labs"])
        for a in db["assets"]:
            if a.get("location") in db["labs"]:
                a["location"] = STORE
                derive_status(db, a)
        for p in db["people"]:
            p["location"] = ""
        db["labs"], db["systems"] = [], []
        return "Deleted %d locations; their products moved to Inventory" % n
    if scope == "products":
        n = remove_assets(db, lambda a: False)
        db["systems"] = []
        return "Deleted %d products" % n
    if scope == "assets":
        return "Deleted %d assets" % remove_assets(db, lambda a: cat_type(db, a.get("category")) != "Asset")
    if scope == "components":
        return "Deleted %d components" % remove_assets(db, lambda a: cat_type(db, a.get("category")) != "Component")
    if scope == "shiftlogs":
        n = len(db["movements"])
        db["movements"] = []
        return "Deleted %d shift logs" % n
    # all data: keep only the category list (it feeds the Product type dropdown)
    for k in ["people", "labs", "assets", "systems", "transactions", "maintenance", "movements", "requests"]:
        db[k] = []
    return "All data deleted (categories kept)"


# ----------------------------------------------------------------- API routing

def handle_api(method, parts, body, qs):
    """parts = path segments after /api. Returns (message, db_changed)."""
    db = load_db()
    res, p = None, parts
    if method == "GET" and p == ["state"]:
        return state(db)

    if p[0] == "products":
        if method == "POST" and len(p) == 1:
            res = add_product(db, body) if ACTOR["role"] == "admin" else request_product(db, body, "single")
        elif method == "POST" and p == ["products", "bulk"]:
            res = add_products_bulk(db, body) if ACTOR["role"] == "admin" else request_product(db, body, "bulk")
        elif method == "POST" and p == ["products", "import"]:
            res = import_products(db, body)
        elif method == "POST" and len(p) == 3 and p[2] == "condition":
            res = set_condition(db, p[1], body)
        elif method == "POST" and len(p) == 3 and p[2] == "star":
            res = set_star(db, p[1], body)
        elif method == "PUT" and len(p) == 2:
            res = update_product(db, p[1], body)
        elif method == "DELETE" and len(p) == 2:
            res = delete_product(db, p[1])
    elif p[0] == "daily":
        if method == "POST" and p == ["daily"]:
            res = daily_add(db, body)
        elif method == "PUT" and len(p) == 2:
            res = daily_update(db, p[1], body)
        elif method == "DELETE" and len(p) == 2:
            res = daily_delete(db, p[1])
        elif method == "POST" and p == ["daily", "declare"]:
            res = daily_declare(db, body)
    elif p[0] == "dropdowns" and len(p) == 2 and method == "PUT":
        if ACTOR["role"] != "admin":
            raise ApiError("Only an admin can change the dropdown values", 403)
        res = set_dropdown(db, p[1], body)
    elif p[0] == "storage":
        if method == "POST" and len(p) == 2 and p[1] in STORE_KINDS:
            res = storage_add(db, p[1], body)
        elif method == "POST" and p == ["storage", "items"]:
            res = store_item_add(db, body)
        elif len(p) == 3 and p[1] == "items" and method == "PUT":
            res = store_item_update(db, p[2], body)
        elif len(p) == 3 and p[1] == "items" and method == "DELETE":
            res = store_item_delete(db, p[2])
        elif len(p) == 2 and method == "PUT":
            res = storage_rename(db, p[1], body)
        elif len(p) == 2 and method == "DELETE":
            if ACTOR["role"] != "admin":
                raise ApiError("Only an admin can delete cupboards, shelves or boxes", 403)
            res = storage_delete(db, p[1])
    elif p[0] == "requests" and len(p) == 3 and method == "POST":
        if p[2] in ("approve", "reject"):
            if ACTOR["role"] != "admin":
                raise ApiError("Only an admin can approve or reject requests", 403)
            res = decide_request(db, p[1], p[2] == "approve", body)
        elif p[2] == "cancel":
            req = next((x for x in db["requests"] if x["id"] == p[1]), None)
            if not req or req["status"] != "Pending":
                raise ApiError("Only a pending request can be cancelled")
            if req["requestedBy"] != actor() and ACTOR["role"] != "admin":
                raise ApiError("You can only cancel your own requests", 403)
            req.update(status="Cancelled", decidedBy=actor(), decidedOn=today())
            res = "Request %s cancelled" % p[1]
    elif p == ["assign"] and method == "POST":
        res = assign(db, body)
    elif p == ["trash"] and method == "POST":
        res = trash_products(db, body)
    elif p[0] == "trash" and len(p) == 3 and p[2] == "restore" and method == "POST":
        if ACTOR["role"] != "admin":
            raise ApiError("Only an admin can restore products from Trash", 403)
        res = restore_product(db, p[1])
    elif p == ["move"] and method == "POST":
        res = move_many(db, body)
    elif p[0] == "transactions":
        if method == "POST" and len(p) == 1:
            db["transactions"].append(tx_from_body(body))
            res = "Transaction saved"
        elif method == "PUT" and len(p) == 2:
            i = tx_index(db, p[1])
            db["transactions"][i] = dict(tx_from_body(body), by=db["transactions"][i].get("by", ""), updatedBy=actor())
            res = "Transaction updated"
        elif method == "DELETE" and len(p) == 2:
            db["transactions"].pop(tx_index(db, p[1]))
            res = "Transaction deleted"
    elif p[0] == "maintenance":
        if method == "POST" and len(p) == 1:
            m = maint_from_body(db, body)
            m["id"] = next_maint_id(db)
            db["maintenance"].append(m)
            sync_repair(db, m["assetId"])
            res = "Maintenance case logged"
        elif method == "POST" and len(p) == 3 and p[2] == "resolve":
            m = find_maint(db, p[1])
            m["status"] = "Resolved"
            m["resolvedBy"] = actor()
            sync_repair(db, m["assetId"])
            res = "Maintenance marked resolved"
        elif method == "PUT" and len(p) == 2:
            m = find_maint(db, p[1])
            old = m["assetId"]
            m.update(maint_from_body(db, body))
            m["updatedBy"] = actor()
            if m["status"] == "Resolved" and not m.get("resolvedBy"):
                m["resolvedBy"] = actor()
            sync_repair(db, old)
            sync_repair(db, m["assetId"])
            res = "Maintenance updated"
        elif method == "DELETE" and len(p) == 2:
            m = find_maint(db, p[1])
            db["maintenance"] = [x for x in db["maintenance"] if x is not m]
            sync_repair(db, m["assetId"])
            res = "Maintenance record deleted"
    elif p[0] == "employees":
        if method == "POST" and len(p) == 1:
            np = person_from_body(db, dict(body, location=""))  # a new employee starts with no location
            if not np["id"]:
                raise ApiError("Employee ID is required")
            if find_person(db, pid=np["id"]):
                raise ApiError("Employee ID already exists")
            db["people"].append(np)
            res = "Employee added"
        elif method == "PUT" and len(p) == 2:
            cur = find_person(db, pid=p[1])
            if not cur:
                raise ApiError("Employee not found", 404)
            np = person_from_body(db, dict(body, id=cur["id"]))
            for a in db["assets"]:
                if a.get("employee") == cur["name"]:
                    a["employee"], a["dept"] = np["name"], np["dept"]
            cur.update(np)
            res = "Employee updated"
        elif method == "DELETE" and len(p) == 2:
            cur = find_person(db, pid=p[1])
            if not cur:
                raise ApiError("Employee not found", 404)
            if any(a.get("employee") == cur["name"] for a in db["assets"]):
                raise ApiError("Reassign or return this employee’s assets first")
            db["people"] = [x for x in db["people"] if x is not cur]
            res = "Employee removed"
    elif p[0] == "locations":
        if method == "POST" and len(p) == 1:
            name = s(body.get("name"))
            if not name:
                raise ApiError("Location name required")
            if name.lower() == STORE.lower() or any(x.lower() == name.lower() for x in db["labs"]):
                raise ApiError("Location exists")
            db["labs"].append(name)
            res = "Location added"
        elif method == "PUT" and len(p) == 2:
            old, name = p[1], s(body.get("name"))
            if old not in db["labs"]:
                raise ApiError("Location not found", 404)
            if not name:
                raise ApiError("Location name required")
            if name.lower() == STORE.lower() or any(x.lower() == name.lower() and x != old for x in db["labs"]):
                raise ApiError("Location exists")
            db["labs"][db["labs"].index(old)] = name
            rename_location(db, old, name)
            res = "Location updated"
        elif method == "DELETE" and len(p) == 2:
            old = p[1]
            if old not in db["labs"]:
                raise ApiError("Location not found", 404)
            if any(x.get("location") == old for x in db["people"]):
                raise ApiError("Move employees out of this location first")
            if any(a.get("location") == old for a in db["assets"]):
                raise ApiError("Move the hardware out of this location before removing it")
            db["labs"].remove(old)
            db["systems"] = [x for x in db["systems"] if x.get("lab") != old]
            res = "Location removed"
    elif p[0] == "categories":
        if method == "POST" and len(p) == 1:
            name, typ = s(body.get("name")), ("Component" if body.get("type") == "Component" else "Asset")
            if not name:
                raise ApiError("Category name required")
            if any(c.lower() == name.lower() for c in db["categories"]):
                raise ApiError("Category already exists")
            db["categories"].append(name)
            db["catTypes"][name] = typ
            res = "Category added"
        elif method == "POST" and len(p) == 3 and p[2] == "toggle":
            c = p[1]
            if c not in db["categories"]:
                raise ApiError("Category not found", 404)
            db["catTypes"][c] = "Component" if cat_type(db, c) == "Asset" else "Asset"
            res = c + " is now a " + db["catTypes"][c].lower()
        elif method == "PUT" and len(p) == 2:
            old, name = p[1], s(body.get("name"))
            if old not in db["categories"]:
                raise ApiError("Category not found", 404)
            if not name:
                raise ApiError("Name required")
            if any(c.lower() == name.lower() and c != old for c in db["categories"]):
                raise ApiError("Already exists")
            typ = cat_type(db, old)
            db["categories"][db["categories"].index(old)] = name
            db["catTypes"].pop(old, None)
            db["catTypes"][name] = typ
            for a in db["assets"]:
                if a.get("category") == old:
                    a["category"] = name
            res = "Category updated"
        elif method == "DELETE" and len(p) == 2:
            c = p[1]
            if any(a.get("category") == c for a in db["assets"]):
                raise ApiError("Cannot remove a category currently used by products")
            db["categories"] = [x for x in db["categories"] if x != c]
            db["catTypes"].pop(c, None)
            res = "Category removed"
    elif p[0] == "systems":
        if method == "POST" and len(p) == 1:
            loc, name, ids = system_from_body(db, body)
            nums = [int(x["id"][4:]) for x in db["systems"] if re.match(r"^SYS-\d+$", x.get("id", ""))]
            db["systems"].append({"id": "SYS-" + str(max([0] + nums) + 1).zfill(3), "lab": loc, "name": name, "assetIds": ids})
            res = "System added"
        elif method in ("PUT", "DELETE") and len(p) == 2:
            cur = next((x for x in db["systems"] if x["id"] == p[1]), None)
            if not cur:
                raise ApiError("System not found", 404)
            if method == "PUT":
                _, cur["name"], cur["assetIds"] = system_from_body(db, body, cur)
                res = "System updated"
            else:
                db["systems"] = [x for x in db["systems"] if x is not cur]
                res = "System deleted"
    elif p == ["restore"] and method == "POST":
        if not isinstance(body.get("assets"), list) or not isinstance(body.get("categories"), list):
            raise ApiError("Invalid backup file")
        db = body
        res = "Backup restored"
    elif p == ["wipe"] and method == "POST":
        res = wipe(db, body)
    elif p == ["reset"] and method == "POST":
        with open(DEMO_FILE, encoding="utf-8") as f:
            db = json.load(f)
        res = "Demo data restored"

    if res is None:
        raise ApiError("Not found", 404)
    if p[0] not in ("restore", "reset"):
        for k in ["movements", "transactions", "maintenance"]:
            for rec in db.get(k, []):
                if "by" not in rec:
                    rec["by"] = actor()
    save_db(db)
    if isinstance(res, dict):  # e.g. an import: message plus details
        return dict(res, ok=True, state=state(db))
    return {"ok": True, "message": res, "state": state(db)}


MIME = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".json": "application/json; charset=utf-8", ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon"}


class Handler(BaseHTTPRequestHandler):
    def secure_flag(self):
        # on https (Vercel) the login cookie is marked Secure
        return "; Secure" if self.headers.get("X-Forwarded-Proto", "").lower() == "https" else ""

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.command, self.path))

    def send(self, code, data, ctype="application/json; charset=utf-8", extra=None):
        raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(raw)

    def cookie(self, name):
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == name:
                return v
        return ""

    def route(self, method):
        url = urlparse(self.path)
        path = url.path
        qs = parse_qs(url.query)
        if path.startswith("/api/"):
            parts = [unquote(x) for x in path[5:].strip("/").split("/") if x]
            try:
                if not parts:
                    raise ApiError("Not found", 404)
                body = {}
                length = int(self.headers.get("Content-Length") or 0)
                if length > MAX_UPLOAD * 2:
                    raise ApiError("Request too large", 413)
                if length:
                    body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
                with LOCK:
                    # ---- login / logout (no session needed)
                    if parts == ["login"] and method == "POST":
                        u = check_login(body.get("username"), body.get("password"))
                        if not u:
                            raise ApiError("Wrong username or password", 401)
                        token = make_token(u)
                        return self.send(200, {"ok": True, "user": public_user(u)}, extra={
                            "Set-Cookie": "ad_session=%s; Path=/; HttpOnly; SameSite=Strict%s" % (token, self.secure_flag())})
                    token = self.cookie("ad_session")
                    if parts == ["logout"] and method == "POST":
                        return self.send(200, {"ok": True}, extra={"Set-Cookie": "ad_session=; Path=/; Max-Age=0; SameSite=Strict"})
                    me = user_for_token(token)
                    if not me:
                        raise ApiError("Please log in", 401)
                    staff_report = parts[0] == "reports" and len(parts) == 2 and parts[1].replace(".xlsx", "") in STAFF_REPORTS
                    if parts[0] in ADMIN_ONLY and me["role"] != "admin" and not staff_report:
                        raise ApiError("Only an admin can do that", 403)
                    if method == "DELETE" and parts[0] == "products" and me["role"] != "admin":
                        raise ApiError("Only an admin can delete products", 403)
                    ACTOR["name"], ACTOR["role"], ACTOR["username"] = me["name"], me["role"], me["username"]
                    if parts == ["me"]:
                        return self.send(200, {"ok": True, "user": public_user(me)})
                    if parts[0] == "users":
                        return self.send(200, users_api(method, parts, body, me))
                    if parts == ["uploads"] and method == "POST":
                        return self.send(200, save_upload(body))
                    if method == "GET" and parts[0] == "uploads" and len(parts) == 2:
                        raw = upload_file(parts[1])
                        return self.send(200, raw, UPLOAD_TYPES.get(os.path.splitext(parts[1])[1], "application/octet-stream"),
                                         {"Content-Disposition": "inline"})
                    if method == "GET" and parts[0] == "reports":
                        db_ = load_db()
                        if len(parts) == 1:
                            return self.send(200, {"ok": True, "reports": report_list(db_)})
                        if parts[1].endswith(".xlsx"):
                            name, data = report_xlsx(db_, parts[1][:-5], qs)
                            return self.send(200, data, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                             {"Content-Disposition": 'attachment; filename="%s"' % name})
                        return self.send(200, dict(build_report(db_, parts[1], qs), ok=True))
                    if method == "GET" and parts == ["products", "template.xlsx"]:
                        return self.send(200, import_template(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                                         {"Content-Disposition": 'attachment; filename="assetdesk-import-template.xlsx"'})
                    if method == "GET" and parts == ["backup"]:
                        return self.send(200, json.dumps(load_db(), indent=2, ensure_ascii=False), "application/json; charset=utf-8",
                                         {"Content-Disposition": 'attachment; filename="assetdesk-backup.json"'})
                    out = handle_api(method, parts, body, qs)
                    st = out.get("state") if "state" in out else out
                    st["me"] = public_user(me)
                    return self.send(200, out)
            except ApiError as e:
                return self.send(e.code, {"ok": False, "error": e.message})
            except (ValueError, KeyError, TypeError) as e:
                return self.send(400, {"ok": False, "error": "Bad request: %s" % e})
            except OSError as e:
                traceback.print_exc()
                msg = ("The server could not save to its data folder (%s): %s" % (DATA_DIR, e.strerror or e))
                if ON_VERCEL and not USE_MONGO:
                    msg = ("Vercel cannot save files. Add MONGODB_URI in Vercel > Settings > Environment Variables, "
                           "then redeploy.")
                return self.send(500, {"ok": False, "error": msg})
            except MongoProblem as e:
                return self.send(500, {"ok": False, "error": str(e)})
            except Exception as e:  # never drop the connection without telling the user why
                if type(e).__module__.split(".")[0] in ("pymongo", "gridfs", "bson"):
                    traceback.print_exc()
                    return self.send(500, {"ok": False, "error": "MongoDB Atlas problem: %s. Check the connection string and "
                                           "password in MONGODB_URI (.env or Vercel settings) and that Atlas Network Access allows this computer "
                                           "(0.0.0.0/0 for Vercel)." %
                                           str(e).split(",")[0][:300]})
                traceback.print_exc()
                return self.send(500, {"ok": False, "error": "Server error: %s: %s" % (type(e).__name__, e)})
        if method != "GET":
            return self.send(405, {"error": "Method not allowed"})
        rel = "index.html" if path in ("/", "") else unquote(path.lstrip("/"))
        full = os.path.realpath(os.path.join(STATIC_DIR, rel))
        if not full.startswith(os.path.realpath(STATIC_DIR) + os.sep) or not os.path.isfile(full):
            return self.send(404, "Not found", "text/plain; charset=utf-8")
        with open(full, "rb") as f:
            self.send(200, f.read(), MIME.get(os.path.splitext(full)[1], "application/octet-stream"))

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_DELETE(self):
        self.route("DELETE")


def app(environ, start_response):
    """WSGI entry point (Vercel imports this through api/index.py). Runs the same Handler without a socket."""
    from email.message import Message
    from http import HTTPStatus
    h = Handler.__new__(Handler)
    method = environ.get("REQUEST_METHOD", "GET").upper()
    h.command = method
    h.path = (environ.get("PATH_INFO") or "/") + ("?" + environ["QUERY_STRING"] if environ.get("QUERY_STRING") else "")
    hdr = Message()
    for k, v in environ.items():
        if k.startswith("HTTP_"):
            hdr[k[5:].replace("_", "-").title()] = v
    for k in ("CONTENT_TYPE", "CONTENT_LENGTH"):
        if environ.get(k):
            hdr[k.replace("_", "-").title()] = environ[k]
    h.headers = hdr
    h.rfile = environ["wsgi.input"]
    out = {}

    def send(code, data, ctype="application/json; charset=utf-8", extra=None):
        raw = data if isinstance(data, bytes) else (json.dumps(data, ensure_ascii=False) if not isinstance(data, str) else data).encode("utf-8")
        headers = [("Content-Type", ctype), ("Content-Length", str(len(raw))), ("Cache-Control", "no-store")]
        headers += list((extra or {}).items())
        out.update(code=code, headers=headers, raw=raw)

    h.send = send
    if method in ("GET", "POST", "PUT", "DELETE"):
        h.route(method)
    else:
        send(405, {"error": "Method not allowed"})
    code = out.get("code", 500)
    start_response("%d %s" % (code, HTTPStatus(code).phrase), out.get("headers", []))
    return [out.get("raw", b"")]


def main():
    port = int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].isdigit() else 8000
    if USE_MONGO:
        print("Connecting to MongoDB Atlas ...")
    try:
        with LOCK:
            save_db(load_db())  # create / upgrade the inventory (data/data.json or Atlas)
            save_users(load_users())  # create the default admin / staff accounts
            moved = copy_local_uploads_to_mongo()
    except MongoProblem as e:
        sys.exit(str(e))
    except Exception as e:
        if USE_MONGO and type(e).__module__.split(".")[0] in ("pymongo", "gridfs", "bson"):
            sys.exit("Cannot connect to MongoDB Atlas: %s\nCheck MONGODB_URI in .env (user, password) and Atlas > Network Access." % e)
        raise
    print("Data is stored in: " + (STORAGE_NAME + " (database '%s')" % mongo().name if USE_MONGO else os.path.abspath(DATA_DIR)))
    if USE_MONGO and moved:
        print("Copied %d invoice file(s) from data/uploads into MongoDB Atlas" % moved)
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = "http://localhost:%d" % port
    print("AssetDesk is running at " + url + "  (press Ctrl+C to stop)")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")


if __name__ == "__main__":
    main()
