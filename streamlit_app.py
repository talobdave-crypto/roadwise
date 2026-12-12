"""LTO ROADWISE - desktop edition. Python standard library only: tkinter + sqlite3."""
import sqlite3, hashlib, hmac, secrets, re, csv, os, shutil, json
import streamlit as st
from datetime import datetime, date, timedelta, timezone

BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("ROADWISE_DATA", os.path.join(BASE, "data"))
UP = os.path.join(DATA, "uploads")
os.makedirs(UP, exist_ok=True)
DBFILE = os.environ.get("ROADWISE_DB", os.path.join(DATA, "roadwise.db"))
SEED_DB = os.path.join(BASE, "initial_data", "roadwise.db")
if not os.path.exists(DBFILE):
    os.makedirs(os.path.dirname(DBFILE) or ".", exist_ok=True)
    if not os.path.isfile(SEED_DB):
        raise RuntimeError("Initial RoadWise database is missing.")
    shutil.copy2(SEED_DB, DBFILE)
NAVY, ROYAL, GOLD, BG = "#142B4F", "#234B78", "#D4AF37", "#F3F5F8"
PHT = timezone(timedelta(hours=8))
now = lambda: datetime.now(PHT).strftime("%Y-%m-%d %H:%M:%S")
today = lambda: now()[:10]
TICKET_RE = re.compile(r"[A-Z]{3}-[0-9]{4}")
HM = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
HOLIDAY_MSG = "Roadwise services are unavailable on this date due to an official holiday. Please select another available date."
try:
    KEY = str(st.secrets["GATEWAY_KEY"]).encode()
except Exception:
    KEY = os.environ.get("GATEWAY_KEY", "").encode()
if not KEY:
    key_file = os.path.join(DATA, "gateway.key")
    if os.path.isfile(key_file):
        KEY = open(key_file, "r", encoding="utf-8").read().strip().encode()
    else:
        raise RuntimeError("Set GATEWAY_KEY using the existing gateway.key contents before starting RoadWise.")

# ---------------- data structures (used by real operations) ----------------
class Queue:                      # contest review order (FIFO)
    def __init__(s): s.a = []
    def enqueue(s, x): s.a.append(x)
    def dequeue(s): return s.a.pop(0) if s.a else None
    def peek(s): return s.a[0] if s.a else None
    def __len__(s): return len(s.a)
class Stack:                      # recent administrative actions (LIFO)
    def __init__(s, n=30): s.a, s.n = [], n
    def push(s, x): s.a.append(x); s.a = s.a[-s.n:]
    def items(s): return list(reversed(s.a))
class LinkedList:                 # ticket history, traversed head to tail
    def __init__(s): s.head = None
    def append(s, v):
        n = [v, None]
        if not s.head: s.head = n; return
        c = s.head
        while c[1]: c = c[1]
        c[1] = n
    def __iter__(s):
        c = s.head
        while c: yield c[0]; c = c[1]
class BST:                        # tickets organised by ticket number
    def __init__(s): s.root = None
    def insert(s, k, v):
        n = [k, v, None, None]
        if not s.root: s.root = n; return
        c = s.root
        while True:
            if k == c[0]: c[1] = v; return
            i = 2 if k < c[0] else 3
            if not c[i]: c[i] = n; return
            c = c[i]
    def search(s, k):
        c = s.root
        while c:
            if k == c[0]: return c[1]
            c = c[2] if k < c[0] else c[3]
    def inorder(s):
        out, st, c = [], [], s.root
        while st or c:
            while c: st.append(c); c = c[2]
            c = st.pop(); out.append(c[1]); c = c[3]
        return out

def hp(p, salt=None):
    salt = salt or secrets.token_hex(8)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", p.encode(), salt.encode(), 150000).hex()
def vp(p, h): return hmac.compare_digest(hp(p, h.split("$")[0]), h)
peso = lambda n: "PHP {:,.2f}".format(n)

SCHEMA = """
CREATE TABLE IF NOT EXISTS vehicle_owners(id INTEGER PRIMARY KEY,name TEXT NOT NULL,email TEXT,phone TEXT,password_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vehicles(id INTEGER PRIMARY KEY,plate TEXT UNIQUE NOT NULL,owner_id INTEGER NOT NULL REFERENCES vehicle_owners(id),vtype TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS officers(id INTEGER PRIMARY KEY,username TEXT UNIQUE NOT NULL,name TEXT NOT NULL,password_hash TEXT NOT NULL,role TEXT NOT NULL CHECK(role IN('admin','officer')));
CREATE TABLE IF NOT EXISTS violations(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,fine INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS traffic_tickets(id INTEGER PRIMARY KEY,
 ticket_no TEXT UNIQUE NOT NULL CHECK(length(ticket_no)=8 AND ticket_no GLOB '[A-Z][A-Z][A-Z]-[0-9][0-9][0-9][0-9]'),
 vehicle_id INTEGER NOT NULL REFERENCES vehicles(id),violation_id INTEGER NOT NULL REFERENCES violations(id),description TEXT,location TEXT NOT NULL,
 issued_at TEXT NOT NULL,fine INTEGER NOT NULL CHECK(fine>0),evidence TEXT,officer_id INTEGER REFERENCES officers(id),
 status TEXT NOT NULL DEFAULT 'UNPAID' CHECK(status IN('UNPAID','PAYMENT PENDING','PAID','UNDER CONTEST','CONTEST APPROVED','CONTEST REJECTED')));
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY,ticket_id INTEGER NOT NULL REFERENCES traffic_tickets(id),method TEXT NOT NULL CHECK(method IN('GCASH','MAYA','QRPH')),
 amount INTEGER NOT NULL,ref TEXT UNIQUE NOT NULL,status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN('PENDING','PROCESSING','COMPLETED','FAILED','EXPIRED','REFUNDED')),
 simulated INTEGER NOT NULL DEFAULT 1,created_at TEXT NOT NULL,completed_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_open_payment ON payments(ticket_id) WHERE status IN('PENDING','PROCESSING','COMPLETED');
CREATE TABLE IF NOT EXISTS payment_receipts(id INTEGER PRIMARY KEY,payment_id INTEGER UNIQUE NOT NULL REFERENCES payments(id),receipt_no TEXT UNIQUE NOT NULL,verify_code TEXT NOT NULL,issued_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS contest_requests(id INTEGER PRIMARY KEY,ticket_id INTEGER NOT NULL REFERENCES traffic_tickets(id),owner_id INTEGER NOT NULL REFERENCES vehicle_owners(id),
 reason TEXT NOT NULL,explanation TEXT NOT NULL,evidence TEXT,status TEXT NOT NULL DEFAULT 'PENDING REVIEW' CHECK(status IN('PENDING REVIEW','UNDER INVESTIGATION','APPROVED','REJECTED')),remarks TEXT,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS seminars(id INTEGER PRIMARY KEY,title TEXT NOT NULL,description TEXT,date TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,venue TEXT NOT NULL,
 capacity INTEGER NOT NULL CHECK(capacity>0),status TEXT NOT NULL DEFAULT 'OPEN' CHECK(status IN('OPEN','COMPLETED','CANCELLED')));
CREATE TABLE IF NOT EXISTS seminar_bookings(id INTEGER PRIMARY KEY,seminar_id INTEGER NOT NULL REFERENCES seminars(id),owner_id INTEGER NOT NULL REFERENCES vehicle_owners(id),
 status TEXT NOT NULL DEFAULT 'PENDING' CHECK(status IN('PENDING','CONFIRMED','COMPLETED','CANCELLED')),attended INTEGER DEFAULT 0,created_at TEXT NOT NULL,UNIQUE(seminar_id,owner_id));
CREATE TABLE IF NOT EXISTS roadwise_schedules(dow INTEGER PRIMARY KEY,open TEXT NOT NULL,close TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS holidays(date TEXT PRIMARY KEY,name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY,owner_id INTEGER NOT NULL REFERENCES vehicle_owners(id),title TEXT NOT NULL,body TEXT NOT NULL,ticket_id INTEGER,read INTEGER DEFAULT 0,created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS audit_logs(id INTEGER PRIMARY KEY,user TEXT NOT NULL,action TEXT NOT NULL,record TEXT,description TEXT,created_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS audit_nu BEFORE UPDATE ON audit_logs BEGIN SELECT RAISE(ABORT,'audit logs are immutable');END;
CREATE TRIGGER IF NOT EXISTS audit_nd BEFORE DELETE ON audit_logs BEGIN SELECT RAISE(ABORT,'audit logs are immutable');END;
CREATE INDEX IF NOT EXISTS ix_t_vehicle ON traffic_tickets(vehicle_id);CREATE INDEX IF NOT EXISTS ix_n_owner ON notifications(owner_id);CREATE INDEX IF NOT EXISTS ix_p_ticket ON payments(ticket_id);
"""

