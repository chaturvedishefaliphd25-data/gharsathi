"""GharSathi prototype backend.

Rule-based Hindi / English / Hinglish intent parser + JSON file storage.
Needs no API keys. Speech-to-text happens in the browser (or via Wispr Flow dictation).
"""
import difflib
import json
import os
import re
import threading
import uuid
from datetime import date, datetime, timedelta

from flask import Flask, jsonify, request

app = Flask(__name__, static_folder="static", static_url_path="")
DATA_FILE = os.environ.get("DATA_FILE", "data/db.json")
DEFAULT_LANG = os.environ.get("DEFAULT_LANGUAGE", "hi-IN")
LOCK = threading.Lock()

# canonical item -> (spoken names in Hindi / English / Hinglish, default unit)
CATALOG = {
    "milk": (["milk", "doodh", "dudh"], "litre"),
    "curd": (["curd", "dahi", "yogurt"], "packet"),
    "cooking oil": (["cooking oil", "oil", "tel", "teel"], "bottle"),
    "vegetables": (["vegetables", "vegetable", "veggies", "sabzi", "sabji", "sabziyan"], "kg"),
    "detergent": (["detergent", "washing powder", "surf"], "packet"),
    "rice": (["rice", "chawal"], "kg"),
    "wheat flour": (["wheat flour", "atta", "flour"], "kg"),
    "sugar": (["sugar", "cheeni", "chini"], "kg"),
    "tea": (["tea", "chai", "chai patti"], "packet"),
    "salt": (["salt", "namak"], "packet"),
    "lentils": (["lentils", "dal", "daal"], "kg"),
    "bread": (["bread", "pav"], "packet"),
    "eggs": (["eggs", "egg", "anda", "ande"], "dozen"),
    "onions": (["onions", "onion", "pyaaz", "pyaz"], "kg"),
    "potatoes": (["potatoes", "potato", "aloo", "alu"], "kg"),
    "tomatoes": (["tomatoes", "tomato", "tamatar"], "kg"),
    "soap": (["soap", "sabun"], "piece"),
    "toothpaste": (["toothpaste", "paste"], "piece"),
    "gas cylinder": (["gas cylinder", "cylinder", "gas"], "cylinder"),
}
ALIAS = {a: name for name, (aliases, _) in CATALOG.items() for a in aliases}
ALIASES_LONGEST_FIRST = sorted(ALIAS, key=len, reverse=True)
NUM = {"one": 1, "ek": 1, "two": 2, "do": 2, "three": 3, "teen": 3, "four": 4, "char": 4,
       "chaar": 4, "five": 5, "paanch": 5, "half": 0.5, "aadha": 0.5}
UNIT_RE = r"packets?|kg|kilos?|litres?|liters?|bottles?|dozen|pieces?|bags?|boxes|cylinders?"
UNIT_FIX = {"kilo": "kg", "kilos": "kg", "liter": "litre", "liters": "litre", "litres": "litre"}


def uid():
    return uuid.uuid4().hex[:8]


def now():
    return datetime.now().isoformat(timespec="seconds")


def seed():
    tomorrow = (date.today() + timedelta(days=1)).isoformat()

    def inv(name, qty, unit, low_at=1):
        return {"name": name, "qty": qty, "unit": unit, "low_at": low_at}

    return {
        "inventory": [inv("milk", 1, "litre"), inv("cooking oil", 1, "bottle"),
                      inv("rice", 5, "kg", 2), inv("wheat flour", 3, "kg", 2),
                      inv("sugar", 1, "kg"), inv("tea", 1, "packet"),
                      inv("detergent", 0, "packet"), inv("onions", 2, "kg", 1)],
        "shopping": [
            {"id": uid(), "name": "vegetables", "qty": 1, "unit": "kg", "status": "pending",
             "added_by": "Mummy", "ts": now()},
            {"id": uid(), "name": "sugar", "qty": 1, "unit": "kg", "status": "pending",
             "added_by": "Papa", "ts": now()},
        ],
        "reminders": [{"id": uid(), "text": "Buy tea", "date": tomorrow, "slot": "morning",
                       "done": False, "by": "Dadi"}],
        "activity": [{"who": "Papa", "what": "added sugar to the list", "ts": now()}],
    }


def save(db):
    os.makedirs(os.path.dirname(DATA_FILE) or ".", exist_ok=True)
    tmp = DATA_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATA_FILE)


def load():
    if not os.path.exists(DATA_FILE):
        save(seed())
    with open(DATA_FILE, encoding="utf-8") as f:
        return json.load(f)


def log(db, who, what):
    db["activity"].insert(0, {"who": who, "what": what, "ts": now()})
    del db["activity"][40:]


