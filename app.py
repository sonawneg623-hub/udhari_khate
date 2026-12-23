"""उधारी खाते – किराणा दुकानासाठी उधारी व्यवस्थापन (Flask PWA, मराठी)

DATABASE_URL  -> Supabase Postgres (pooler) connection string. Not set -> local SQLite file.
"""
import codecs
import csv
import json
import io
import os
import re
import secrets
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import quote, urlparse

from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, send_from_directory, session,
                   url_for)
from flask_sqlalchemy import SQLAlchemy
from markupsafe import Markup
from sqlalchemy.orm import selectinload
from sqlalchemy import case, func, inspect, or_
from sqlalchemy.exc import IntegrityError, InterfaceError, OperationalError
from listparse import auto_pick, build_index, match, parse_list_line, split_voice
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
IST = timezone(timedelta(hours=5, minutes=30))
ASSET_VERSION = "13"  # वाढवा म्हणजे CSS/JS बदल फोनवर लगेच दिसतात

MONTHS_MR = ["जानेवारी", "फेब्रुवारी", "मार्च", "एप्रिल", "मे", "जून",
             "जुलै", "ऑगस्ट", "सप्टेंबर", "ऑक्टोबर", "नोव्हेंबर", "डिसेंबर"]
MAX_PAISE = 10 ** 11  # ₹100 कोटी पेक्षा जास्त नको


def today_ist():
    return datetime.now(IST).date()


# --------------------------------------------------------------------------
# App + config
# --------------------------------------------------------------------------
def database_uri():
    url = os.environ.get("DATABASE_URL", "").strip()
    if not url:
        os.makedirs(os.path.join(BASE_DIR, "instance"), exist_ok=True)
        return "sqlite:///" + os.path.join(BASE_DIR, "instance", "udhari.db")
    # नेहमी psycopg2 driver वापरा (SQLAlchemy 2.1+ चा default psycopg v3 आहे, जो आपण install करत नाही)
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            url = "postgresql+psycopg2://" + url[len(prefix):]
            break
    return url


app = Flask(__name__)
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

IS_PROD = bool(os.environ.get("RENDER")) or os.environ.get("FLASK_ENV") == "production"
app.config.update(
    SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_hex(32),
    SQLALCHEMY_DATABASE_URI=database_uri(),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PROD,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    MAX_CONTENT_LENGTH=5 * 1024 * 1024,  # CSV अपलोडसाठी
    # CSS/JS ला ?v=ASSET_VERSION असतो, म्हणून ते ३० दिवस कॅश करणे सुरक्षित (वारंवार उघडताना नेटवर्क विचारणे थांबते)
    SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=30),
)
if app.config["SQLALCHEMY_DATABASE_URI"].startswith("postgresql"):
    app.config["SQLALCHEMY_ENGINE_OPTIONS"] = {
        "pool_pre_ping": True,
        "pool_recycle": 280,
        "pool_size": 3,
        "max_overflow": 2,
        "connect_args": {"sslmode": os.environ.get("DB_SSLMODE", "require"),
                         "connect_timeout": 8},
    }

SHOP_NAME = os.environ.get("SHOP_NAME", "किराणा दुकान")
db = SQLAlchemy(app)


# --------------------------------------------------------------------------
# Models  (रक्कम paise मध्ये साठवतो – दशांश चुका टाळण्यासाठी)
# --------------------------------------------------------------------------
class User(db.Model):
    __tablename__ = "admin_users"
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)


class Customer(db.Model):
    __tablename__ = "customers"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    page_no = db.Column(db.String(12))  # रजिस्टरचा पान क्रमांक = ग्राहकाचा unique कोड (उदा. 12, 12A)
    phone = db.Column(db.String(10))  # १० अंकी, प्रत्येक ग्राहकाला वेगळा (unique index खाली)
    address = db.Column(db.String(200))
    note = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    entries = db.relationship("Entry", backref="customer", cascade="all, delete-orphan",
                              passive_deletes=False, lazy="dynamic")
    bills = db.relationship("Bill", backref="customer", cascade="all, delete-orphan",
                            passive_deletes=False, lazy="dynamic")
    __table_args__ = (db.Index("uq_customers_phone", "phone", unique=True),
                      db.Index("uq_customers_page_no", "page_no", unique=True))


class Entry(db.Model):
    __tablename__ = "entries"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    kind = db.Column(db.String(10), nullable=False)  # 'credit' = उधार, 'payment' = जमा
    amount_paise = db.Column(db.BigInteger, nullable=False)
    entry_date = db.Column(db.Date, nullable=False, default=today_ist, index=True)
    note = db.Column(db.String(200))
    bill_id = db.Column(db.Integer, index=True)  # बिलातून तयार झालेली उधार नोंद असेल तर
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))

    @property
    def signed(self):
        return self.amount_paise if self.kind == "credit" else -self.amount_paise


class ShopInfo(db.Model):
    """दुकानाची माहिती (एकच ओळ, id=1): नाव, पत्ता, लोगो… बिलावर छापली जाते. लोगो DB मध्ये साठवतो (सर्व्हर बदलला तरी राहतो)."""
    __tablename__ = "shop_info"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(80), nullable=False, default="")
    tagline = db.Column(db.String(100), nullable=False, default="")
    address = db.Column(db.String(200), nullable=False, default="")
    phone = db.Column(db.String(40), nullable=False, default="")
    footer = db.Column(db.String(100), nullable=False, default="")
    prefix = db.Column(db.String(8), nullable=False, default="")
    logo = db.Column(db.LargeBinary)
    logo_mime = db.Column(db.String(20))
    updated_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))


class Product(db.Model):
    """वस्तू (बारकोडसह किंवा बारकोडशिवाय)."""
    __tablename__ = "products"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    barcode = db.Column(db.String(32))  # पर्यायी; असेल तर unique
    price_paise = db.Column(db.BigInteger, nullable=False)  # प्रति 1 एकक (unit) भाव
    unit = db.Column(db.String(20))                         # किलो / लिटर / नग / पॅकेट / डझन
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    tiers = db.relationship("ProductTier", backref="product", cascade="all, delete-orphan",
                            order_by="ProductTier.qty_milli")
    __table_args__ = (db.Index("uq_products_barcode", "barcode", unique=True),)