# ---------------- business logic (no GUI; testable) ----------------
class Core:
    def __init__(s, path=DBFILE):
        s.db = sqlite3.connect(path); s.db.row_factory = sqlite3.Row
        s.db.execute("PRAGMA foreign_keys=ON"); s.db.executescript(SCHEMA)
        s.recent = Stack(); s.user = None
        if not s.q1("SELECT 1 FROM officers"): s.seed()
    def q(s, sql, a=()): return s.db.execute(sql, a).fetchall()
    def q1(s, sql, a=()): return s.db.execute(sql, a).fetchone()
    def x(s, sql, a=()):
        with s.db: return s.db.execute(sql, a).lastrowid
    def audit(s, action, record="", desc="", user=None):
        u = user or (s.user["name"] if s.user else "system")
        s.db.execute("INSERT INTO audit_logs(user,action,record,description,created_at) VALUES(?,?,?,?,?)", (u, action, record, desc, now()))
        s.recent.push((now(), u, action, record))
    def notify(s, owner, title, body, tid=None):
        s.db.execute("INSERT INTO notifications(owner_id,title,body,ticket_id,created_at) VALUES(?,?,?,?,?)", (owner, title, body, tid, now()))
    def seed(s):  # DEMONSTRATION DATA ONLY
        with s.db:
            for u, n, p, r in [("admin", "System Administrator", "admin123", "admin"), ("officer1", "Officer R. Santos", "officer123", "officer")]:
                s.db.execute("INSERT INTO officers(username,name,password_hash,role) VALUES(?,?,?,?)", (u, n, hp(p), r))
            for i, (n, p, t) in enumerate([("Juan Dela Cruz", "NAB-1234", "Car"), ("Maria Reyes", "XYZ-5678", "Motorcycle")], 1):
                s.db.execute("INSERT INTO vehicle_owners(name,email,phone,password_hash) VALUES(?,?,?,?)", (n, f"demo{i}@example.com", "09170000000", hp("owner123")))
                s.db.execute("INSERT INTO vehicles(plate,owner_id,vtype) VALUES(?,?,?)", (p, i, t))
            s.db.executemany("INSERT INTO violations(name,fine) VALUES(?,?)", [("Illegal Parking", 1000), ("Disregarding Traffic Signs", 1000), ("No Helmet", 1500), ("Overspeeding", 2000), ("Expired Registration", 2500), ("Reckless Driving", 3000)])
            for i, (no, v, vi, d, l, f) in enumerate([("ABC-1001", 1, 1, "Parked in no-parking zone", "Ortigas Ave, Antipolo", 1000), ("DEF-2002", 1, 4, "Exceeded limit by 25 km/h", "Marcos Highway", 2000), ("GHI-3003", 2, 3, "Rider without helmet", "Sumulong Hwy", 1500)]):
                s.db.execute("INSERT INTO traffic_tickets(ticket_no,vehicle_id,violation_id,description,location,issued_at,fine,officer_id) VALUES(?,?,?,?,?,?,?,2)", (no, v, vi, d, l, (datetime.now(PHT) - timedelta(days=3 * i)).strftime("%Y-%m-%d %H:%M:%S"), f))
            for d in range(7): s.db.execute("INSERT INTO roadwise_schedules VALUES(?,?,?)", (d, "09:00", "15:00" if d >= 5 else "17:00"))  # Mon=0
            s.db.executemany("INSERT INTO holidays VALUES(?,?)", [("2026-12-25", "Christmas Day"), ("2026-12-30", "Rizal Day"), ("2026-12-31", "Last Day of the Year"), ("2027-01-01", "New Year's Day")])
            for i, n in enumerate((7, 9)):
                s.db.execute("INSERT INTO seminars(title,description,date,start,end,venue,capacity) VALUES(?,?,?,?,?,?,?)", (f"Roadwise Seminar (demo {i+1})", "Road safety refresher", str(date.today() + timedelta(days=n)), "10:00", "12:00", "Roadwise Office", 30 if not i else 2))
            s.audit("SEED", "demo", "Demonstration data. Logins: admin/admin123, plates NAB-1234 & XYZ-5678 / owner123")
    # auth
    def login(s, role, ident, pw):
        if role == "admin":
            r = s.q1("SELECT * FROM officers WHERE username=?", (ident,))
            if r and vp(pw, r["password_hash"]): s.user = {"role": r["role"], "id": r["id"], "name": r["name"]}
        else:
            r = s.q1("SELECT o.* FROM vehicles v JOIN vehicle_owners o ON o.id=v.owner_id WHERE v.plate=?", (ident.upper(),))
            if r and vp(pw, r["password_hash"]): s.user = {"role": "owner", "id": r["id"], "name": r["name"]}
        if not s.user: raise ValueError("Invalid credentials.")
        with s.db: s.audit("LOGIN", s.user["role"])
    def reset_password(s, plate, email, pw):
        r = s.q1("SELECT o.id FROM vehicles v JOIN vehicle_owners o ON o.id=v.owner_id WHERE v.plate=? AND lower(o.email)=lower(?)", (plate.upper(), email))
        if not r or len(pw) < 8: raise ValueError("Plate/email do not match, or password shorter than 8 characters.")
        with s.db: s.db.execute("UPDATE vehicle_owners SET password_hash=? WHERE id=?", (hp(pw), r["id"])); s.audit("PASSWORD RESET", f"owner#{r['id']}", user="owner")
    # tickets
    TQ = "SELECT t.*,v.plate,v.vtype,v.owner_id,vi.name violation,o.name officer FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id JOIN violations vi ON vi.id=t.violation_id LEFT JOIN officers o ON o.id=t.officer_id"
    def tickets(s, term=""):
        u = s.user; rows = s.q(s.TQ + (" WHERE v.owner_id=?" if u["role"] == "owner" else ""), (u["id"],) if u["role"] == "owner" else ())
        bst = BST()
        for r in rows: bst.insert(r["ticket_no"], r)
        term = term.strip().upper()
        if TICKET_RE.fullmatch(term): hit = bst.search(term); return [hit] if hit else []
        return [r for r in bst.inorder() if term in r["ticket_no"] or term in r["plate"]]
    def ticket_history(s, tid):
        t = s.q1(s.TQ + " WHERE t.id=?", (tid,)); h = LinkedList()
        h.append((t["issued_at"], "Ticket issued", f"{t['violation']} - {t['location']}"))
        for p in s.q("SELECT * FROM payments WHERE ticket_id=? ORDER BY id", (tid,)): h.append((p["completed_at"] or p["created_at"], "Payment " + p["status"], f"{p['method']} {p['ref']}" + (" (SIMULATED)" if p["simulated"] else "")))
        for c in s.q("SELECT * FROM contest_requests WHERE ticket_id=? ORDER BY id", (tid,)): h.append((c["created_at"], "Contest " + c["status"], c["remarks"] or c["reason"]))
        return t, sorted(h)
    def issue(s, no, plate, vid, desc, loc, d, tm, fine, ev):
        no = no.strip()
        if not TICKET_RE.fullmatch(no): raise ValueError("Invalid ticket number. Required format: ABC-1234 (3 uppercase letters, hyphen, 4 digits).")
        v = s.q1("SELECT * FROM vehicles WHERE plate=?", (plate.upper(),)); vi = s.q1("SELECT * FROM violations WHERE id=?", (vid,))
        if not v: raise ValueError("Plate number is not registered.")
        if not loc.strip(): raise ValueError("Location is required.")
        fine = int(fine) if str(fine).strip() else vi["fine"]
        if fine <= 0: raise ValueError("Invalid fine.")
        with s.db:
            tid = s.db.execute("INSERT INTO traffic_tickets(ticket_no,vehicle_id,violation_id,description,location,issued_at,fine,evidence,officer_id) VALUES(?,?,?,?,?,?,?,?,?)",
                (no, v["id"], vi["id"], desc, loc.strip(), f"{d} {tm}:00", fine, ev, s.user["id"])).lastrowid
            s.notify(v["owner_id"], "New traffic ticket " + no, f"Plate {v['plate']}: {vi['name']}. Date {d}. Fine {peso(fine)}. Pay via GCash, Maya or QR Ph from My Tickets.", tid)
            s.audit("TICKET CREATED", no, f"{vi['name']} {peso(fine)} for {v['plate']}")
    # payments: status changes ONLY through a signed gateway event
    def sign(s, ev): return hmac.new(KEY, json.dumps(ev, sort_keys=True).encode(), "sha256").hexdigest()
    def start_payment(s, tid, method):
        t = s.q1("SELECT t.*,v.owner_id FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE t.id=?", (tid,))
        if not t or t["owner_id"] != s.user["id"]: raise ValueError("Ticket not found.")
        if t["status"] != "UNPAID": raise ValueError("Ticket is not payable (status: %s)." % t["status"])
        ref = "SIM-" + secrets.token_hex(5).upper()
        with s.db:
            s.db.execute("INSERT INTO payments(ticket_id,method,amount,ref,created_at) VALUES(?,?,?,?,?)", (tid, method, t["fine"], ref, now()))
            s.db.execute("UPDATE traffic_tickets SET status='PAYMENT PENDING' WHERE id=?", (tid,))
        return ref, t["fine"]
    def gateway_event(s, ref, outcome):   # SIMULATED provider: builds + signs the event a real gateway would send
        p = s.q1("SELECT * FROM payments WHERE ref=?", (ref,)); ev = {"ref": ref, "status": "COMPLETED" if outcome else "FAILED", "amount": p["amount"]}
        s.webhook(ev, s.sign(ev))
    def webhook(s, ev, sig):
        if not hmac.compare_digest(sig, s.sign(ev)): raise ValueError("Invalid gateway signature.")
        p = s.q1("SELECT * FROM payments WHERE ref=?", (ev["ref"],))
        if not p: raise ValueError("Unknown reference.")
        if p["status"] == "COMPLETED": return
        if p["status"] not in ("PENDING", "PROCESSING"): raise ValueError("Payment is not open.")
        t = s.q1("SELECT t.*,v.owner_id FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE t.id=?", (p["ticket_id"],))
        with s.db:
            if ev["status"] == "COMPLETED":
                if ev["amount"] != t["fine"] or p["amount"] != t["fine"]: raise ValueError("Amount does not match the ticket.")
                s.db.execute("UPDATE payments SET status='COMPLETED',completed_at=? WHERE id=?", (now(), p["id"]))
                s.db.execute("UPDATE traffic_tickets SET status='PAID' WHERE id=?", (t["id"],))
                rn = "RCT-%s-%06d" % (now()[:4], p["id"]); code = hmac.new(KEY, f"{rn}|{t['ticket_no']}|{p['amount']}".encode(), "sha256").hexdigest()[:12].upper()
                s.db.execute("INSERT INTO payment_receipts(payment_id,receipt_no,verify_code,issued_at) VALUES(?,?,?,?)", (p["id"], rn, code, now()))
                s.notify(t["owner_id"], "Payment successful", f"Ticket {t['ticket_no']} paid ({peso(t['fine'])}). Receipt {rn}.", t["id"])
                s.audit("PAYMENT COMPLETED", t["ticket_no"], f"{p['method']} {p['ref']} (SIMULATED)", user="gateway")
            else:
                s.db.execute("UPDATE payments SET status='FAILED' WHERE id=?", (p["id"],)); s.db.execute("UPDATE traffic_tickets SET status='UNPAID' WHERE id=?", (t["id"],))
                s.notify(t["owner_id"], "Payment failed", f"Payment for {t['ticket_no']} did not go through. You may try again.", t["id"]); s.audit("PAYMENT FAILED", t["ticket_no"], p["ref"], user="gateway")
    def receipt_text(s, rno):
        r = s.q1("SELECT r.*,p.method,p.amount,p.ref,p.completed_at,t.ticket_no,vi.name violation,v.plate FROM payment_receipts r JOIN payments p ON p.id=r.payment_id JOIN traffic_tickets t ON t.id=p.ticket_id JOIN violations vi ON vi.id=t.violation_id JOIN vehicles v ON v.id=t.vehicle_id WHERE r.receipt_no=?", (rno,))
        if not r: raise ValueError("Receipt not found.")
        return ("LTO ROADWISE - OFFICIAL ELECTRONIC RECEIPT\n" + "=" * 42 + f"\nReceipt No.   : {r['receipt_no']}\nTicket No.    : {r['ticket_no']}\nPlate         : {r['plate']}\nViolation     : {r['violation']}\n"
                f"Paid (PHT)    : {r['completed_at']}\nMode          : {r['method']} (SIMULATED DEMO)\nAmount        : {peso(r['amount'])}\nTransaction   : {r['ref']}\nStatus        : SUCCESSFUL\nVerify code   : {r['verify_code']}\n" + "=" * 42)
    def verify_receipt(s, rno, code):
        r = s.q1("SELECT r.verify_code,t.ticket_no,p.amount,p.completed_at FROM payment_receipts r JOIN payments p ON p.id=r.payment_id JOIN traffic_tickets t ON t.id=p.ticket_id WHERE r.receipt_no=?", (rno.strip(),))
        if not r or not hmac.compare_digest(r["verify_code"], code.strip().upper()): raise ValueError("Receipt could not be verified.")
        return f"VERIFIED: {rno} for ticket {r['ticket_no']}, {peso(r['amount'])}, paid {r['completed_at']}."
    # contests
    def contest(s, tid, reason, expl, ev):
        t = s.q1("SELECT t.* FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE t.id=? AND v.owner_id=?", (tid, s.user["id"]))
        if not t or t["status"] != "UNPAID": raise ValueError("Only your unpaid tickets can be contested.")
        if not reason or not expl: raise ValueError("Reason and explanation are required.")
        with s.db:
            s.db.execute("INSERT INTO contest_requests(ticket_id,owner_id,reason,explanation,evidence,created_at) VALUES(?,?,?,?,?,?)", (tid, s.user["id"], reason, expl, ev, now()))
            s.db.execute("UPDATE traffic_tickets SET status='UNDER CONTEST' WHERE id=?", (tid,)); s.notify(s.user["id"], "Contest submitted", f"Your contest for {t['ticket_no']} is pending review.", tid); s.audit("CONTEST SUBMITTED", t["ticket_no"])
    def decide(s, cid, st, remarks):
        c = s.q1("SELECT c.*,t.ticket_no FROM contest_requests c JOIN traffic_tickets t ON t.id=c.ticket_id WHERE c.id=?", (cid,))
        if c["status"] in ("APPROVED", "REJECTED"): raise ValueError("Already decided.")
        if st != "UNDER INVESTIGATION" and not remarks: raise ValueError("Official remarks are required.")
        with s.db:
            s.db.execute("UPDATE contest_requests SET status=?,remarks=? WHERE id=?", (st, remarks or c["remarks"], cid))
            if st != "UNDER INVESTIGATION": s.db.execute("UPDATE traffic_tickets SET status=? WHERE id=?", ("CONTEST APPROVED" if st == "APPROVED" else "UNPAID", c["ticket_id"]))  # original ticket kept
            s.notify(c["owner_id"], "Contest " + st, f"Ticket {c['ticket_no']}: {remarks or 'Under investigation.'}", c["ticket_id"]); s.audit("CONTEST " + st, c["ticket_no"], remarks)
    # schedule / seminars
    def check_slot(s, d, st, en):
        try: dt = date.fromisoformat(d)
        except ValueError: raise ValueError("Date must be YYYY-MM-DD.")
        if not (HM.fullmatch(st) and HM.fullmatch(en)) or st >= en: raise ValueError("Time must be HH:MM with start before end.")
        if s.q1("SELECT 1 FROM holidays WHERE date=?", (d,)): raise ValueError(HOLIDAY_MSG)
        h = s.q1("SELECT * FROM roadwise_schedules WHERE dow=?", (dt.weekday(),))
        if not h or st < h["open"] or en > h["close"]: raise ValueError(f"Outside office hours ({h['open']}-{h['close']}).")
    def taken(s, sid): return s.q1("SELECT COUNT(*) n FROM seminar_bookings WHERE seminar_id=? AND status IN('PENDING','CONFIRMED')", (sid,))["n"]
    def new_seminar(s, title, desc, d, st, en, venue, cap):
        s.check_slot(d, st, en)
        if not title or not venue or int(cap) <= 0: raise ValueError("Title, venue and positive capacity are required.")
        with s.db: s.db.execute("INSERT INTO seminars(title,description,date,start,end,venue,capacity) VALUES(?,?,?,?,?,?,?)", (title, desc, d, st, en, venue, int(cap))); s.audit("SEMINAR CREATED", title, d)
    def book(s, sid):
        x = s.q1("SELECT * FROM seminars WHERE id=?", (sid,))
        if x["status"] != "OPEN" or x["date"] < today(): raise ValueError("Seminar is not available.")
        s.check_slot(x["date"], x["start"], x["end"])
        if s.taken(sid) >= x["capacity"]: raise ValueError("Seminar is fully booked.")
        old = s.q1("SELECT * FROM seminar_bookings WHERE seminar_id=? AND owner_id=?", (sid, s.user["id"]))
        if old and old["status"] != "CANCELLED": raise ValueError("You already reserved this seminar.")
        with s.db:
            if old: s.db.execute("UPDATE seminar_bookings SET status='PENDING' WHERE id=?", (old["id"],))
            else: s.db.execute("INSERT INTO seminar_bookings(seminar_id,owner_id,created_at) VALUES(?,?,?)", (sid, s.user["id"], now()))
            s.notify(s.user["id"], "Seminar reservation received", f"{x['title']} on {x['date']} {x['start']}. Awaiting confirmation."); s.audit("SEMINAR BOOKED", x["title"])
    def booking_status(s, bid, st):
        b = s.q1("SELECT b.*,s.title FROM seminar_bookings b JOIN seminars s ON s.id=b.seminar_id WHERE b.id=?", (bid,))
        with s.db:
            s.db.execute("UPDATE seminar_bookings SET status=?,attended=? WHERE id=?", (st, 1 if st == "COMPLETED" else b["attended"], bid))
            s.notify(b["owner_id"], "Seminar " + st, f"{b['title']} reservation is now {st}."); s.audit("BOOKING " + st, b["title"])
    def stats(s):
        n = lambda sql, a=(): s.q1(sql, a)["n"]
        return {"Tickets Issued": n("SELECT COUNT(*) n FROM traffic_tickets"), "Unpaid Tickets": n("SELECT COUNT(*) n FROM traffic_tickets WHERE status='UNPAID'"),
         "Completed Payments": n("SELECT COUNT(*) n FROM payments WHERE status='COMPLETED'"), "Pending Payments": n("SELECT COUNT(*) n FROM payments WHERE status IN('PENDING','PROCESSING')"),
         "Total Collections": peso(n("SELECT COALESCE(SUM(amount),0) n FROM payments WHERE status='COMPLETED'")), "Pending Contests": n("SELECT COUNT(*) n FROM contest_requests WHERE status IN('PENDING REVIEW','UNDER INVESTIGATION')"),
         "Approved Contests": n("SELECT COUNT(*) n FROM contest_requests WHERE status='APPROVED'"), "Rejected Contests": n("SELECT COUNT(*) n FROM contest_requests WHERE status='REJECTED'"), "Upcoming Seminars": n("SELECT COUNT(*) n FROM seminars WHERE status='OPEN' AND date>=?", (today(),))}
    def backup(s, dest):
        b = sqlite3.connect(dest); s.db.backup(b); b.close()
        with s.db: s.audit("BACKUP", dest)