def join(names):
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def out(status, intent, message):
    return {"status": status, "intent": intent, "message": message}


# ---------- understanding ----------
def find_items(t):
    """Return (confident matches, fuzzy-only guesses). Fuzzy guesses are never acted on."""
    found, fuzzy, rest = [], [], t
    for alias in ALIASES_LONGEST_FIRST:
        pattern = rf"\b{re.escape(alias)}\b"
        if re.search(pattern, rest):
            if ALIAS[alias] not in found:
                found.append(ALIAS[alias])
            rest = re.sub(pattern, " ", rest)
    for token in re.findall(r"[a-z]{4,}", rest):
        close = difflib.get_close_matches(token, ALIAS.keys(), n=1, cutoff=0.8)
        if close and ALIAS[close[0]] not in found + fuzzy:
            fuzzy.append(ALIAS[close[0]])
    return found, fuzzy


def find_qty(t):
    for m in re.finditer(rf"\b(\d+(?:\.\d+)?|{'|'.join(NUM)})\s*({UNIT_RE})?\b", t):
        word, unit = m.group(1), m.group(2)
        if word == "do" and not unit:  # "kar do" means "please do", not two
            continue
        qty = float(word) if word.replace(".", "").isdigit() else NUM[word]
        return (int(qty) if qty == int(qty) else qty), UNIT_FIX.get(unit, (unit or "").rstrip("s"))
    return 1, ""


def parse_when(t):
    today = date.today()
    day = None
    if re.search(r"\b(kal|tomorrow)\b", t):
        day = today + timedelta(days=1)
    elif re.search(r"\b(parso|day after tomorrow)\b", t):
        day = today + timedelta(days=2)
    elif re.search(r"\b(aaj|today)\b", t):
        day = today
    slot = ""
    for word, name in (("subah", "morning"), ("morning", "morning"), ("shaam", "evening"),
                       ("evening", "evening"), ("raat", "night"), ("night", "night")):
        if re.search(rf"\b{word}\b", t):
            slot = name
    return day, slot


# ---------- actions ----------
def inv_record(db, name, unit=""):
    rec = next((i for i in db["inventory"] if i["name"] == name), None)
    if not rec:
        rec = {"name": name, "qty": 0, "unit": unit or CATALOG.get(name, ([], ""))[1], "low_at": 1}
        db["inventory"].append(rec)
    return rec


def add_to_list(db, name, qty, unit, user):
    if any(s["name"].lower() == name.lower() and s["status"] == "pending" for s in db["shopping"]):
        return False
    unit = unit or CATALOG.get(name, ([], ""))[1]
    db["shopping"].append({"id": uid(), "name": name, "qty": qty, "unit": unit,
                           "status": "pending", "added_by": user, "ts": now()})
    log(db, user, f"added {name} to the list")
    return True


def mark_purchased(db, name, user, qty=1, unit=""):
    item = next((s for s in db["shopping"]
                 if s["name"].lower() == name.lower() and s["status"] == "pending"), None)
    if item:
        item.update(status="purchased", done_by=user, done_at=now())
        qty, unit = item["qty"], item["unit"] or unit
    inv_record(db, name, unit)["qty"] += qty
    log(db, user, f"bought {name}")
    return item is not None