class ProductTier(db.Model):
    """ठराविक प्रमाणाचा स्वतंत्र भाव: साखर 1 किलो ₹58, ½ किलो ₹29, ¼ किलो ₹15 …"""
    __tablename__ = "product_tiers"
    id = db.Column(db.Integer, primary_key=True)
    product_id = db.Column(db.Integer, db.ForeignKey("products.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    qty_milli = db.Column(db.BigInteger, nullable=False)   # 500 = अर्धा किलो/लिटर
    price_paise = db.Column(db.BigInteger, nullable=False)  # त्या प्रमाणाचा एकूण भाव
    label = db.Column(db.String(30))


class Bill(db.Model):
    __tablename__ = "bills"
    id = db.Column(db.Integer, primary_key=True)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id", ondelete="CASCADE"),
                            nullable=False, index=True)
    bill_date = db.Column(db.Date, nullable=False, default=today_ist, index=True)
    total_paise = db.Column(db.BigInteger, nullable=False)
    payment = db.Column(db.String(10), nullable=False, default="credit", server_default="credit")  # credit=उधार, cash=रोख
    created_at = db.Column(db.DateTime, default=lambda: datetime.now(timezone.utc))
    items = db.relationship("BillItem", backref="bill", cascade="all, delete-orphan",
                            order_by="BillItem.id")


class BillItem(db.Model):
    __tablename__ = "bill_items"
    id = db.Column(db.Integer, primary_key=True)
    bill_id = db.Column(db.Integer, db.ForeignKey("bills.id", ondelete="CASCADE"),
                        nullable=False, index=True)
    name = db.Column(db.String(100), nullable=False)
    barcode = db.Column(db.String(32))
    unit = db.Column(db.String(20))
    price_paise = db.Column(db.BigInteger, nullable=False)  # या बिलातील (बदललेला असू शकणारा) भाव
    qty_milli = db.Column(db.BigInteger, nullable=False)    # 1.5 किलो = 1500
    line_paise = db.Column(db.BigInteger, nullable=False)


# --------------------------------------------------------------------------
# Template helpers
# --------------------------------------------------------------------------
def inr(paise, plain=False):
    paise = int(paise or 0)
    neg = paise < 0
    paise = abs(paise)
    whole, frac = str(paise // 100), paise % 100
    if len(whole) > 3:
        head, tail, parts = whole[:-3], whole[-3:], []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        whole = ",".join(parts + [tail])
    out = whole + (".%02d" % frac if frac else "")
    return ("-" if neg else "") + ("" if plain else "₹") + out


def mdate(d, short=False):
    if not d:
        return ""
    if short:
        return "%d %s %d" % (d.day, MONTHS_MR[d.month - 1][:3], d.year)
    return "%d %s %d" % (d.day, MONTHS_MR[d.month - 1], d.year)


def amt_input(paise):
    """paise -> '1250' / '1250.5' / '1250.05' for the amount input box."""
    return inr(paise, plain=True).replace(",", "") if paise else ""


app.jinja_env.filters["inr"] = inr
app.jinja_env.filters["mdate"] = mdate
app.jinja_env.filters["amt"] = amt_input


_shop_cache = {"t": 0.0, "v": None}
DEFAULT_FOOTER = "धन्यवाद, पुन्हा भेट द्या 🙏"


def _shop_defaults():
    return {"name": SHOP_NAME, "tagline": "", "address": "", "phone": "", "footer": DEFAULT_FOOTER,
            "prefix": "", "has_logo": False, "logo_v": "0", "configured": False}


def get_shop(force=False):
    """दुकान माहिती (३० सेकंद कॅश; सेव्ह केल्यावर लगेच ताजी). DB बंद असेल तर डीफॉल्ट – पान कधी अडत नाही."""
    now = time.time()
    if not force and _shop_cache["v"] is not None and now - _shop_cache["t"] < 30:
        return _shop_cache["v"]
    d = _shop_defaults()
    try:
        row = db.session.get(ShopInfo, 1)
        if row:
            d.update(name=row.name or SHOP_NAME, tagline=row.tagline, address=row.address, phone=row.phone,
                     footer=row.footer or DEFAULT_FOOTER, prefix=row.prefix, has_logo=bool(row.logo),
                     logo_v=str(int(row.updated_at.timestamp())) if row.updated_at else "1",
                     configured=bool(row.name))
    except Exception:
        db.session.rollback()
        return _shop_cache["v"] or d          # जुनी कॅश / डीफॉल्ट; पुढच्या वेळी पुन्हा प्रयत्न
    _shop_cache.update(t=now, v=d)
    return d


def bill_no(b):
    """छापील बिल क्रमांक: उपसर्ग + ४ अंकी क्रम (उदा. GK-0012)."""
    return "%s%04d" % (get_shop()["prefix"], b.id)


app.jinja_env.filters["bno"] = bill_no


@app.context_processor
def inject_globals():
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    shop = get_shop()
    return {
        "shop": shop,
        "shop_name": shop["name"],
        "csrf_token": session["csrf"],
        "logged_in": bool(session.get("uid")),
        "asset_v": ASSET_VERSION,
        "today_label": mdate(today_ist()),
    }


# --------------------------------------------------------------------------
# Security: CSRF, login, throttle
# --------------------------------------------------------------------------
@app.before_request
def csrf_protect():
    if request.method == "POST":
        sent = request.form.get("csrf_token", "")
        if not sent or not secrets.compare_digest(sent, session.get("csrf", "")):
            if request.path.startswith("/api/"):
                return jsonify(error="सुरक्षा तपासणी अयशस्वी. पान रिफ्रेश करा."), 400
            flash("सुरक्षा तपासणी अयशस्वी. कृपया पान रिफ्रेश करून पुन्हा प्रयत्न करा.", "error")
            return redirect(request.referrer or url_for("login"))


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    if request.endpoint not in ("static", "manifest", "service_worker"):
        resp.headers.setdefault("Cache-Control", "no-store")
    return resp


def login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not session.get("uid"):
            return redirect(url_for("login", next=request.path))
        return view(*a, **kw)
    return wrapped


_FAILS = {}  # ip -> [count, first_ts]
MAX_FAILS, WINDOW = 6, 600


def _blocked(ip):
    rec = _FAILS.get(ip)
    if not rec:
        return False
    if time.time() - rec[1] > WINDOW:
        _FAILS.pop(ip, None)
        return False
    return rec[0] >= MAX_FAILS


def _fail(ip):
    rec = _FAILS.get(ip)
    if not rec or time.time() - rec[1] > WINDOW:
        _FAILS[ip] = [1, time.time()]
    else:
        rec[0] += 1


def safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") \
            and not urlparse(target).netloc:
        return target
    return url_for("dashboard")


# --------------------------------------------------------------------------
# Input parsing
# --------------------------------------------------------------------------
_DEVANAGARI = str.maketrans("०१२३४५६७८९", "0123456789")


def parse_amount(raw):
    """'1,250.50' / '१२५०' -> paise (int) or None."""
    s = (raw or "").translate(_DEVANAGARI).replace(",", "").replace("₹", "").strip()
    if not s:
        return None
    try:
        if "." in s:
            whole, frac = s.split(".", 1)
            if not (whole or frac) or not (whole + frac).isdigit() or len(frac) > 2:
                return None
            paise = int(whole or "0") * 100 + int((frac + "00")[:2])
        else:
            if not s.isdigit():
                return None
            paise = int(s) * 100
    except ValueError:
        return None
    return paise if 0 < paise < MAX_PAISE else None


def parse_date(raw):
    try:
        return datetime.strptime((raw or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_phone(raw):
    """फक्त १० अंक स्वीकारतो (मराठी अंक चालतील, स्पेस/'-' काढले जातात). अन्यथा None."""
    s = re.sub(r"[\s\-]", "", (raw or "").translate(_DEVANAGARI))
    return s if len(s) == 10 and s.isascii() and s.isdigit() else None


PAGE_RE = re.compile(r"^[A-Z0-9][A-Z0-9/\-]{0,9}$")


def parse_page_no(raw):
    """रजिस्टर पान क्रमांक: अंक/इंग्रजी अक्षरे/'-'/'/', जास्तीत जास्त १०. मराठी अंक चालतील.
    स्पेस काढतो, अक्षरे CAPITAL करतो (12a -> 12A). अन्यथा None."""
    s = re.sub(r"\s+", "", (raw or "").translate(_DEVANAGARI)).upper()
    return s if PAGE_RE.match(s) else None


def last_page_hint():
    """सर्वात मोठा वापरलेला (फक्त अंकी) पान क्रमांक – नवीन ग्राहक जोडताना सूचना म्हणून."""
    vals = [p for (p,) in db.session.query(Customer.page_no).filter(Customer.page_no.isnot(None))
            if p.isdigit()]
    return max(int(v) for v in vals) if vals else None


def parse_qty(raw):
    """'2' / '1.5' / '०.२५०' -> milli-units (2000 / 1500 / 250). 3 दशांशपर्यंत, >0, <=100000."""
    s_ = (raw if isinstance(raw, str) else str(raw or "")).translate(_DEVANAGARI).replace(",", "").strip()
    if not re.match(r"^\d{1,6}(\.\d{1,3})?$", s_):
        return None
    whole, _, frac = s_.partition(".")
    q = int(whole) * 1000 + int((frac + "000")[:3])
    return q if 0 < q <= 100_000_000 else None


def fmt_qty(q):
    """1500 -> '1.5', 2000 -> '2'."""
    w, f = divmod(int(q), 1000)
    return str(w) if not f else ("%d.%03d" % (w, f)).rstrip("0")


def line_total(price_paise, qty_milli):
    return (price_paise * qty_milli + 500) // 1000


BARCODE_RE = re.compile(r"^[A-Za-z0-9\-\.\$/\+% ]{3,32}$")


def parse_barcode(raw):
    s_ = re.sub(r"\s+", "", (raw or "").translate(_DEVANAGARI))
    return s_.upper() if s_ and BARCODE_RE.match(s_) else None


app.jinja_env.filters["qty"] = fmt_qty
app.jinja_env.globals["ic"] = lambda name, cls="": Markup(
    '<svg class="ic %s" aria-hidden="true"><use href="#i-%s"/></svg>' % (cls, name))


def balance_expr():
    return func.coalesce(func.sum(case((Entry.kind == "credit", Entry.amount_paise),
                                       else_=-Entry.amount_paise)), 0)


def customers_with_balance():
    bal = balance_expr().label("balance")
    return (db.session.query(Customer, bal)
            .outerjoin(Entry, Entry.customer_id == Customer.id)
            .group_by(Customer.id), bal)


# --------------------------------------------------------------------------
# Auth routes
# --------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if session.get("uid"):
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        ip = request.remote_addr or "?"
        if _blocked(ip):
            flash("खूप चुकीचे प्रयत्न झाले. १० मिनिटांनी पुन्हा प्रयत्न करा.", "error")
            return render_template("login.html"), 429
        user = User.query.filter_by(username=request.form.get("username", "").strip()).first()
        if user and check_password_hash(user.password_hash, request.form.get("password", "")):
            _FAILS.pop(ip, None)
            session.clear()
            session.permanent = True
            session["uid"] = user.id
            session["csrf"] = secrets.token_hex(16)
            return redirect(safe_next(request.args.get("next")))
        _fail(ip)
        flash("वापरकर्ता नाव किंवा पासवर्ड चुकीचा आहे.", "error")
    return render_template("login.html")


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("तुम्ही बाहेर पडलात.", "success")
    return redirect(url_for("login"))


LOGO_MAX = 400_000


def _sniff_logo(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


@app.route("/shop", methods=["GET", "POST"])
@login_required
def shop_settings():
    row = db.session.get(ShopInfo, 1)
    if request.method == "POST":
        f = request.form
        name = re.sub(r"\s+", " ", f.get("name", "")).strip()
        if not name:
            flash("दुकानाचे नाव टाका.", "error")
        else:
            if not row:
                row = ShopInfo(id=1)
                db.session.add(row)
            row.name = name[:80]
            row.tagline = re.sub(r"\s+", " ", f.get("tagline", "")).strip()[:100]
            row.address = re.sub(r"[ \t]+", " ", f.get("address", "")).strip()[:200]
            row.phone = re.sub(r"[^0-9+,\-/ ()]", "", f.get("phone", "")).strip()[:40]
            row.footer = re.sub(r"\s+", " ", f.get("footer", "")).strip()[:100]
            row.prefix = re.sub(r"[^A-Za-z0-9\u0900-\u097F\-]", "", f.get("prefix", ""))[:8]
            msg_err = None
            file = request.files.get("logo")
            if f.get("remove_logo") == "1":
                row.logo, row.logo_mime = None, None
            if file and file.filename:
                data = file.read(LOGO_MAX + 1)
                mime = _sniff_logo(data)
                if len(data) > LOGO_MAX:
                    msg_err = "लोगो खूप मोठा आहे (कमाल ४०० KB). लहान फोटो निवडा."
                elif not mime:
                    msg_err = "लोगो PNG, JPG किंवा WEBP असावा."
                else:
                    row.logo, row.logo_mime = data, mime
            if msg_err:
                db.session.rollback()
                flash(msg_err, "error")
            else:
                row.updated_at = datetime.now(timezone.utc)
                db.session.commit()
                get_shop(force=True)
                flash("दुकानाची माहिती जतन केली – आता बिलावर दिसेल.", "success")
                return redirect(url_for("shop_settings"))
    cur = get_shop(force=True)
    form = {k: (request.form.get(k) if request.method == "POST" else (getattr(row, k) if row else "")) or ""
            for k in ("name", "tagline", "address", "phone", "footer", "prefix")}
    if not form["name"] and request.method != "POST":
        form["name"] = SHOP_NAME if not row else ""
    return render_template("shop.html", f=form, cur=cur)


@app.route("/shop/logo")
def shop_logo():
    row = db.session.get(ShopInfo, 1)
    if not row or not row.logo:
        abort(404)
    resp = Response(row.logo, mimetype=row.logo_mime or "image/png")
    resp.headers["Cache-Control"] = "public, max-age=86400"
    return resp


@app.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        user = db.session.get(User, session["uid"])
        old, new, again = (request.form.get(k, "") for k in ("old", "new", "again"))
        if not check_password_hash(user.password_hash, old):
            flash("सध्याचा पासवर्ड चुकीचा आहे.", "error")
        elif len(new) < 6:
            flash("नवीन पासवर्ड किमान ६ अक्षरांचा असावा.", "error")
        elif new != again:
            flash("नवीन पासवर्ड दोन्ही ठिकाणी सारखा नाही.", "error")
        else:
            user.password_hash = generate_password_hash(new)
            db.session.commit()
            flash("पासवर्ड बदलला गेला.", "success")
            return redirect(url_for("dashboard"))
    return render_template("password.html")


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    today = today_ist()
    base, bal = customers_with_balance()
    total_due = db.session.query(balance_expr()).select_from(Entry).scalar() or 0
    due_count = base.having(bal > 0).count()
    top_dues = base.having(bal > 0).order_by(bal.desc()).limit(5).all()

    def day_sum(kind):
        return (db.session.query(func.coalesce(func.sum(Entry.amount_paise), 0))
                .filter(Entry.kind == kind, Entry.entry_date == today).scalar())

    recent = (Entry.query.join(Customer)
              .order_by(Entry.created_at.desc(), Entry.id.desc()).limit(8).all())
    return render_template(
        "dashboard.html", total_due=total_due, due_count=due_count,
        customer_total=Customer.query.count(), top_dues=top_dues,
        today_credit=day_sum("credit"), today_payment=day_sum("payment"), recent=recent)


# --------------------------------------------------------------------------
# Customers
# --------------------------------------------------------------------------
@app.route("/customers")
@login_required
def customers():
    q = request.args.get("q", "").strip()[:60]
    f = request.args.get("f") if request.args.get("f") in ("due", "nopage") else None
    sort = "page" if request.args.get("s") == "page" else "name"
    base, bal = customers_with_balance()
    order = []
    if q:
        qn = q.translate(_DEVANAGARI)
        esc = qn.replace("%", "").replace("_", "")
        conds = [Customer.name.ilike("%" + esc + "%"), Customer.page_no.ilike(esc + "%")]
        if esc.isdigit() and len(esc) >= 3:  # लहान अंकांनी (उदा. "12") मोबाईल नंबरमध्ये गोंधळ नको
            conds.append(Customer.phone.like("%" + esc + "%"))
        base = base.filter(or_(*conds))
        # पान क्रमांक अगदी जुळला तर तो सर्वात वर
        order.append(case((func.upper(Customer.page_no) == qn.upper().strip(), 0), else_=1))
    if f == "due":
        base = base.having(bal > 0)
        order.append(bal.desc())
    elif f == "nopage":
        base = base.filter(Customer.page_no.is_(None))
    order.append(Customer.name)
    rows = base.order_by(*order).all()
    if sort == "page":  # वहीसारखा नैसर्गिक क्रम: 5, 12A, 100 (अंक आधी, मग अक्षरे; पान नसलेले शेवटी)
        want = q.translate(_DEVANAGARI).upper().strip() if q else None

        def page_key(row):
            p = row[0].page_no
            m = re.match(r"\d+", p or "")
            return (0 if (want and p == want) else 1, p is None,
                    int(m.group()) if m else 10 ** 12, p or "", row[0].name)
        rows.sort(key=page_key)
    nopage_count = Customer.query.filter(Customer.page_no.is_(None)).count()
    return render_template("customers.html", rows=rows, q=q, f=f, sort=sort, nopage_count=nopage_count)


DUP_MSG = "हा मोबाईल नंबर आधीच “%s” या ग्राहकासाठी नोंदवलेला आहे. प्रत्येक ग्राहकाचा नंबर वेगळा हवा."
DUP_PAGE_MSG = "हा पान क्रमांक आधीच “%s” या ग्राहकासाठी वापरलेला आहे. प्रत्येक ग्राहकाचा पान क्रमांक वेगळा हवा."


def _customer_from_form(c):
    name = request.form.get("name", "").strip()
    page_no = parse_page_no(request.form.get("page_no"))
    phone = parse_phone(request.form.get("phone"))
    if not name:
        flash("ग्राहकाचे नाव आवश्यक आहे.", "error")
        return False
    if not page_no:
        flash("रजिस्टरचा पान क्रमांक आवश्यक आहे (अंक किंवा अक्षरे, जास्तीत जास्त १० – उदा. 12 किंवा 12A).", "error")
        return False
    other = Customer.query.filter(Customer.page_no == page_no, Customer.id != (c.id or 0)).first()
    if other:
        flash(DUP_PAGE_MSG % other.name, "error")
        return False
    if not phone:
        flash("मोबाईल नंबर आवश्यक आहे आणि तो अचूक १० अंकी असावा.", "error")
        return False
    other = Customer.query.filter(Customer.phone == phone, Customer.id != (c.id or 0)).first()
    if other:
        flash(DUP_MSG % other.name, "error")
        return False
    c.name = name[:100]
    c.page_no = page_no
    c.phone = phone
    c.address = request.form.get("address", "").strip()[:200] or None
    c.note = request.form.get("note", "").strip()[:200] or None
    return True


def _commit_customer(c):
    """commit करतो; दोन जणांनी एकाच वेळी तोच नंबर टाकला तरी DB unique index अडवतो."""
    try:
        db.session.commit()
        return True
    except IntegrityError:
        db.session.rollback()
        flash("हा पान क्रमांक किंवा मोबाईल नंबर नुकताच दुसऱ्या ग्राहकासाठी वापरला गेला आहे. पुन्हा तपासा.", "error")
        return False


@app.route("/customers/new", methods=["GET", "POST"])
@login_required
def customer_new():
    c = Customer()
    if request.method == "POST" and _customer_from_form(c):
        db.session.add(c)
        if _commit_customer(c):
            flash("ग्राहक जोडला: %s" % c.name, "success")
            return redirect(url_for("customer_detail", cid=c.id))
        c = Customer()
    return render_template("customer_form.html", c=c, form=request.form, is_new=True,
                           last_page=last_page_hint())


@app.route("/customers/<int:cid>")
@login_required
def customer_detail(cid):
    c = db.get_or_404(Customer, cid)
    entries = c.entries.order_by(Entry.entry_date, Entry.id).all()
    running, rows = 0, []
    for e in entries:
        running += e.signed
        rows.append((e, running))
    rows.reverse()  # नवीन नोंदी वर
    total_credit = sum(e.amount_paise for e in entries if e.kind == "credit")
    total_paid = sum(e.amount_paise for e in entries if e.kind == "payment")
    balance = total_credit - total_paid
    wa = None
    if c.phone and balance > 0:
        msg = ("नमस्कार %s, %s मधील आपला बाकी हिशोब %s आहे. "
               "कृपया सवडीने जमा करावा. धन्यवाद 🙏") % (c.name, get_shop()["name"], inr(balance))
        wa = "https://wa.me/91%s?text=%s" % (c.phone, quote(msg))
    cash_bills = Bill.query.filter_by(customer_id=c.id, payment="cash").order_by(Bill.id.desc()).limit(10).all()
    return render_template("customer_detail.html", c=c, rows=rows, balance=balance, cash_bills=cash_bills,
                           total_credit=total_credit, total_paid=total_paid, wa=wa)


@app.route("/customers/<int:cid>/edit", methods=["GET", "POST"])
@login_required
def customer_edit(cid):
    c = db.get_or_404(Customer, cid)
    if request.method == "POST" and _customer_from_form(c):
        if _commit_customer(c):
            flash("ग्राहकाची माहिती बदलली.", "success")
            return redirect(url_for("customer_detail", cid=c.id))
    db.session.rollback()
    c = db.get_or_404(Customer, cid)
    return render_template("customer_form.html", c=c, form=request.form, is_new=False,
                           last_page=last_page_hint())


@app.route("/customers/<int:cid>/delete", methods=["POST"])
@login_required
def customer_delete(cid):
    c = db.get_or_404(Customer, cid)
    name = c.name
    db.session.delete(c)
    db.session.commit()
    flash("ग्राहक व त्याच्या सर्व नोंदी काढल्या: %s" % name, "success")
    return redirect(url_for("customers"))


# --------------------------------------------------------------------------
# Entries
# --------------------------------------------------------------------------
def _entry_from_form(e):
    kind = request.form.get("kind")
    amount = parse_amount(request.form.get("amount"))
    when = parse_date(request.form.get("entry_date")) or None
    if kind not in ("credit", "payment"):
        flash("नोंदीचा प्रकार निवडा.", "error")
    elif amount is None:
        flash("योग्य रक्कम टाका (० पेक्षा जास्त).", "error")
    elif when is None:
        flash("योग्य तारीख निवडा.", "error")
    else:
        e.kind, e.amount_paise, e.entry_date = kind, amount, when
        e.note = request.form.get("note", "").strip()[:200] or None
        return True
    return False


@app.route("/customers/<int:cid>/entry/new", methods=["GET", "POST"])
@login_required
def entry_new(cid):
    c = db.get_or_404(Customer, cid)
    e = Entry(customer_id=c.id, kind=request.args.get("kind", "credit"), entry_date=today_ist())
    if e.kind not in ("credit", "payment"):
        e.kind = "credit"
    if request.method == "POST" and _entry_from_form(e):
        db.session.add(e)
        db.session.commit()
        flash(("उधार नोंदवला: " if e.kind == "credit" else "जमा नोंदवले: ") + inr(e.amount_paise),
              "success")
        return redirect(url_for("customer_detail", cid=c.id))
    return render_template("entry_form.html", c=c, e=e, form=request.form, is_new=True)


@app.route("/entries/<int:eid>/edit", methods=["GET", "POST"])
@login_required
def entry_edit(eid):
    e = db.get_or_404(Entry, eid)
    if e.bill_id:
        flash("ही नोंद बिलातून तयार झाली आहे. बिल उघडा – चूक असेल तर बिल रद्द करून नवीन बनवा.", "error")
        return redirect(url_for("bill_view", bid=e.bill_id))
    if request.method == "POST" and _entry_from_form(e):
        db.session.commit()
        flash("नोंद बदलली.", "success")
        return redirect(url_for("customer_detail", cid=e.customer_id))
    db.session.rollback()
    return render_template("entry_form.html", c=e.customer, e=e, form=request.form, is_new=False)


@app.route("/entries/<int:eid>/delete", methods=["POST"])
@login_required
def entry_delete(eid):
    e = db.get_or_404(Entry, eid)
    cid = e.customer_id
    if e.bill_id:  # बिलाची नोंद काढली तर बिलही रद्द
        b = db.session.get(Bill, e.bill_id)
        if b:
            db.session.delete(b)
    db.session.delete(e)
    db.session.commit()
    flash("नोंद काढली.", "success")
    return redirect(url_for("customer_detail", cid=cid))


# --------------------------------------------------------------------------
# वस्तू (Products)
# --------------------------------------------------------------------------
def api_login_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not session.get("uid"):
            return jsonify(error="login"), 401
        return view(*a, **kw)
    return wrapped


UNITS = ["किलो", "लिटर", "नग", "पॅकेट", "डझन"]
MAX_TIERS = 10


def tier_label_auto(q, unit):
    if unit == "किलो" and q < 1000:
        return "%d ग्रॅम" % q
    if unit == "लिटर" and q < 1000:
        return "%d मिली" % q
    return "%s %s" % (fmt_qty(q), unit or "नग")


def _tier_json(t, unit):
    return {"id": t.id, "label": t.label or tier_label_auto(t.qty_milli, unit),
            "qty": fmt_qty(t.qty_milli), "price": inr(t.price_paise, plain=True).replace(",", "")}


def _product_json(p):
    return {"id": p.id, "name": p.name, "barcode": p.barcode or "", "unit": p.unit or "नग",
            "price": inr(p.price_paise, plain=True).replace(",", ""),
            "tiers": [_tier_json(t, p.unit) for t in p.tiers]}


def _parse_tiers(qtys, prices, labels, unit):
    """फॉर्मच्या याद्या -> ([(qty_milli, price_paise, label)], error). रिकाम्या ओळी वगळतो."""
    out, seen = [], set()
    for i, (q_raw, p_raw) in enumerate(zip(qtys, prices), 1):
        q_raw, p_raw = (q_raw or "").strip(), (p_raw or "").strip()
        if not q_raw and not p_raw:
            continue
        q, pr = parse_qty(q_raw), parse_amount(p_raw)
        if q is None or pr is None:
            return None, "पॅक भाव ओळ %d: प्रमाण आणि किंमत दोन्ही योग्य टाका." % i
        if q in seen:
            return None, "पॅक भाव: %s हे प्रमाण दोनदा आले आहे." % fmt_qty(q)
        seen.add(q)
        label = re.sub(r"\s+", " ", (labels[i - 1] if i - 1 < len(labels) else "").strip())[:30]
        out.append((q, pr, label or None))
    if len(out) > MAX_TIERS:
        return None, "पॅक भाव कमाल %d." % MAX_TIERS
    return out, None


def _product_from_values(p, name, barcode_raw, price_raw, unit_raw=None, tiers=None):
    """(ok, message). p वर मूल्ये भरतो. tiers=None म्हणजे पॅक भाव बदलू नका."""
    name = re.sub(r"\s+", " ", (name or "").strip())
    price = parse_amount(price_raw)
    barcode = None
    unit = (unit_raw or "").strip() or None
    if unit and unit not in UNITS:
        return False, "एकक यादीतून निवडा."
    if (barcode_raw or "").strip():
        barcode = parse_barcode(barcode_raw)
        if not barcode:
            return False, "बारकोड ३–३२ अक्षरांचा (अंक/अक्षरे) असावा."
    if not name or len(name) > 100:
        return False, "वस्तूचे नाव आवश्यक आहे (कमाल १०० अक्षरे)."
    if price is None:
        return False, "योग्य किंमत टाका (० पेक्षा जास्त)."
    if barcode:
        other = Product.query.filter(Product.barcode == barcode, Product.id != (p.id or 0)).first()
        if other:
            return False, "हा बारकोड आधीच “%s” साठी वापरला आहे." % other.name
    p.name, p.barcode, p.price_paise, p.unit = name, barcode, price, (unit or "नग")
    if tiers is not None:
        p.tiers[:] = [ProductTier(qty_milli=q, price_paise=pr, label=lb) for q, pr, lb in tiers]
    return True, ""


def _form_tiers(unit):
    return _parse_tiers(request.form.getlist("tier_qty"), request.form.getlist("tier_price"),
                        request.form.getlist("tier_label"), unit)


@app.route("/products")
@login_required
def products():
    q = request.args.get("q", "").strip()
    query = Product.query.options(selectinload(Product.tiers))
    if q:
        like = "%" + q.replace("%", "").replace("_", "") + "%"
        query = query.filter(or_(Product.name.ilike(like), Product.barcode.ilike(like)))
    items = query.order_by(Product.name).limit(300).all()
    return render_template("products.html", items=items, q=q, total=Product.query.count())


@app.route("/products/new", methods=["GET", "POST"])
@login_required
def product_new():
    p = Product()
    if request.method == "POST":
        tiers, terr = _form_tiers(request.form.get("unit"))
        ok_, msg = (False, terr) if terr else _product_from_values(
            p, request.form.get("name"), request.form.get("barcode"), request.form.get("price"),
            request.form.get("unit"), tiers)
        if ok_:
            db.session.add(p)
            try:
                db.session.commit()
                flash("वस्तू जोडली.", "success")
                return redirect(url_for("products"))
            except IntegrityError:
                db.session.rollback()
                msg = "हा बारकोड नुकताच वापरला गेला आहे."
        flash(msg, "error")
    return render_template("product_form.html", p=p, form=request.form, is_new=True, units=UNITS,
                           prefill=request.args.get("barcode", ""))


@app.route("/products/<int:pid>/edit", methods=["GET", "POST"])
@login_required
def product_edit(pid):
    p = db.get_or_404(Product, pid)
    if request.method == "POST":
        tiers, terr = _form_tiers(request.form.get("unit"))
        ok_, msg = (False, terr) if terr else _product_from_values(
            p, request.form.get("name"), request.form.get("barcode"), request.form.get("price"),
            request.form.get("unit"), tiers)
        if ok_:
            try:
                db.session.commit()
                flash("वस्तू बदलली.", "success")
                return redirect(url_for("products"))
            except IntegrityError:
                db.session.rollback()
                msg = "हा बारकोड नुकताच वापरला गेला आहे."
        else:
            db.session.rollback()
        flash(msg, "error")
    return render_template("product_form.html", p=p, form=request.form, is_new=False, prefill="", units=UNITS)


@app.route("/products/<int:pid>/delete", methods=["POST"])
@login_required
def product_delete(pid):
    p = db.get_or_404(Product, pid)
    db.session.delete(p)  # जुन्या बिलांवर परिणाम नाही (बिलात नाव/भाव स्वतंत्र साठवले आहेत)
    db.session.commit()
    flash("वस्तू काढली.", "success")
    return redirect(url_for("products"))


@app.route("/api/product")
@api_login_required
def api_product_lookup():
    code = parse_barcode(request.args.get("code"))
    p = Product.query.options(selectinload(Product.tiers)).filter_by(barcode=code).first() if code else None
    if not p:
        return jsonify(found=False, code=code or ""), 404
    return jsonify(found=True, product=_product_json(p))


@app.route("/api/products")
@api_login_required
def api_product_search():
    if request.args.get("all"):  # बिलातील "वस्तू यादी" टॅबसाठी: सर्व वस्तू
        rows = Product.query.options(selectinload(Product.tiers)).order_by(Product.name).limit(1000).all()
        return jsonify(items=[_product_json(p) for p in rows])
    q = request.args.get("q", "").strip().replace("%", "").replace("_", "")
    if not q:
        return jsonify(items=[])
    rows = (Product.query.options(selectinload(Product.tiers)).filter(or_(Product.name.ilike("%" + q + "%"), Product.barcode.ilike(q + "%")))
            .order_by(Product.name).limit(12).all())
    return jsonify(items=[_product_json(p) for p in rows])


@app.route("/api/product", methods=["POST"])
@api_login_required
def api_product_create():
    p = Product()
    unit = request.form.get("unit")
    tiers = None
    if request.form.getlist("tier_qty"):
        tiers, terr = _form_tiers(unit)
        if terr:
            return jsonify(error=terr), 400
    ok_, msg = _product_from_values(p, request.form.get("name"), request.form.get("barcode"),
                                    request.form.get("price"), unit, tiers=tiers)
    if not ok_:
        return jsonify(error=msg), 400
    db.session.add(p)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify(error="हा बारकोड नुकताच वापरला गेला आहे."), 400
    return jsonify(product=_product_json(p)), 201


# --------------------------------------------------------------------------
# नमुना यादी + भाव यादी (CSV ने भाव एकदम बदला)
# --------------------------------------------------------------------------
def _tier_cell(p):
    return "|".join("%s:%s" % (fmt_qty(t.qty_milli), inr(t.price_paise, plain=True).replace(",", ""))
                    for t in p.tiers)


def _parse_tier_cell(raw):
    """'0.25:15|0.5:29' -> ([(q, price, None)], error)"""
    qs, ps = [], []
    for part in (raw or "").replace(";", "|").split("|"):
        part = part.strip()
        if not part:
            continue
        q, _, pr = part.partition(":")
        qs.append(q)
        ps.append(pr)
    return _parse_tiers(qs, ps, [], None)


def _price_round(unit_price_paise, q_milli):
    """नमुना पॅक भाव: जवळच्या १ रुपयावर (अर्धा वर)."""
    return max(100, ((unit_price_paise * q_milli // 1000) + 50) // 100 * 100)


@app.route("/products/seed-sample", methods=["POST"])
@login_required
def products_seed_sample():
    from sample_products import SAMPLE, tier_qtys
    have = {p.name for p in Product.query.with_entities(Product.name)}
    added = 0
    for name, unit, price in SAMPLE:
        if name in have:
            continue
        pp = price * 100
        p = Product(name=name, unit=unit, price_paise=pp)
        for q in tier_qtys(unit, price):
            qm = int(round(q * 1000))
            p.tiers.append(ProductTier(qty_milli=qm, price_paise=pp if qm == 1000 else _price_round(pp, qm)))
        db.session.add(p)
        added += 1
    db.session.commit()
    flash("%d नमुना वस्तू जोडल्या. हे भाव अंदाजे आहेत – तुमच्या दुकानातील भावांप्रमाणे बदला." % added
          if added else "नमुना यादीतील सर्व वस्तू आधीच आहेत.", "success")
    return redirect(url_for("products"))


@app.route("/products/rates")
@login_required
def products_rates():
    return render_template("rates.html", total=Product.query.count())


@app.route("/export/products.csv")
@login_required
def export_products():
    rows = [[csv_safe(p.name), p.unit or "नग", inr(p.price_paise, plain=True).replace(",", ""),
             p.barcode or "", _tier_cell(p)] for p in Product.query.options(selectinload(Product.tiers)).order_by(Product.name).all()]
    return csv_response(rows, "vastu-bhav-%s.csv" % today_ist().isoformat(),
                        ["नाव", "एकक", "भाव (₹ प्रति एकक)", "बारकोड", "पॅक भाव (प्रमाण:भाव|…)"])


_PROD_ALIASES = {
    "name": ["नाव", "वस्तू", "name", "product", "item"],
    "unit": ["एकक", "unit"],
    "price": ["भाव", "भाव (₹ प्रति एकक)", "किंमत", "दर", "price", "rate"],
    "barcode": ["बारकोड", "barcode", "code"],
    "tiers": ["पॅक भाव", "पॅक भाव (प्रमाण:भाव|…)", "tiers", "packs"],
}


@app.route("/products/rates/import", methods=["POST"])
@login_required
def products_rates_import():
    f = request.files.get("file")
    try:
        text = decode_csv_bytes(f.read() if f else b"")
        first = text.split("\n", 1)[0]
        delim = max(",;\t", key=first.count)
        rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delim))
        if len(rows) > 5001:
            raise ImportFail("कमाल ५००० वस्तू.")
        prod_map = {_norm_header(a): f for f, al in _PROD_ALIASES.items() for a in al}
        col = {}
        for i, h in enumerate(rows[0] if rows else []):
            fld = prod_map.get(_norm_header(h))
            if fld and fld not in col:
                col[fld] = i
        if "name" not in col or "price" not in col:
            raise ImportFail("पहिल्या ओळीत 'नाव' आणि 'भाव' स्तंभ आवश्यक आहेत. निर्यात केलेली फाइल वापरा.")
    except (ImportFail, csv.Error) as exc:
        flash(str(exc), "error")
        return redirect(url_for("products_rates"))

    def cell(r, fld):
        i = col.get(fld)
        return csv_unsafe(r[i].strip()) if i is not None and i < len(r) else ""

    rep = {"updated": 0, "added": 0, "errors": [], "error_count": 0, "rows": 0}
    by_code = {p.barcode: p for p in Product.query.filter(Product.barcode.isnot(None))}
    by_name = {p.name: p for p in Product.query.options(selectinload(Product.tiers))}
    for ln, r in enumerate(rows[1:], 2):
        if not any(x.strip() for x in r):
            continue
        rep["rows"] += 1
        name, code_raw = re.sub(r"\s+", " ", cell(r, "name")), cell(r, "barcode")
        code = parse_barcode(code_raw) if code_raw else None
        p = by_code.get(code) if code else None
        p = p or by_name.get(name)
        new = p is None
        if new:
            p = Product()
        tiers = None
        if "tiers" in col:
            tiers, terr = _parse_tier_cell(cell(r, "tiers"))
            if terr:
                rep["error_count"] += 1
                rep["errors"].append((ln, terr))
                continue
        ok_, msg = _product_from_values(p, name, code_raw or (p.barcode or ""), cell(r, "price"),
                                        cell(r, "unit") or p.unit, tiers)
        if not ok_:
            rep["error_count"] += 1
            if len(rep["errors"]) < 50:
                rep["errors"].append((ln, msg))
            continue
        if new:
            db.session.add(p)
            rep["added"] += 1
            by_name[p.name] = p
            if p.barcode:
                by_code[p.barcode] = p
        else:
            rep["updated"] += 1
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        flash("साठवताना अडचण आली. काहीही बदलले नाही.", "error")
        return redirect(url_for("products_rates"))
    return render_template("rates.html", total=Product.query.count(), report=rep)


# --------------------------------------------------------------------------
# बोललेली / टाईप केलेली यादी -> वस्तू जुळवणी
# --------------------------------------------------------------------------
@app.route("/api/list/parse", methods=["POST"])
@api_login_required
def api_list_parse():
    """बोललेली/टाईप केलेली यादी -> ओळी -> वस्तूंशी जुळवणी (फक्त सुचवणी; काहीही आपोआप साठवत नाही)."""
    text = (request.form.get("text") or "")[:6000]
    if not text.strip():
        return jsonify(error="आधी यादी बोला किंवा टाईप करा."), 400
    lines = split_voice(text)
    lines = [re.sub(r"\s+", " ", ln).strip()[:200] for ln in lines]
    lines = [ln for ln in lines if ln][:100]
    if not lines:
        return jsonify(error="यादीत काहीही वाचता आले नाही."), 422
    prods = Product.query.options(selectinload(Product.tiers)).all()
    index = build_index([(p.id, p.name) for p in prods])
    by_id = {p.id: p for p in prods}
    rows = []
    for ln in lines:
        pl = parse_list_line(ln)
        cands = match(pl["name"], index, k=5) if pl["name"] else []
        rows.append({
            "raw": ln, "name": pl["name"], "qty_milli": pl["qty_milli"], "unit": pl["unit"],
            "best": auto_pick(cands),
            "cands": [dict(_product_json(by_id[pid]), score=sc) for pid, sc in cands],
        })
    return jsonify(rows=rows)


# --------------------------------------------------------------------------
# बिल  (बिल = एक उधार नोंद खातेवहीत)
# --------------------------------------------------------------------------
MAX_BILL_ITEMS = 100


def _parse_cart(raw):
    """JSON -> (items, error). सर्व रकमा सर्व्हरवर पुन्हा मोजतो; ब्राउझरवर विश्वास नाही."""
    try:
        data = json.loads(raw or "[]")
    except ValueError:
        return None, "बिलाची माहिती वाचता आली नाही. पुन्हा प्रयत्न करा."
    if not isinstance(data, list) or not data:
        return None, "बिलात किमान एक वस्तू जोडा."
    if len(data) > MAX_BILL_ITEMS:
        return None, "एका बिलात कमाल %d वस्तू." % MAX_BILL_ITEMS
    items = []
    for i, it in enumerate(data, 1):
        if not isinstance(it, dict):
            return None, "वस्तू %d चुकीची आहे." % i
        name = re.sub(r"\s+", " ", str(it.get("name", "")).strip())
        price = parse_amount(str(it.get("price", "")))
        qty = parse_qty(it.get("qty", ""))
        if not name or len(name) > 100:
            return None, "वस्तू %d: नाव आवश्यक आहे." % i
        if price is None:
            return None, "वस्तू %d (%s): योग्य किंमत टाका." % (i, name)
        if qty is None:
            return None, "वस्तू %d (%s): योग्य संख्या/वजन टाका." % (i, name)
        barcode = parse_barcode(str(it.get("barcode", ""))) if str(it.get("barcode", "")).strip() else None
        unit = str(it.get("unit", "")).strip()
        unit = unit if unit in UNITS else None
        items.append({"name": name, "barcode": barcode, "unit": unit, "price": price, "qty": qty,
                      "line": line_total(price, qty), "pid": it.get("pid"),
                      "save_price": bool(it.get("save_price"))})
    return items, None


@app.route("/bill/new", methods=["GET", "POST"])
@login_required
def bill_new():
    cid = request.values.get("cid", type=int)
    c = db.session.get(Customer, cid) if cid else None
    if request.method == "POST":
        if not c:
            flash("ग्राहक निवडा.", "error")
        else:
            items, err = _parse_cart(request.form.get("items"))
            when = parse_date(request.form.get("bill_date")) or None
            total = sum(i["line"] for i in items) if items else 0
            if err:
                flash(err, "error")
            elif when is None:
                flash("योग्य तारीख निवडा.", "error")
            elif total <= 0 or total >= MAX_PAISE:
                flash("बिलाची एकूण रक्कम योग्य नाही.", "error")
            else:
                pay = "cash" if request.form.get("payment") == "cash" else "credit"
                b = Bill(customer_id=c.id, bill_date=when, total_paise=total, payment=pay)
                for i in items:
                    b.items.append(BillItem(name=i["name"], barcode=i["barcode"], unit=i["unit"], price_paise=i["price"],
                                            qty_milli=i["qty"], line_paise=i["line"]))
                db.session.add(b)
                db.session.flush()
                if pay == "credit":  # रोख बिलाची खातेवहीत उधार नोंद होत नाही
                    db.session.add(Entry(customer_id=c.id, kind="credit", amount_paise=total,
                                         entry_date=when, bill_id=b.id, note="बिल क्र. %s" % bill_no(b)))
                for i in items:  # 'भाव कायम करा' निवडलेल्या वस्तूंचा catalog भाव बदला
                    if i["save_price"] and isinstance(i["pid"], int):
                        p = db.session.get(Product, i["pid"])
                        if p:
                            p.price_paise = i["price"]
                db.session.commit()
                if pay == "cash":
                    flash("बिल क्र. %s जतन केले – रोख दिले (खात्यात उधार जोडले नाही)." % bill_no(b), "success")
                else:
                    flash("बिल क्र. %s जतन केले आणि %s च्या खात्यात उधार म्हणून जोडले." % (bill_no(b), c.name), "success")
                pr = request.form.get("print")
                return redirect(url_for("bill_view", bid=b.id, **({"print": pr} if pr in ("80", "58", "a4") else {})))
    custs = Customer.query.order_by(Customer.name).all() if not c else []
    return render_template("bill_new.html", c=c, custs=custs, today_iso=today_ist().isoformat(),
                           n_products=Product.query.count())


def _bill_text(b):
    c = b.customer
    sh = get_shop()
    lines = ["*%s*" % sh["name"]]
    if sh["address"]:
        lines.append(sh["address"])
    if sh["phone"]:
        lines.append("☎ " + sh["phone"])
    lines += ["बिल क्र. %s · %s" % (bill_no(b), mdate(b.bill_date)), "ग्राहक: %s" % c.name, ""]
    for it in b.items:
        lines.append("%s  %s%s × %s = %s" % (it.name, fmt_qty(it.qty_milli), (" " + it.unit) if it.unit else "",
                                           inr(it.price_paise, plain=True),
                                           inr(it.line_paise)))
    lines += ["", "*एकूण: %s*" % inr(b.total_paise)]
    if b.payment == "cash":
        lines.append("✅ रोख मिळाले – धन्यवाद")
    bal = (db.session.query(balance_expr()).filter(Entry.customer_id == c.id).scalar()) or 0
    if bal > 0:
        lines.append("आपली एकूण बाकी: %s" % inr(bal))
    lines.append(sh["footer"])
    return "\n".join(lines)


@app.route("/bills/<int:bid>")
@login_required
def bill_view(bid):
    b = db.get_or_404(Bill, bid)
    bal = (db.session.query(balance_expr()).filter(Entry.customer_id == b.customer_id).scalar()) or 0
    wa = None
    if b.customer.phone:
        wa = "https://wa.me/91%s?text=%s" % (b.customer.phone, quote(_bill_text(b)))
    return render_template("bill_view.html", b=b, c=b.customer, balance=bal, wa=wa)


@app.route("/bills/<int:bid>/delete", methods=["POST"])
@login_required
def bill_delete(bid):
    b = db.get_or_404(Bill, bid)
    cid = b.customer_id
    b_pay = b.payment
    Entry.query.filter_by(bill_id=b.id).delete()
    db.session.delete(b)
    db.session.commit()
    flash("बिल रद्द केले आणि खात्यातील उधार नोंदही काढली." if b_pay != "cash" else "रोख बिल रद्द केले.", "success")
    return redirect(url_for("customer_detail", cid=cid))


@app.route("/bills")
@login_required
def bills():
    rows = (db.session.query(Bill, Customer).join(Customer, Bill.customer_id == Customer.id)
            .order_by(Bill.id.desc()).limit(100).all())
    return render_template("bills.html", rows=rows)


# --------------------------------------------------------------------------
# CSV: बाकी यादी, तारखेनुसार डाउनलोड, आणि अपलोड (restore)
# --------------------------------------------------------------------------
EXPORT_HEADERS = ["पान क्र.", "नाव", "मोबाईल", "पत्ता", "ग्राहक टीप",
                  "तारीख", "प्रकार", "रक्कम (₹)", "तपशील"]
KIND_LABEL = {"credit": "उधार", "payment": "जमा"}
IMPORT_MAX_ROWS = 20000
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(v):
    """Excel मध्ये '=...' सूत्र म्हणून चालू नये म्हणून आधी ' लावतो."""
    v = "" if v is None else str(v)
    return "'" + v if v.startswith(_FORMULA_START) else v


def csv_unsafe(v):
    """csv_safe उलट: आपणच लावलेला ' काढतो."""
    return v[1:] if len(v) > 1 and v[0] == "'" and v[1] in "=+-@\t\r" else v


def csv_response(rows, filename, headers=EXPORT_HEADERS):
    out = io.StringIO()
    out.write("﻿")  # Excel ला मराठी (UTF-8) ओळखण्यासाठी
    w = csv.writer(out)
    w.writerow(headers)
    w.writerows(rows)
    return Response(out.getvalue(), mimetype="text/csv; charset=utf-8", headers={
        "Content-Disposition": 'attachment; filename="%s"' % filename})


@app.route("/export/dues.csv")
@login_required
def export_dues():
    base, bal = customers_with_balance()
    rows = [[c.page_no or "", csv_safe(c.name), c.phone or "", csv_safe(c.address),
             inr(b, plain=True).replace(",", "")]
            for c, b in base.having(bal > 0).order_by(bal.desc()).all()]
    return csv_response(rows, "baki-yadi-%s.csv" % today_ist().isoformat(),
                        ["पान क्र.", "नाव", "मोबाईल", "पत्ता", "बाकी रक्कम (₹)"])


def _cust_cells(c):
    return [c.page_no or "", csv_safe(c.name), c.phone or "", csv_safe(c.address), csv_safe(c.note)]


@app.route("/export/entries.csv")
@login_required
def export_entries():
    raw_from, raw_to = request.args.get("from", "").strip(), request.args.get("to", "").strip()
    d_from, d_to = parse_date(raw_from), parse_date(raw_to)
    if (raw_from and not d_from) or (raw_to and not d_to):
        flash("तारीख चुकीची आहे. पुन्हा निवडा.", "error")
        return redirect(url_for("backup"))
    if d_from and d_to and d_from > d_to:
        flash("'पासून' तारीख 'पर्यंत' तारखेपेक्षा नंतरची असू शकत नाही.", "error")
        return redirect(url_for("backup"))
    q = (db.session.query(Customer, Entry).join(Entry, Entry.customer_id == Customer.id))
    if d_from:
        q = q.filter(Entry.entry_date >= d_from)
    if d_to:
        q = q.filter(Entry.entry_date <= d_to)
    rows = [_cust_cells(c) + [e.entry_date.isoformat(), KIND_LABEL[e.kind],
                              inr(e.amount_paise, plain=True).replace(",", ""), csv_safe(e.note)]
            for c, e in q.order_by(Entry.entry_date, Entry.id).all()]
    if not (d_from or d_to):  # पूर्ण बॅकअप: नोंदी नसलेले ग्राहकही
        lone = (Customer.query.outerjoin(Entry, Entry.customer_id == Customer.id)
                .filter(Entry.id.is_(None)).order_by(Customer.id).all())
        rows += [_cust_cells(c) + ["", "", "", ""] for c in lone]
        name = "udhari-sarva-%s.csv" % today_ist().isoformat()
    else:
        name = "udhari-%s_%s.csv" % (d_from or "suru", d_to or today_ist().isoformat())
    return csv_response(rows, name)


@app.route("/export/sample.csv")
@login_required
def export_sample():
    rows = [["12", "रमेश पाटील", "9876543210", "मेन रोड", "", "2026-04-02", "उधार", "1250.50", "साखर, तेल"],
            ["12", "रमेश पाटील", "9876543210", "मेन रोड", "", "2026-04-10", "जमा", "500", ""],
            ["13A", "सुनीता जाधव", "9123456780", "", "", "", "", "", ""]]
    return csv_response(rows, "udhari-sample.csv")


# ----- import helpers -----
class ImportFail(Exception):
    pass


def _norm_header(h):
    return re.sub(r"[\s._\-()₹/:]", "", (h or "").replace("﻿", "")).lower()


_ALIASES = {
    "page": ["पान क्र.", "पान क्रमांक", "पान", "पान नं", "page no", "page", "page number", "pageno"],
    "name": ["नाव", "ग्राहक", "ग्राहकाचे नाव", "name", "customer", "customer name"],
    "phone": ["मोबाईल", "मोबाइल", "मोबाईल नंबर", "मोबाईल नं", "mobile", "mobile no", "phone", "phone no"],
    "address": ["पत्ता", "address"],
    "cnote": ["ग्राहक टीप", "customer note", "cnote"],
    "date": ["तारीख", "दिनांक", "date"],
    "kind": ["प्रकार", "type", "kind"],
    "amount": ["रक्कम", "रक्कम (₹)", "amount", "rs"],
    "note": ["तपशील", "टीप", "note", "notes", "details", "remark", "remarks"],
}
_HEADER_MAP = {_norm_header(a): f for f, al in _ALIASES.items() for a in al}
_KINDS = {"उधार": "credit", "उधारी": "credit", "credit": "credit", "udhar": "credit",
          "udhari": "credit", "given": "credit", "debit": "credit",
          "जमा": "payment", "payment": "payment", "jama": "payment", "paid": "payment",
          "received": "payment", "pay": "payment"}
_DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%Y/%m/%d",
                 "%d/%m/%y", "%d-%m-%y", "%d.%m.%y", "%d-%b-%Y", "%d-%b-%y", "%d %b %Y")


def parse_date_flex(raw):
    s = (raw or "").translate(_DEVANAGARI).strip()
    s = re.sub(r"^(\d{4}-\d{2}-\d{2})[ T].*$", r"\1", s)
    for fmt in _DATE_FORMATS:
        try:
            d = datetime.strptime(s, fmt).date()
        except ValueError:
            continue
        return d if 2000 <= d.year <= 2100 else None
    return None


def parse_kind(raw):
    return _KINDS.get((raw or "").strip().lower())


def decode_csv_bytes(data):
    if not data.strip():
        raise ImportFail("फाइल रिकामी आहे.")
    try:
        if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            return data.decode("utf-16")
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportFail("फाइलचे encoding ओळखता आले नाही. Excel मध्ये 'Save As → CSV UTF-8' निवडून "
                         "पुन्हा सेव्ह करा आणि तीच फाइल अपलोड करा.")


def run_import(text):
    """CSV मधून ग्राहक + नोंदी घालतो. एका commit मध्ये; पुन्हा अपलोड केल्यास डुप्लिकेट होत नाहीत."""
    rep = {"new_customers": 0, "matched": 0, "filled": 0, "added": 0, "dup": 0,
           "rows": 0, "error_count": 0, "errors": []}

    def err(line, msg):
        rep["error_count"] += 1
        if len(rep["errors"]) < 50:
            rep["errors"].append((line, msg))

    first = text.split("\n", 1)[0]
    delim = max(",;\t", key=first.count)
    try:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delim)
        rows = []
        for r in reader:
            rows.append((reader.line_num, r))
            if len(rows) > IMPORT_MAX_ROWS + 1:
                raise ImportFail("फाइलमध्ये %d पेक्षा जास्त ओळी आहेत. दोन भागांत विभागून अपलोड करा."
                                 % IMPORT_MAX_ROWS)
    except csv.Error as exc:
        raise ImportFail("CSV वाचता आली नाही: %s" % exc)
    if not rows:
        raise ImportFail("फाइल रिकामी आहे.")

    colmap = {}
    for i, h in enumerate(rows[0][1]):
        f = _HEADER_MAP.get(_norm_header(h))
        if f and f not in colmap:
            colmap[f] = i
    if "page" not in colmap or "name" not in colmap:
        raise ImportFail("पहिल्या ओळीत 'पान क्र.' आणि 'नाव' हे स्तंभ (columns) असणे आवश्यक आहे. "
                         "नमुना फाइल डाउनलोड करून तसेच ठेवा.")

    def cell(row, f):
        i = colmap.get(f)
        return csv_unsafe(row[i].strip()) if i is not None and i < len(row) else ""

    custs = Customer.query.all()
    by_page = {c.page_no: c for c in custs if c.page_no}
    by_phone = {c.phone: c for c in custs if c.phone}
    by_id = {c.id: c for c in custs}
    existing = Counter()
    for cid, d, k, amt, note, n in (db.session.query(
            Entry.customer_id, Entry.entry_date, Entry.kind, Entry.amount_paise, Entry.note, func.count())
            .group_by(Entry.customer_id, Entry.entry_date, Entry.kind, Entry.amount_paise, Entry.note)):
        existing[(by_id[cid], d, k, amt, note or "")] += n
    seen = Counter()
    touched = set()
    new_objs = []

    for line, row in rows[1:]:
        if not any(x.strip() for x in row):
            continue
        rep["rows"] += 1
        page = parse_page_no(cell(row, "page"))
        if not page:
            err(line, "पान क्र. रिकामा किंवा चुकीचा (अंक/इंग्रजी अक्षरे, कमाल १०)")
            continue
        phone_raw = cell(row, "phone")
        phone = parse_phone(phone_raw) if phone_raw else None
        if phone_raw and not phone:
            err(line, "मोबाईल १० अंकी असावा")
            continue
        entry = None
        d_raw, k_raw, a_raw = cell(row, "date"), cell(row, "kind"), cell(row, "amount")
        if d_raw or k_raw or a_raw:
            d, kind, amt = parse_date_flex(d_raw), parse_kind(k_raw), parse_amount(a_raw)
            note = cell(row, "note")
            if not d:
                err(line, "तारीख चुकीची ('%s')" % d_raw[:20])
            elif not kind:
                err(line, "प्रकार 'उधार' किंवा 'जमा' असावा ('%s')" % k_raw[:20])
            elif amt is None:
                err(line, "रक्कम चुकीची ('%s')" % a_raw[:20])
            elif len(note) > 200:
                err(line, "तपशील २०० अक्षरांपेक्षा मोठा आहे")
            else:
                entry = (d, kind, amt, note)
            if entry is None:
                continue

        c_page = by_page.get(page)
        c_ph = by_phone.get(phone) if phone else None
        cust = None
        if c_page and c_ph and c_page is not c_ph:
            err(line, "पान %s आणि मोबाईल %s वेगवेगळ्या ग्राहकांचे आहेत" % (page, phone))
            continue
        if c_page:
            cust = c_page
            if phone and not cust.phone:
                cust.phone = phone
                by_phone[phone] = cust
                rep["filled"] += 1
        elif c_ph:
            if c_ph.page_no:
                err(line, "हा मोबाईल आधीच पान %s च्या ग्राहकाकडे आहे" % c_ph.page_no)
                continue
            cust = c_ph
            cust.page_no = page
            by_page[page] = cust
            rep["filled"] += 1
        else:
            name = re.sub(r"\s+", " ", cell(row, "name"))
            address, cnote = cell(row, "address"), cell(row, "cnote")
            if not name or len(name) > 100:
                err(line, "नवीन ग्राहकाचे नाव आवश्यक (कमाल १०० अक्षरे)")
                continue
            if not phone:
                err(line, "नवीन ग्राहकासाठी १० अंकी मोबाईल आवश्यक")
                continue
            if len(address) > 200 or len(cnote) > 200:
                err(line, "पत्ता/टीप २०० अक्षरांपेक्षा मोठी आहे")
                continue
            cust = Customer(name=name, page_no=page, phone=phone,
                            address=address or None, note=cnote or None)
            db.session.add(cust)
            new_objs.append(cust)
            by_page[page] = by_phone[phone] = cust
            rep["new_customers"] += 1
        if cust.id is not None:
            touched.add(cust)
        if entry:
            d, kind, amt, note = entry
            key = (cust, d, kind, amt, note)
            seen[key] += 1
            if seen[key] > existing[key]:
                db.session.add(Entry(customer=cust, entry_date=d, kind=kind,
                                     amount_paise=amt, note=note or None))
                rep["added"] += 1
            else:
                rep["dup"] += 1
    rep["matched"] = len(touched)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise ImportFail("डेटाबेसमध्ये साठवताना अडचण आली. काहीही बदलले नाही – थोड्या वेळाने पुन्हा प्रयत्न करा.")
    return rep


def _backup_context(**extra):
    today = today_ist()
    m_start = today.replace(day=1)
    prev_end = m_start - timedelta(days=1)
    fy_year = today.year if today.month >= 4 else today.year - 1
    ctx = {
        "n_customers": db.session.query(func.count(Customer.id)).scalar(),
        "n_entries": db.session.query(func.count(Entry.id)).scalar(),
        "n_nopage": db.session.query(func.count(Customer.id)).filter(Customer.page_no.is_(None)).scalar(),
        "today_iso": today.isoformat(),
        "ranges": {"today": [today.isoformat()] * 2,
                   "month": [m_start.isoformat(), today.isoformat()],
                   "prev": [prev_end.replace(day=1).isoformat(), prev_end.isoformat()],
                   "fy": [datetime(fy_year, 4, 1).date().isoformat(), today.isoformat()],
                   "all": ["", ""]},
    }
    ctx.update(extra)
    return ctx


@app.route("/backup")
@login_required
def backup():
    return render_template("backup.html", **_backup_context())


@app.route("/import", methods=["POST"])
@login_required
def import_csv():
    f = request.files.get("file")
    data = f.read() if f else b""
    try:
        report = run_import(decode_csv_bytes(data))
    except ImportFail as exc:
        flash(str(exc), "error")
        return redirect(url_for("backup"))
    return render_template("backup.html", **_backup_context(report=report))


@app.errorhandler(RequestEntityTooLarge)
def too_large(_e):
    flash("फाइल खूप मोठी आहे (कमाल ५ MB). दोन भागांत विभागून अपलोड करा.", "error")
    return redirect(url_for("backup"))


# --------------------------------------------------------------------------
# PWA + health
# --------------------------------------------------------------------------
@app.route("/manifest.webmanifest")
def manifest():
    data = {
        "name": "%s – उधारी खाते" % get_shop()["name"],
        "short_name": "उधारी खाते",
        "description": "किराणा दुकानासाठी ग्राहक उधारी व्यवस्थापन",
        "lang": "mr",
        "dir": "ltr",
        "start_url": "/?source=pwa",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#faf8f2",
        "theme_color": "#0d3b2c",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/static/icons/maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "नवीन ग्राहक", "url": "/customers/new",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
            {"name": "नवीन बिल", "url": "/bill/new",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
            {"name": "ग्राहक यादी", "url": "/customers",
             "icons": [{"src": "/static/icons/icon-192.png", "sizes": "192x192"}]},
        ],
    }
    resp = jsonify(data)
    resp.mimetype = "application/manifest+json"
    return resp


@app.route("/sw.js")
def service_worker():
    with open(os.path.join(BASE_DIR, "static", "js", "sw.js"), encoding="utf-8") as fh:
        body = fh.read().replace("__ASSET_V__", ASSET_VERSION)
    resp = Response(body, mimetype="application/javascript")
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


@app.route("/offline")
def offline():
    return render_template("offline.html")


@app.route("/healthz")
def healthz():
    try:
        if not ensure_db():
            return jsonify(status="db-error"), 503
        db.session.execute(db.text("SELECT 1"))
        return jsonify(status="ok")
    except Exception:
        db.session.rollback()
        return jsonify(status="db-error"), 503


# --------------------------------------------------------------------------
# Startup: tables + पहिला admin
# --------------------------------------------------------------------------
def init_db():
    db.create_all()
    # जुन्या DB साठी (टेबल आधीच होते): नवीन कॉलम 'page_no' आपोआप जोडा
    try:
        cols = {col["name"] for col in inspect(db.engine).get_columns("customers")}
        if "page_no" not in cols:
            db.session.execute(db.text("ALTER TABLE customers ADD COLUMN page_no VARCHAR(12)"))
            db.session.commit()
            print("✅ customers.page_no कॉलम जोडला", flush=True)
    except Exception as exc:
        db.session.rollback()
        print("⚠️ page_no कॉलम जोडता आला नाही:", exc, flush=True)
    for tbl, col in (("products", "unit"), ("bill_items", "unit")):
        try:
            cols = {c_["name"] for c_ in inspect(db.engine).get_columns(tbl)}
            if col not in cols:
                db.session.execute(db.text("ALTER TABLE %s ADD COLUMN %s VARCHAR(20)" % (tbl, col)))
                db.session.commit()
                print("✅ %s.%s कॉलम जोडला" % (tbl, col), flush=True)
        except Exception as exc:
            db.session.rollback()
            print("⚠️ %s.%s कॉलम जोडता आला नाही: %s" % (tbl, col, exc), flush=True)
    try:
        bcols = {col["name"] for col in inspect(db.engine).get_columns("bills")}
        if "payment" not in bcols:
            db.session.execute(db.text("ALTER TABLE bills ADD COLUMN payment VARCHAR(10) NOT NULL DEFAULT 'credit'"))
            db.session.commit()
            print("✅ bills.payment कॉलम जोडला", flush=True)
    except Exception as exc:
        db.session.rollback()
        print("⚠️ bills.payment स्थलांतर:", exc, flush=True)
    try:
        ecols = {col["name"] for col in inspect(db.engine).get_columns("entries")}
        if "bill_id" not in ecols:
            db.session.execute(db.text("ALTER TABLE entries ADD COLUMN bill_id INTEGER"))
            db.session.commit()
            print("✅ entries.bill_id कॉलम जोडला", flush=True)
    except Exception as exc:
        db.session.rollback()
        print("⚠️ bill_id कॉलम जोडता आला नाही:", exc, flush=True)
    # जुन्या DB साठी unique index (नवीन DB मध्ये ते आधीच तयार झालेले असतात)
    for idx, col in (("uq_customers_phone", "phone"), ("uq_customers_page_no", "page_no")):
        try:
            db.session.execute(db.text(
                "CREATE UNIQUE INDEX IF NOT EXISTS %s ON customers (%s)" % (idx, col)))
            db.session.commit()
        except Exception as exc:  # आधीच डुप्लिकेट असतील तर
            db.session.rollback()
            print("⚠️ %s unique index तयार झाला नाही (डुप्लिकेट आहेत?): %s" % (col, exc), flush=True)
    if User.query.count() == 0:
        username = os.environ.get("ADMIN_USERNAME", "admin")
        password = os.environ.get("ADMIN_PASSWORD")
        if not password:
            password = secrets.token_urlsafe(9) if IS_PROD else "admin123"
            print("=" * 60, flush=True)
            print("ADMIN_PASSWORD सेट नाही. तात्पुरता लॉगिन -> %s / %s" % (username, password), flush=True)
            print("लॉगिन केल्यावर लगेच 'पासवर्ड बदला' वापरा.", flush=True)
            print("=" * 60, flush=True)
        db.session.add(User(username=username, password_hash=generate_password_hash(password)))
        db.session.commit()


_DB_READY = False
_DB_LAST_TRY = 0.0
_DB_LOCK = threading.Lock()


def ensure_db():
    """DB तयार असल्याची खात्री करतो. DB बंद असेल तर अ‍ॅप crash होत नाही; दर ~५ सेकंदांनी पुन्हा प्रयत्न."""
    global _DB_READY, _DB_LAST_TRY
    if _DB_READY:
        return True
    with _DB_LOCK:
        if _DB_READY:
            return True
        if time.time() - _DB_LAST_TRY < 5:
            return False
        _DB_LAST_TRY = time.time()
        try:
            with app.app_context():
                init_db()
            _DB_READY = True
            print("✅ डेटाबेस तयार", flush=True)
        except Exception as exc:
            print("⚠️ डेटाबेसशी संपर्क होत नाही:", str(exc).strip().splitlines()[0][:200] if str(exc).strip() else exc,
                  flush=True)
            return False
    return True


@app.before_request
def db_gate():
    if request.endpoint in (None, "static", "manifest", "service_worker", "offline", "healthz"):
        return None
    if not ensure_db():
        return render_template("db_down.html"), 503
    return None


@app.errorhandler(OperationalError)
@app.errorhandler(InterfaceError)
def db_connection_lost(_exc):
    """चालू असताना DB तुटला (किंवा बदलला) तर: सुरक्षित पान दाखवा आणि पुढच्या request ला पुन्हा init करा."""
    global _DB_READY
    db.session.rollback()
    _DB_READY = False
    return render_template("db_down.html"), 503


ensure_db()  # सुरुवातीला प्रयत्न; अपयश आले तरी अ‍ॅप सुरू राहतो

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)), debug=not IS_PROD)