def save_evidence(path):
    if not path: return None
    if os.path.splitext(path)[1].lower() not in (".png", ".jpg", ".jpeg", ".gif") or os.path.getsize(path) > 3_000_000: raise ValueError("Evidence must be PNG/JPG/GIF, max 3 MB.")
    n = secrets.token_hex(8) + os.path.splitext(path)[1].lower(); shutil.copy(path, os.path.join(UP, n)); return n

def save_evidence_upload(upload):
    if upload is None: return None
    ext = os.path.splitext(upload.name)[1].lower()
    if ext not in (".png", ".jpg", ".jpeg", ".gif") or upload.size > 3_000_000:
        raise ValueError("Evidence must be PNG/JPG/GIF, max 3 MB.")
    name = secrets.token_hex(8) + ext
    with open(os.path.join(UP, name), "wb") as f: f.write(upload.getbuffer())
    return name


st.set_page_config(page_title="LTO ROADWISE", page_icon="🚦", layout="wide")
st.markdown("""<style>
:root { color-scheme: light; }
html, body, [data-testid="stApp"], [data-testid="stAppViewContainer"],
[data-testid="stMain"], [data-testid="stMainBlockContainer"],
[data-testid="stHeader"] {
    background-color: #F3F5F8 !important;
    color: #142B4F !important;
}
[data-testid="stMainBlockContainer"] {
    color: #142B4F !important;
}
/* Keep text readable without overriding Streamlit's icon fonts. */
[data-testid="stAppViewContainer"] p,
[data-testid="stAppViewContainer"] label,
[data-testid="stAppViewContainer"] h1,
[data-testid="stAppViewContainer"] h2,
[data-testid="stAppViewContainer"] h3,
[data-testid="stAppViewContainer"] h4,
[data-testid="stAppViewContainer"] h5,
[data-testid="stAppViewContainer"] h6,
[data-testid="stAppViewContainer"] li,
[data-testid="stAppViewContainer"] small,
[data-testid="stAppViewContainer"] [data-testid="stMarkdownContainer"],
[data-testid="stAppViewContainer"] [data-testid="stCaptionContainer"],
[data-testid="stAppViewContainer"] [data-testid="stMetricValue"],
[data-testid="stAppViewContainer"] [data-testid="stMetricLabel"] {
    color: #142B4F !important;
}
[data-testid="stSidebar"] {
    background-color: #142B4F !important;
    border-right: 1px solid #234B78 !important;
}
[data-testid="stSidebar"] p,
[data-testid="stSidebar"] label,
[data-testid="stSidebar"] span,
[data-testid="stSidebar"] div,
[data-testid="stSidebar"] [data-testid="stMarkdownContainer"] {
    color: #FFFFFF !important;
}
[data-testid="stSidebar"] [data-testid="stRadio"] label {
    color: #FFFFFF !important;
}
/* Inputs, dropdowns, and their menus use dark text on white. */
input, textarea, [data-baseweb="input"] > div,
[data-baseweb="textarea"], [data-baseweb="select"] > div {
    background-color: #FFFFFF !important;
    color: #142B4F !important;
    border-color: #AAB6C5 !important;
}
input::placeholder, textarea::placeholder {
    color: #66758A !important;
    opacity: 1 !important;
}
[data-baseweb="select"] *, [role="listbox"], [role="option"] {
    color: #142B4F !important;
    background-color: #FFFFFF !important;
}
[data-testid="stNumberInput"] button,
[data-testid="stDateInput"] button {
    color: #142B4F !important;
}
/* Gold primary actions and royal-blue secondary actions. */
[data-testid="stBaseButton-primary"],
[data-testid="stFormSubmitButton"] button,
.stButton > button[kind="primary"] {
    background-color: #D4AF37 !important;
    color: #142B4F !important;
    border: 1px solid #B89524 !important;
    border-radius: 4px !important;
    font-weight: 600 !important;
}
[data-testid="stBaseButton-secondary"], .stButton > button {
    background-color: #234B78 !important;
    color: #FFFFFF !important;
    border: 1px solid #234B78 !important;
    border-radius: 4px !important;
}
.stButton > button:hover,
[data-testid="stFormSubmitButton"] button:hover {
    filter: brightness(0.94);
    color: #142B4F !important;
}
/* Cards, metrics, tables, and messages stay light with readable text. */
[data-testid="stVerticalBlockBorderWrapper"],
[data-testid="stMetric"],
[data-testid="stAlert"],
[data-testid="stNotificationContent"],
[data-testid="stStatusWidget"] {
    background-color: #FFFFFF !important;
    color: #142B4F !important;
    border-color: #DDE3EB !important;
}
[data-testid="stAlert"] *,
[data-testid="stNotificationContent"] *,
[data-testid="stStatusWidget"] * {
    color: #142B4F !important;
}
[data-testid="stDataFrame"], [data-testid="stTable"] {
    background-color: #FFFFFF !important;
    color: #142B4F !important;
}
[data-testid="stDataFrame"] *, [data-testid="stTable"] * {
    color: #142B4F !important;
}
hr { border-color: #DDE3EB !important; }
[data-testid="stDecoration"], #MainMenu, footer { visibility: hidden; }
</style>""", unsafe_allow_html=True)