def handle(db, text, user):
    t = re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()
    has = lambda words: any(re.search(rf"\b{w}\b", t) for w in words)
    if not t:
        return out("clarify", "none", "I didn't catch anything. Tap the mic and try again, or type below.")
    found, fuzzy = find_items(t)
    qty, unit = find_qty(t)

    if not found and fuzzy:
        return out("clarify", "none", f"Did you say {' or '.join(fuzzy)}? Please repeat, or edit the text.")
    if len(found) > 1 and re.search(r"\b(ya|or)\b", t):
        return out("clarify", "none", f"Did you say {found[0]} or {found[1]}? Please repeat.")
    if not found:
        if has(["list", "kya hai", "kya kya", "what"]):
            pending = [s["name"] for s in db["shopping"] if s["status"] == "pending"]
            if not pending:
                return out("ok", "list", "Your shopping list is empty right now.")
            return out("ok", "list", f"Your list currently has {join(pending)}.")
        return out("clarify", "none", "I couldn't catch the item name. Please repeat it, or type it below.")

    if has(["remind", "reminder", "yaad"]):
        intent = "remind"
    elif has(["kharid liya", "kharid li", "le aaya", "le aayi", "le aaye", "purchased", "bought", "mil gaya"]):
        intent = "purchase"
    elif has(["hata", "remove", "delete", "cancel"]):
        intent = "remove"
    elif has(["kya hai", "do we have", "hai kya", "enough", "kitna", "kitni", "how much", "check"]):
        intent = "check"
    else:
        intent = "add"

    if intent == "remind":
        day, slot = parse_when(t)
        label = "tomorrow" if day == date.today() + timedelta(days=1) else "today"
        if day and day > date.today() + timedelta(days=1):
            label = day.strftime("%d %b")
        day = day or date.today()
        for name in found:
            db["reminders"].append({"id": uid(), "text": f"Buy {name}", "date": day.isoformat(),
                                    "slot": slot, "done": False, "by": user})
        log(db, user, f"set a reminder to buy {join(found)}")
        return out("ok", intent, f"Done! I'll remind you {label}{' ' + slot if slot else ''} to buy {join(found)}.")

    if intent == "purchase":
        for name in found:
            on_list = mark_purchased(db, name, user, qty, unit)
        msg = f"Great! I've marked {join(found)} as purchased and updated your inventory."
        return out("ok", intent, msg if on_list else msg + " (It wasn't on the list, so I only updated inventory.)")

    if intent == "remove":
        removed = []
        for name in found:
            for s in list(db["shopping"]):
                if s["name"] == name and s["status"] == "pending":
                    db["shopping"].remove(s)
                    removed.append(name)
        if removed:
            log(db, user, f"removed {join(removed)} from the list")
            return out("ok", intent, f"Okay, I've removed {join(removed)} from your list.")
        return out("ok", intent, f"{join(found)} wasn't on your list, so nothing to remove.")

    if intent == "check":
        parts = []
        for name in found:
            rec = next((i for i in db["inventory"] if i["name"] == name), None)
            on_list = any(s["name"] == name and s["status"] == "pending" for s in db["shopping"])
            if rec and rec["qty"] > rec["low_at"]:
                parts.append(f"Yes, you have {rec['qty']} {rec['unit']} of {name}.")
            elif rec and rec["qty"] > 0:
                parts.append(f"You have only {rec['qty']} {rec['unit']} of {name} - it's running low.")
            else:
                parts.append(f"You have no {name} at home.")
            if on_list:
                parts.append(f"It's already on your shopping list.")
            elif not rec or rec["qty"] <= rec["low_at"]:
                parts.append(f"Say 'add {name}' and I'll put it on the list.")
        return out("ok", intent, " ".join(parts))

    # add
    added, existing = [], []
    for name in found:
        if re.search(r"\bkhatam\b", t) and not re.search(r"\bhone wala\b", t):
            inv_record(db, name)["qty"] = 0
        (added if add_to_list(db, name, qty if len(found) == 1 else 1, unit, user) else existing).append(name)
    msg = []
    if added:
        msg.append(f"Okay! I have added {join(added)} to your shopping list.")
    if existing:
        msg.append(f"{join(existing)} is already on your list, so I didn't add it twice.")
    return out("ok", intent, " ".join(msg))


# ---------- API ----------
@app.get("/")
def index():
    return app.send_static_file("index.html")


@app.get("/api/state")
def state():
    with LOCK:
        db = load()
    db["config"] = {"lang": DEFAULT_LANG}
    return jsonify(db)


@app.post("/api/command")
def command():
    body = request.get_json(force=True, silent=True) or {}
    with LOCK:
        db = load()
        result = handle(db, str(body.get("text", ""))[:300], body.get("user", "Family"))
        save(db)
    return jsonify(result)


@app.post("/api/shopping")
def add_manual():
    body = request.get_json(force=True, silent=True) or {}
    name = str(body.get("name", "")).strip().lower()[:60]
    if not name:
        return jsonify({"status": "error", "message": "Please type an item name."}), 400
    with LOCK:
        db = load()
        ok = add_to_list(db, name, body.get("qty") or 1, str(body.get("unit", ""))[:15], body.get("user", "Family"))
        save(db)
    return jsonify({"status": "ok", "message": f"Added {name}." if ok else f"{name} is already on the list."})


@app.post("/api/shopping/<item_id>/purchase")
def purchase(item_id):
    user = (request.get_json(force=True, silent=True) or {}).get("user", "Family")
    with LOCK:
        db = load()
        item = next((s for s in db["shopping"] if s["id"] == item_id), None)
        if item and item["status"] == "pending":
            mark_purchased(db, item["name"], user)
            save(db)
    return jsonify({"status": "ok"})


@app.delete("/api/shopping/<item_id>")
def delete_item(item_id):
    with LOCK:
        db = load()
        db["shopping"] = [s for s in db["shopping"] if s["id"] != item_id]
        save(db)
    return jsonify({"status": "ok"})


@app.post("/api/reminders/<rid>/done")
def reminder_done(rid):
    with LOCK:
        db = load()
        for r in db["reminders"]:
            if r["id"] == rid:
                r["done"] = True
        save(db)
    return jsonify({"status": "ok"})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 3000)))