if "core" not in st.session_state:
    st.session_state.core = Core()
c = st.session_state.core

if "user" not in st.session_state: st.session_state.user=None
if "page" not in st.session_state: st.session_state.page="Dashboard"

def run(fn,*args):
    try:
        result=fn(*args)
        st.success("Completed.")
        st.rerun()
        return result
    except Exception as e: st.error(str(e))

def table(rows):
    if rows: st.dataframe([dict(r) for r in rows], use_container_width=True, hide_index=True)
    else: st.info("No records found.")

def login_page():
    st.markdown("""<style>
:root { --primary-color: #142B4F; }
html, body, [data-testid="stApp"], [data-testid="stAppViewContainer"],
[data-testid="stMain"], [data-testid="stMainBlockContainer"],
[data-testid="stHeader"] {
    background: #142B4F !important;
    color: #142B4F !important;
}
[data-testid="stHeader"] { background: #142B4F !important; }
[data-testid="stMainBlockContainer"] {
    max-width: none !important;
    padding: 0.5rem 1rem 1rem !important;
}
.st-key-login-shell {
    min-height: calc(100vh - 1.5rem);
    display: flex;
    align-items: center;
    justify-content: center;
}
.st-key-login-card {
    box-sizing: border-box;
    width: 448px !important;
    max-width: calc(100vw - 32px) !important;
    margin: 0 auto !important;
    padding: 24px 38px !important;
    background: #FFFFFF !important;
    color: #142B4F !important;
    border: 0 !important;
    border-radius: 0 !important;
}
.st-key-login-card h1 {
    color: #142B4F !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 22px !important;
    font-weight: 700 !important;
    line-height: 1.25 !important;
    text-align: center !important;
    margin: 0 0 6px !important;
}
.st-key-login-card [data-testid="stCaptionContainer"] {
    color: #D4AF37 !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
    text-align: center !important;
    margin-bottom: 12px !important;
}
.st-key-login-card p,
.st-key-login-card label,
.st-key-login-card [data-testid="stMarkdownContainer"] {
    color: #142B4F !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
}
.st-key-login-card [data-testid="stRadio"] > label { display: none; }
.st-key-login-card [data-testid="stRadio"] [role="radiogroup"] {
    justify-content: center;
    gap: 12px;
}
.st-key-login-card [data-testid="stTextInput"] {
    width: 263px !important;
    max-width: 100% !important;
    margin: 0 auto !important;
}
.st-key-login-card [data-testid="stTextInput"] input {
    height: 27px !important;
    min-height: 27px !important;
    border: 1px solid #A8A8A8 !important;
    border-radius: 0 !important;
    background: #FFFFFF !important;
    color: #142B4F !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
}
.st-key-login-card [data-testid="stTextInput"] label {
    color: #142B4F !important;
    font-size: 14px !important;
}
.st-key-login-card [data-testid="stCheckbox"] { margin: 0 0 8px !important; }
.st-key-login-card [data-testid="stCheckbox"] label { font-size: 14px !important; }
.st-key-login-card .stButton > button {
    width: 100% !important;
    min-height: 45px !important;
    border-radius: 0 !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
    font-weight: 400 !important;
}
.st-key-login-card [data-testid="stBaseButton-primary"] {
    background: #D4AF37 !important;
    color: #142B4F !important;
    border: 0 !important;
}
.st-key-login-card .stButton > button:not([kind="primary"]) {
    background: #234B78 !important;
    color: #FFFFFF !important;
    border: 0 !important;
}
.st-key-login-card [data-testid="stExpander"] {
    display: block !important;
    width: 100% !important;
    box-sizing: border-box !important;
    margin: 6px 0 !important;
    border: 0 !important;
    border-radius: 0 !important;
    background: #234B78 !important;
    overflow: visible !important;
}
.st-key-login-card [data-testid="stExpander"] details {
    width: 100% !important;
    box-sizing: border-box !important;
}
.st-key-login-card [data-testid="stExpander"] summary {
    display: grid !important;
    grid-template-columns: minmax(0, 1fr) auto !important;
    align-items: center !important;
    column-gap: 10px !important;
    box-sizing: border-box !important;
    width: 100% !important;
    min-height: 42px !important;
    height: auto !important;
    padding: 10px 12px !important;
    white-space: normal !important;
    overflow: visible !important;
    line-height: 1.4 !important;
    color: #FFFFFF !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
}
.st-key-login-card [data-testid="stExpander"] summary p {
    display: block !important;
    min-width: 0 !important;
    margin: 0 !important;
    padding: 0 !important;
    color: #FFFFFF !important;
    font-family: "Segoe UI", sans-serif !important;
    font-size: 14px !important;
    line-height: 1.4 !important;
    white-space: normal !important;
    overflow-wrap: break-word !important;
    word-break: normal !important;
}
.st-key-login-card [data-testid="stExpander"] summary svg,
.st-key-login-card [data-testid="stExpander"] summary [data-testid="stExpanderToggleIcon"],
.st-key-login-card [data-testid="stExpander"] summary::marker,
.st-key-login-card [data-testid="stExpander"] summary::-webkit-details-marker {
    display: none !important;
    visibility: hidden !important;
    width: 0 !important;
}
.st-key-login-card [data-testid="stExpander"] summary {
    list-style: none !important;
    grid-template-columns: minmax(0, 1fr) !important;
}
.st-key-login-card [data-testid="stExpander"] [data-testid="stExpanderDetails"] {
    display: block !important;
    box-sizing: border-box !important;
    width: 100% !important;
    background: #FFFFFF !important;
    padding: 12px !important;
}
.st-key-login-card [data-testid="stExpander"] [data-testid="stExpanderDetails"] * {
    color: #142B4F !important;
    line-height: 1.4 !important;
}
.st-key-login-card [data-testid="stCaptionContainer"]:last-child {
    color: #667 !important;
    font-size: 12px !important;
}
[data-testid="stDecoration"], #MainMenu, footer { visibility: hidden; }
</style>""", unsafe_allow_html=True)
    with st.container(key="login-shell"):
        with st.container(key="login-card"):
            st.title("LTO ROADWISE")
            st.caption("A Smarter Way to Manage Traffic Violations.")
            role=st.radio("Account type",["Vehicle Owner","Administrator / Officer"],horizontal=True,label_visibility="collapsed")
            ident=st.text_input("Plate number / Username")
            pw=st.text_input("Password",type="default" if st.session_state.get("show_login_password",False) else "password")
            st.checkbox("Show password",key="show_login_password")
            if st.button("Login",type="primary",use_container_width=True):
                try:
                    c.login("owner" if role=="Vehicle Owner" else "admin",ident.strip(),pw)
                    st.session_state.user=dict(c.user); st.rerun()
                except Exception as e: st.error(str(e))
            with st.expander("Forgot password"):
                p=st.text_input("Registered plate",key="reset_plate"); em=st.text_input("Registered email",key="reset_email"); np=st.text_input("New password (8+ characters)",type="password",key="reset_pw")
                if st.button("Reset password"):
                    try: c.reset_password(p,em,np); st.success("Password updated.")
                    except Exception as e: st.error(str(e))
            with st.expander("Verify a receipt"):
                rn=st.text_input("Receipt number"); vc=st.text_input("Verification code")
                if st.button("Verify receipt"):
                    try: st.success(c.verify_receipt(rn,vc))
                    except Exception as e: st.error(str(e))
            st.caption("Office: Mon-Fri 9-5, Sat-Sun 9-3, closed on holidays (PHT)")
def owner_tickets():
    st.subheader("My Traffic Tickets")
    term=st.text_input("Search by ticket number or plate",key="ticket_search")
    rows=c.tickets(term)
    table(rows)
    if rows:
        opts={f"{x['ticket_no']} — {x['status']} — {peso(x['fine'])}":x['id'] for x in rows}
        label=st.selectbox("Select ticket",list(opts)); tid=opts[label]
        t,h=c.ticket_history(tid)
        with st.expander("Ticket details and history"):
            st.write({k:t[k] for k in ["ticket_no","plate","vtype","violation","description","location","issued_at","fine","status","officer"]})
            if t["evidence"] and os.path.isfile(os.path.join(UP,t["evidence"])): st.image(os.path.join(UP,t["evidence"]),caption="Ticket evidence",width=420)
            table([{"Date":a,"Event":b,"Details":d} for a,b,d in h])
        if t["status"]=="UNPAID":
            method=st.selectbox("Payment method",["GCASH","MAYA","QRPH"])
            if st.button("Start payment"):
                try:
                    ref,amt=c.start_payment(tid,method); st.session_state.pending_payment=(ref,amt,method)
                except Exception as e: st.error(str(e))
        pending=st.session_state.get("pending_payment")
        if pending:
            ref,amt,method=pending
            st.warning(f"DEMO PAYMENT ONLY — no real money is collected. {method} amount: {peso(amt)}; reference: {ref}")
            x,y=st.columns(2)
            if x.button("Simulate successful payment"):
                try: c.gateway_event(ref,True); st.session_state.pop("pending_payment",None); st.success("Payment recorded and receipt generated."); st.rerun()
                except Exception as e: st.error(str(e))
            if y.button("Simulate failed payment"):
                try: c.gateway_event(ref,False); st.session_state.pop("pending_payment",None); st.error("Payment failed; ticket returned to unpaid."); st.rerun()
                except Exception as e: st.error(str(e))
        if t["status"]=="UNPAID":
            with st.expander("Contest this ticket"):
                reason=st.selectbox("Reason",["Incorrect violation","Wrong vehicle / plate","I was not at the location","Other"]); expl=st.text_area("Explanation")
                evidence=st.file_uploader("Evidence photo (PNG/JPG/GIF, max 3 MB)",type=["png","jpg","jpeg","gif"],key=f"contest_evidence_{tid}")
                if st.button("Submit contest"):
                    try: run(c.contest,tid,reason,expl,save_evidence_upload(evidence))
                    except Exception as e: st.error(str(e))
    st.subheader("Payment History and Receipts")
    pay=c.q("SELECT p.id,p.ref,t.ticket_no,p.method,p.amount,p.status,COALESCE(p.completed_at,p.created_at) d,r.receipt_no FROM payments p JOIN traffic_tickets t ON t.id=p.ticket_id JOIN vehicles v ON v.id=t.vehicle_id LEFT JOIN payment_receipts r ON r.payment_id=p.id WHERE v.owner_id=? ORDER BY p.id DESC",(c.user["id"],))
    table(pay)
    if pay:
        completed=[p for p in pay if p["receipt_no"]]
        if completed:
            choice=st.selectbox("View receipt",[p["receipt_no"] for p in completed])
            if st.button("Show receipt"): st.code(c.receipt_text(choice))

def owner_seminars():
    st.subheader("Available Seminars")
    av=[x for x in c.q("SELECT * FROM seminars WHERE status='OPEN' AND date>=? ORDER BY date",(today(),)) if c.taken(x["id"])<x["capacity"]]
    table(av)
    if av:
        choices={f"{x['title']} — {x['date']} {x['start']}":x["id"] for x in av}
        pick=st.selectbox("Choose seminar",list(choices))
        if st.button("Reserve seminar"): run(c.book,choices[pick])
    st.subheader("My bookings")
    table(c.q("SELECT b.id,m.title,m.date,m.start,m.venue,b.status,b.attended FROM seminar_bookings b JOIN seminars m ON m.id=b.seminar_id WHERE b.owner_id=? ORDER BY m.date DESC",(c.user["id"],)))

def admin_tickets():
    st.subheader("Ticket Management")
    rows=c.tickets(st.text_input("Search ticket or plate",key="admin_ticket_search")); table(rows)
    with st.expander("Issue a traffic ticket"):
        with st.form("issue_ticket"):
            no=st.text_input("Ticket number (ABC-1234)"); plate=st.text_input("Registered plate number")
            violations=c.q("SELECT * FROM violations ORDER BY name"); vio={f"{v['name']} — {peso(v['fine'])}":v['id'] for v in violations}
            vlabel=st.selectbox("Violation",list(vio)); desc=st.text_input("Description"); loc=st.text_input("Location")
            d=st.date_input("Date"); tm=st.text_input("Time (HH:MM)",value=now()[11:16]); fine=st.text_input("Fine override (leave blank for default)")
            evidence=st.file_uploader("Evidence photo (PNG/JPG/GIF, max 3 MB)",type=["png","jpg","jpeg","gif"])
            submitted=st.form_submit_button("Issue ticket")
        if submitted:
            try: run(c.issue,no,plate,vio[vlabel],desc,loc,str(d),tm,fine,save_evidence_upload(evidence))
            except Exception as e: st.error(str(e))
    if rows:
        opts={f"{t['ticket_no']} — {t['status']}":t['id'] for t in rows}; selected=st.selectbox("Select ticket to edit",list(opts),key="edit_ticket_pick")
        with st.expander("Edit selected unpaid ticket"):
            tid=opts[selected]; t=c.q1("SELECT * FROM traffic_tickets WHERE id=?",(tid,))
            de=st.text_input("Description",t["description"] or ""); lo=st.text_input("Location",t["location"])
            if st.button("Save ticket changes"):
                if t["status"]!="UNPAID": st.error("Only unpaid tickets can be modified.")
                else:
                    try:
                        with c.db: c.db.execute("UPDATE traffic_tickets SET description=?,location=? WHERE id=?",(de,lo,tid)); c.audit("TICKET MODIFIED",t["ticket_no"],"description/location")
                        st.success("Ticket updated."); st.rerun()
                    except Exception as e: st.error(str(e))

def admin_contests():
    rows=c.q("SELECT c.*,t.ticket_no,v.plate FROM contest_requests c JOIN traffic_tickets t ON t.id=c.ticket_id JOIN vehicles v ON v.id=t.vehicle_id ORDER BY c.id")
    table(rows)
    if rows:
        opts={f"#{r['id']} {r['ticket_no']} — {r['status']}":r['id'] for r in rows}; pick=st.selectbox("Select contest",list(opts))
        status=st.selectbox("Decision",["UNDER INVESTIGATION","APPROVED","REJECTED"]); remarks=st.text_area("Official remarks")
        if st.button("Update contest"): run(c.decide,opts[pick],status,remarks)

def admin_seminars():
    st.subheader("Seminar Management")
    rows=c.q("SELECT * FROM seminars ORDER BY date"); table(rows)
    with st.expander("Create seminar"):
        with st.form("new_seminar"):
            title=st.text_input("Title"); desc=st.text_input("Description"); d=st.date_input("Date")
            start=st.text_input("Start time", "10:00"); end=st.text_input("End time", "12:00"); venue=st.text_input("Venue"); cap=st.number_input("Capacity",min_value=1,value=30)
            submit=st.form_submit_button("Create")
        if submit: run(c.new_seminar,title,desc,str(d),start,end,venue,cap)
    regs=c.q("SELECT b.id,o.name,m.title,m.date,b.status,b.attended FROM seminar_bookings b JOIN seminars m ON m.id=b.seminar_id JOIN vehicle_owners o ON o.id=b.owner_id ORDER BY m.date")
    st.subheader("Seminar Registrations"); table(regs)
    if regs:
        opts={f"#{r['id']} {r['name']} — {r['title']} — {r['status']}":r['id'] for r in regs}; pick=st.selectbox("Registration",list(opts))
        status=st.selectbox("Registration status",["CONFIRMED","COMPLETED","CANCELLED"])
        if st.button("Update registration"): run(c.booking_status,opts[pick],status)

def admin_users():
    st.subheader("Registered Vehicle Owners")
    table(c.q("SELECT o.id,o.name,o.email,o.phone,v.plate,v.vtype FROM vehicle_owners o JOIN vehicles v ON v.owner_id=o.id ORDER BY o.id"))
    st.subheader("Officers")
    table(c.q("SELECT id,username,name,role FROM officers ORDER BY id"))

def admin_payments():
    table(c.q("SELECT p.ref,t.ticket_no,v.plate,p.method,p.amount,p.status,p.created_at,p.completed_at,p.simulated FROM payments p JOIN traffic_tickets t ON t.id=p.ticket_id JOIN vehicles v ON v.id=t.vehicle_id ORDER BY p.id DESC"))

def notifications():
    rows=c.q("SELECT * FROM notifications WHERE owner_id=? ORDER BY id DESC",(c.user["id"],))
    table(rows)
    unread=[r for r in rows if not r["read"]]
    if unread:
        opts={f"{r['title']} — {r['created_at']}":r['id'] for r in unread}; pick=st.selectbox("Mark notification as read",list(opts))
        if st.button("Mark read"):
            with c.db: c.db.execute("UPDATE notifications SET read=1 WHERE id=? AND owner_id=?",(opts[pick],c.user["id"]))
            st.rerun()

def admin_schedule():
    st.subheader("Operating Hours")
    days=["Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday"]
    schedules=c.q("SELECT * FROM roadwise_schedules ORDER BY dow")
    table([{"Day":days[r["dow"]],"Opens":r["open"],"Closes":r["close"]} for r in schedules])
    if schedules:
        choices={days[r["dow"]]:r["dow"] for r in schedules}
        chosen=st.selectbox("Select day to update",list(choices))
        row=c.q1("SELECT * FROM roadwise_schedules WHERE dow=?",(choices[chosen],))
        with st.form("update_hours"):
            opening=st.text_input("Opening time (HH:MM)",row["open"])
            closing=st.text_input("Closing time (HH:MM)",row["close"])
            save=st.form_submit_button("Save operating hours")
        if save:
            if not (HM.fullmatch(opening) and HM.fullmatch(closing) and opening<closing): st.error("Enter valid HH:MM times with opening before closing.")
            else:
                with c.db:
                    c.db.execute("UPDATE roadwise_schedules SET open=?,close=? WHERE dow=?",(opening,closing,choices[chosen]))
                    c.audit("HOURS CHANGED",chosen,f"{opening}-{closing}")
                st.success("Operating hours updated."); st.rerun()
    st.divider()
    st.subheader("Holidays and Office Closures")
    holidays=c.q("SELECT * FROM holidays ORDER BY date")
    table(holidays)
    with st.form("add_holiday"):
        holiday_date=st.date_input("Holiday date")
        holiday_name=st.text_input("Holiday name")
        add=st.form_submit_button("Add / update holiday")
    if add:
        if not holiday_name.strip(): st.error("Enter a holiday name.")
        else:
            with c.db:
                c.db.execute("INSERT OR REPLACE INTO holidays(date,name) VALUES(?,?)",(str(holiday_date),holiday_name.strip()))
                c.audit("HOLIDAY SET",str(holiday_date),holiday_name.strip())
            st.success("Holiday saved."); st.rerun()
    if holidays:
        holiday_choices={f"{r['date']} — {r['name']}":r["date"] for r in holidays}
        selected=st.selectbox("Select holiday to remove",list(holiday_choices))
        if st.button("Remove selected holiday"):
            with c.db:
                c.db.execute("DELETE FROM holidays WHERE date=?",(holiday_choices[selected],))
                c.audit("HOLIDAY REMOVED",holiday_choices[selected])
            st.success("Holiday removed."); st.rerun()

def audit_page():
    st.subheader("Audit Trail")
    table(c.q("SELECT * FROM audit_logs ORDER BY id DESC LIMIT 400"))

def reports():
    st.subheader("Database Backup")
    import io
    backup_buffer=io.BytesIO()
    backup_db=sqlite3.connect(":memory:")
    c.db.backup(backup_db)
    backup_buffer.write(backup_db.serialize())
    backup_db.close()
    st.download_button("Download RoadWise database backup",data=backup_buffer.getvalue(),file_name="roadwise-backup.db",mime="application/octet-stream")
    st.subheader("Reports")
    for key,sql in {"Tickets":"SELECT t.ticket_no,v.plate,vi.name violation,t.issued_at,t.fine,t.status FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id JOIN violations vi ON vi.id=t.violation_id ORDER BY t.issued_at","Payments":"SELECT p.ref,t.ticket_no,p.method,p.amount,p.status,p.completed_at,p.simulated FROM payments p JOIN traffic_tickets t ON t.id=p.ticket_id","Contests":"SELECT c.id,t.ticket_no,c.status,c.created_at FROM contest_requests c JOIN traffic_tickets t ON t.id=c.ticket_id","Seminars":"SELECT m.title,m.date,b.status,b.attended FROM seminar_bookings b JOIN seminars m ON m.id=b.seminar_id"}.items():
        rows=c.q(sql)
        import io
        out=io.StringIO(); writer=csv.writer(out)
        if rows:
            writer.writerow(rows[0].keys())
            writer.writerows([tuple(r) for r in rows])
        st.download_button(f"Download {key} CSV",data=out.getvalue(),file_name=key.lower()+".csv",mime="text/csv")

def main():
    user=st.session_state.user
    if not user:
        login_page(); return
    c.user=user
    role=user["role"]
    st.sidebar.title("LTO ROADWISE")
    st.sidebar.write(user["name"]); st.sidebar.caption(role.title())
    if role=="owner": pages=["Dashboard","My Tickets & Payments","Seminars","Notifications"]
    elif role=="admin": pages=["Dashboard","Ticket Management","Payment Monitoring","Contests","Seminar Management","User Management","Schedule & Holidays","Audit Trail","Reports & Backup"]
    else: pages=["Dashboard","Ticket Management","Payment Monitoring","Contests","Seminar Management","User Management","Reports & Backup"]
    page=st.sidebar.radio("Navigation",pages)
    if st.sidebar.button("Logout"):
        c.user=None; st.session_state.user=None; st.rerun()
    st.title(page)
    if page=="Dashboard":
        if role=="owner":
            uid=user["id"]
            for label,val in {"Total Tickets":c.q1("SELECT COUNT(*) n FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE v.owner_id=?",(uid,))["n"],"Unpaid Fines":peso(c.q1("SELECT COALESCE(SUM(fine),0) n FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE v.owner_id=? AND status='UNPAID'",(uid,))["n"]),"Paid Tickets":c.q1("SELECT COUNT(*) n FROM traffic_tickets t JOIN vehicles v ON v.id=t.vehicle_id WHERE v.owner_id=? AND status='PAID'",(uid,))["n"]}.items(): st.metric(label,val)
            st.subheader("Recent tickets"); table(c.tickets()[:6])
        else:
            stats=c.stats(); cols=st.columns(3)
            for i,(k,v) in enumerate(stats.items()): cols[i%3].metric(k,v)
            st.subheader("Recent tickets"); table(c.tickets()[:8])
    elif page=="My Tickets & Payments": owner_tickets()
    elif page=="Seminars": owner_seminars()
    elif page=="Notifications": notifications()
    elif page=="Ticket Management": admin_tickets()
    elif page=="Payment Monitoring": admin_payments()
    elif page=="Contests": admin_contests()
    elif page=="Seminar Management": admin_seminars()
    elif page=="User Management": admin_users()
    elif page=="Schedule & Holidays": admin_schedule()
    elif page=="Audit Trail": audit_page()
    elif page=="Reports & Backup": reports()

main()
