"""
Courier Franchise Inventory & Payment Management System
---------------------------------------------------------
Run with:  python app.py
Default admin login is created automatically on first run:
    email:    admin@example.com
    password: admin123
(Change this immediately after first login.)
"""
import csv
import io
import os
from datetime import date, datetime, timedelta
from calendar import monthrange

from flask import (
    Flask, render_template, request, redirect, url_for, flash, send_file, abort
)
from flask_login import (
    LoginManager, login_user, logout_user, login_required, current_user
)

from models import (
    db, User, Store, Customer, Booking, Payment, Invoice, Expense, AuditLog,
    ROLES, CUSTOMER_TYPES, PAYMENT_STATUSES, PAYMENT_METHODS, GST_RATE
)
from utils import (
    roles_required, store_scoped_query, effective_store_id,
    generate_tracking_id, generate_invoice_number, log_action, render_invoice_pdf
)

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
os.makedirs(INSTANCE_DIR, exist_ok=True)

app = Flask(__name__)
app.config["SECRET_KEY"] = "change-this-secret-key-in-production"
app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{os.path.join(INSTANCE_DIR, 'courier.db')}"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)

login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message = "Please log in to continue."


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ---------------------------------------------------------------------------
# Bootstrap: create tables + default admin + demo store on first run
# ---------------------------------------------------------------------------
def bootstrap_database():
    db.create_all()
    if not Store.query.first():
        store = Store(store_name="Main Franchise Store", address="Delhi, India",
                       phone="9999999999", gstin="07AAAAA0000A1Z5", owner="Franchise Owner")
        db.session.add(store)
        db.session.commit()
    if not User.query.filter_by(email="admin@example.com").first():
        store = Store.query.first()
        admin = User(name="Administrator", email="admin@example.com",
                     role="admin", store_id=store.id, status="active")
        admin.set_password("admin123")
        db.session.add(admin)
        db.session.commit()


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = User.query.filter_by(email=email).first()
        if user and user.status == "active" and user.check_password(password):
            login_user(user)
            log_action(f"User {user.name} logged in.")
            db.session.commit()
            return redirect(url_for("dashboard"))
        flash("Invalid credentials or inactive account.", "danger")
    return render_template("login.html")


@app.route("/logout")
@login_required
def logout():
    log_action(f"User {current_user.name} logged out.")
    db.session.commit()
    logout_user()
    return redirect(url_for("login"))


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
@app.route("/")
@login_required
def dashboard():
    sid = effective_store_id(request.args.get("store_id"))
    today = date.today()
    month_start = today.replace(day=1)

    bookings_today = Booking.query.filter_by(store_id=sid, booking_date=today) \
        if sid else Booking.query.filter(Booking.booking_date == today)
    bookings_today = bookings_today.all() if sid else Booking.query.filter(
        Booking.booking_date == today).all()

    bookings_month = Booking.query.filter(
        Booking.store_id == sid, Booking.booking_date >= month_start
    ).all() if sid else []

    payments_today = Payment.query.filter_by(store_id=sid, payment_date=today).all() if sid else []
    expenses_month = Expense.query.filter(
        Expense.store_id == sid, Expense.date >= month_start
    ).all() if sid else []

    today_summary = {
        "total_bookings": len(bookings_today),
        "booking_amount": round(sum(b.total_amount for b in bookings_today), 2),
        "paid_amount": round(sum(b.total_amount for b in bookings_today if b.payment_status == "paid"), 2),
        "credit_amount": round(sum(b.total_amount for b in bookings_today if b.payment_status == "credit"), 2),
        "collection": round(sum(p.amount for p in payments_today), 2),
    }
    collection_breakdown = {}
    for p in payments_today:
        collection_breakdown[p.payment_method] = collection_breakdown.get(p.payment_method, 0) + p.amount

    month_summary = {
        "total_bookings": len(bookings_month),
        "revenue": round(sum(b.total_amount for b in bookings_month), 2),
        "gst": round(sum(b.gst_amount for b in bookings_month), 2),
        "expenses": round(sum(e.amount for e in expenses_month), 2),
    }
    month_summary["net_amount"] = round(month_summary["revenue"] - month_summary["expenses"], 2)

    outstanding_customers = store_scoped_query(Customer.query, Customer.store_id).all()
    outstanding_customers = sorted(
        [c for c in outstanding_customers if c.outstanding_balance > 0],
        key=lambda c: -c.outstanding_balance
    )[:8]

    stores = Store.query.all() if current_user.is_admin else []

    return render_template(
        "dashboard.html", today_summary=today_summary, month_summary=month_summary,
        collection_breakdown=collection_breakdown, outstanding_customers=outstanding_customers,
        stores=stores, sid=sid
    )


# ---------------------------------------------------------------------------
# Customers
# ---------------------------------------------------------------------------
@app.route("/customers")
@login_required
def customers_list():
    q = request.args.get("q", "").strip()
    query = store_scoped_query(Customer.query, Customer.store_id)
    if q:
        like = f"%{q}%"
        query = query.filter(db.or_(Customer.name.ilike(like), Customer.company_name.ilike(like),
                                     Customer.phone.ilike(like)))
    customers = query.order_by(Customer.name).all()
    return render_template("customers_list.html", customers=customers, q=q)


@app.route("/customers/add", methods=["GET", "POST"])
@login_required
def customer_add():
    if request.method == "POST":
        c = Customer(
            store_id=current_user.store_id,
            name=request.form["name"].strip(),
            company_name=request.form.get("company_name", "").strip(),
            phone=request.form.get("phone", "").strip(),
            email=request.form.get("email", "").strip(),
            address=request.form.get("address", "").strip(),
            gstin=request.form.get("gstin", "").strip(),
            customer_type=request.form.get("customer_type", "walkin"),
            credit_limit=float(request.form.get("credit_limit") or 0),
            opening_balance=float(request.form.get("opening_balance") or 0),
        )
        db.session.add(c)
        log_action(f"Customer '{c.name}' created.")
        db.session.commit()
        flash("Customer added.", "success")
        return redirect(url_for("customers_list"))
    return render_template("customer_form.html", customer=None, customer_types=CUSTOMER_TYPES)


@app.route("/customers/<int:customer_id>")
@login_required
def customer_detail(customer_id):
    c = Customer.query.get_or_404(customer_id)
    if not current_user.is_admin and c.store_id != current_user.store_id:
        abort(403)
    bookings = Booking.query.filter_by(customer_id=c.id).order_by(Booking.booking_date.desc()).all()
    payments = Payment.query.filter_by(customer_id=c.id).order_by(Payment.payment_date.desc()).all()
    invoices = Invoice.query.filter_by(customer_id=c.id).order_by(Invoice.invoice_date.desc()).all()
    return render_template("customer_detail.html", customer=c, bookings=bookings,
                            payments=payments, invoices=invoices)


# ---------------------------------------------------------------------------
# Bookings
# ---------------------------------------------------------------------------
@app.route("/bookings")
@login_required
def bookings_list():
    query = store_scoped_query(Booking.query, Booking.store_id)
    status = request.args.get("status")
    if status:
        query = query.filter_by(payment_status=status)
    bookings = query.order_by(Booking.booking_date.desc(), Booking.id.desc()).limit(300).all()
    return render_template("bookings_list.html", bookings=bookings, status=status,
                            statuses=PAYMENT_STATUSES)


@app.route("/bookings/add", methods=["GET", "POST"])
@login_required
def booking_add():
    customers = store_scoped_query(Customer.query, Customer.store_id).order_by(Customer.name).all()
    if request.method == "POST":
        customer = Customer.query.get_or_404(int(request.form["customer_id"]))
        payment_type = request.form.get("payment_type", "immediate")  # immediate/credit

        b = Booking(
            store_id=current_user.store_id,
            customer_id=customer.id,
            tracking_id=generate_tracking_id(),
            booking_date=date.today(),
            sender_name=request.form.get("sender_name", "").strip(),
            receiver_name=request.form.get("receiver_name", "").strip(),
            receiver_mobile=request.form.get("receiver_mobile", "").strip(),
            pickup_address=request.form.get("pickup_address", "").strip(),
            delivery_address=request.form.get("delivery_address", "").strip(),
            parcel_type=request.form.get("parcel_type", "").strip(),
            weight=float(request.form.get("weight") or 0),
            courier_service=request.form.get("courier_service", "").strip(),
            delivery_type=request.form.get("delivery_type", "standard"),
            courier_charge=float(request.form.get("courier_charge") or 0),
            created_by=current_user.id,
        )
        b.compute_amounts()

        if payment_type == "credit" and customer.customer_type == "credit":
            b.payment_status = "credit"
        else:
            b.payment_status = "paid"
            b.payment_method = request.form.get("payment_method", "cash")

        db.session.add(b)
        db.session.flush()  # get b.id

        if b.payment_status == "paid":
            payment = Payment(
                store_id=b.store_id, customer_id=customer.id, booking_id=b.id,
                amount=b.total_amount, payment_method=b.payment_method,
                payment_date=date.today(), received_by=current_user.id
            )
            db.session.add(payment)

        log_action(f"Booking {b.tracking_id} created for {customer.name} (₹{b.total_amount}).")
        db.session.commit()
        flash(f"Booking created. Tracking ID: {b.tracking_id}", "success")
        return redirect(url_for("bookings_list"))

    return render_template("booking_form.html", customers=customers, gst_rate=GST_RATE)


@app.route("/bookings/<int:booking_id>")
@login_required
def booking_detail(booking_id):
    b = Booking.query.get_or_404(booking_id)
    if not current_user.is_admin and b.store_id != current_user.store_id:
        abort(403)
    return render_template("booking_detail.html", b=b)


@app.route("/track", methods=["GET"])
@login_required
def track_search():
    tracking_id = request.args.get("tracking_id", "").strip()
    booking = None
    if tracking_id:
        booking = Booking.query.filter_by(tracking_id=tracking_id).first()
        if booking and not current_user.is_admin and booking.store_id != current_user.store_id:
            booking = None
    return render_template("track_search.html", booking=booking, tracking_id=tracking_id)


# ---------------------------------------------------------------------------
# Payments
# ---------------------------------------------------------------------------
@app.route("/payments")
@login_required
def payments_list():
    query = store_scoped_query(Payment.query, Payment.store_id)
    payments = query.order_by(Payment.payment_date.desc(), Payment.id.desc()).limit(300).all()
    return render_template("payments_list.html", payments=payments)


@app.route("/payments/add", methods=["GET", "POST"])
@login_required
def payment_add():
    customers = store_scoped_query(Customer.query, Customer.store_id).order_by(Customer.name).all()
    if request.method == "POST":
        customer = Customer.query.get_or_404(int(request.form["customer_id"]))
        invoice_id = request.form.get("invoice_id") or None
        amount = float(request.form.get("amount") or 0)

        payment = Payment(
            store_id=current_user.store_id, customer_id=customer.id,
            invoice_id=int(invoice_id) if invoice_id else None,
            amount=amount,
            payment_method=request.form.get("payment_method", "cash"),
            payment_date=date.today(),
            reference_number=request.form.get("reference_number", "").strip(),
            received_by=current_user.id,
        )
        db.session.add(payment)

        if invoice_id:
            invoice = Invoice.query.get(int(invoice_id))
            db.session.flush()
            invoice.recalc_outstanding()

        log_action(f"Payment of ₹{amount} received from {customer.name}.")
        db.session.commit()
        flash("Payment recorded.", "success")
        return redirect(url_for("payments_list"))

    # open invoices for quick selection
    open_invoices = store_scoped_query(Invoice.query, Invoice.store_id) \
        .filter(Invoice.outstanding_amount > 0).all()
    return render_template("payment_form.html", customers=customers, open_invoices=open_invoices)


# ---------------------------------------------------------------------------
# Invoices (GST billing for credit customers)
# ---------------------------------------------------------------------------
@app.route("/invoices")
@login_required
def invoices_list():
    query = store_scoped_query(Invoice.query, Invoice.store_id)
    invoices = query.order_by(Invoice.invoice_date.desc()).all()
    return render_template("invoices_list.html", invoices=invoices)


@app.route("/invoices/generate", methods=["GET", "POST"])
@login_required
@roles_required("admin", "manager")
def invoice_generate():
    credit_customers = store_scoped_query(Customer.query, Customer.store_id) \
        .filter_by(customer_type="credit").order_by(Customer.name).all()

    if request.method == "POST":
        customer = Customer.query.get_or_404(int(request.form["customer_id"]))
        period_start = datetime.strptime(request.form["period_start"], "%Y-%m-%d").date()
        period_end = datetime.strptime(request.form["period_end"], "%Y-%m-%d").date()

        unbilled = Booking.query.filter(
            Booking.customer_id == customer.id,
            Booking.payment_status == "credit",
            Booking.invoice_id.is_(None),
            Booking.booking_date >= period_start,
            Booking.booking_date <= period_end,
        ).all()

        if not unbilled:
            flash("No unbilled credit bookings found for that period.", "warning")
            return redirect(url_for("invoice_generate"))

        taxable = round(sum(b.courier_charge for b in unbilled), 2)
        total_gst = round(sum(b.gst_amount for b in unbilled), 2)
        cgst = round(total_gst / 2, 2)
        sgst = round(total_gst - cgst, 2)
        total_amount = round(taxable + total_gst, 2)

        previous_outstanding = customer.opening_balance + sum(
            inv.outstanding_amount for inv in customer.invoices
        )

        invoice = Invoice(
            store_id=customer.store_id, customer_id=customer.id,
            invoice_number=generate_invoice_number(customer.store_id),
            invoice_date=date.today(), period_start=period_start, period_end=period_end,
            taxable_amount=taxable, cgst=cgst, sgst=sgst, igst=0,
            total_amount=total_amount, previous_outstanding=round(previous_outstanding, 2),
            paid_amount=0,
        )
        invoice.outstanding_amount = round(invoice.previous_outstanding + total_amount, 2)
        db.session.add(invoice)
        db.session.flush()

        for b in unbilled:
            b.invoice_id = invoice.id

        log_action(f"Invoice {invoice.invoice_number} generated for {customer.name} "
                    f"(₹{total_amount}).")
        db.session.commit()
        flash(f"Invoice {invoice.invoice_number} generated.", "success")
        return redirect(url_for("invoice_detail", invoice_id=invoice.id))

    return render_template("invoice_generate.html", customers=credit_customers)


@app.route("/invoices/<int:invoice_id>")
@login_required
def invoice_detail(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)
    if not current_user.is_admin and invoice.store_id != current_user.store_id:
        abort(403)
    return render_template("invoice_detail.html", invoice=invoice, customer=invoice.customer,
                            store=Store.query.get(invoice.store_id), bookings=invoice.bookings)


@app.route("/invoices/<int:invoice_id>/pdf")
@login_required
def invoice_pdf(invoice_id):
    invoice = Invoice.query.get_or_404(invoice_id)
    if not current_user.is_admin and invoice.store_id != current_user.store_id:
        abort(403)
    store = Store.query.get(invoice.store_id)
    buf = render_invoice_pdf(invoice, invoice.customer, store, invoice.bookings)
    return send_file(buf, mimetype="application/pdf", as_attachment=True,
                      download_name=f"{invoice.invoice_number}.pdf")


# ---------------------------------------------------------------------------
# Expenses
# ---------------------------------------------------------------------------
@app.route("/expenses")
@login_required
def expenses_list():
    query = store_scoped_query(Expense.query, Expense.store_id)
    expenses = query.order_by(Expense.date.desc()).limit(300).all()
    return render_template("expenses_list.html", expenses=expenses)


@app.route("/expenses/add", methods=["GET", "POST"])
@login_required
@roles_required("admin", "manager")
def expense_add():
    if request.method == "POST":
        e = Expense(
            store_id=current_user.store_id,
            category=request.form["category"].strip(),
            description=request.form.get("description", "").strip(),
            amount=float(request.form.get("amount") or 0),
            date=datetime.strptime(request.form["date"], "%Y-%m-%d").date()
            if request.form.get("date") else date.today(),
            payment_method=request.form.get("payment_method", "cash"),
            created_by=current_user.id,
        )
        db.session.add(e)
        log_action(f"Expense recorded: {e.category} ₹{e.amount}.")
        db.session.commit()
        flash("Expense recorded.", "success")
        return redirect(url_for("expenses_list"))
    return render_template("expense_form.html")


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------
@app.route("/reports")
@login_required
def reports_home():
    return render_template("reports_home.html")


def _date_range_from_request():
    start = request.args.get("start")
    end = request.args.get("end")
    today = date.today()
    if not start:
        start_d = today.replace(day=1)
    else:
        start_d = datetime.strptime(start, "%Y-%m-%d").date()
    if not end:
        end_d = today
    else:
        end_d = datetime.strptime(end, "%Y-%m-%d").date()
    return start_d, end_d


@app.route("/reports/daily")
@login_required
def report_daily():
    day = request.args.get("date")
    day = datetime.strptime(day, "%Y-%m-%d").date() if day else date.today()
    bookings = store_scoped_query(Booking.query, Booking.store_id).filter_by(booking_date=day).all()
    payments = store_scoped_query(Payment.query, Payment.store_id).filter_by(payment_date=day).all()

    if request.args.get("export") == "csv":
        return _csv_response(
            f"daily_report_{day}.csv",
            ["Tracking ID", "Customer", "Charge", "GST", "Total", "Status"],
            [[b.tracking_id, b.customer.name, b.courier_charge, b.gst_amount,
              b.total_amount, b.payment_status] for b in bookings]
        )

    summary = {
        "total_bookings": len(bookings),
        "total_amount": round(sum(b.total_amount for b in bookings), 2),
        "total_collection": round(sum(p.amount for p in payments), 2),
        "outstanding": round(sum(b.total_amount for b in bookings if b.payment_status == "credit"), 2),
    }
    return render_template("report_daily.html", day=day, bookings=bookings, summary=summary)


@app.route("/reports/monthly")
@login_required
def report_monthly():
    month_str = request.args.get("month")  # YYYY-MM
    if month_str:
        year, month = map(int, month_str.split("-"))
    else:
        today = date.today()
        year, month = today.year, today.month
    start_d = date(year, month, 1)
    end_d = date(year, month, monthrange(year, month)[1])

    bookings = store_scoped_query(Booking.query, Booking.store_id).filter(
        Booking.booking_date >= start_d, Booking.booking_date <= end_d).all()
    payments = store_scoped_query(Payment.query, Payment.store_id).filter(
        Payment.payment_date >= start_d, Payment.payment_date <= end_d).all()
    expenses = store_scoped_query(Expense.query, Expense.store_id).filter(
        Expense.date >= start_d, Expense.date <= end_d).all()

    if request.args.get("export") == "csv":
        return _csv_response(
            f"monthly_report_{year}-{month:02d}.csv",
            ["Tracking ID", "Customer", "Date", "Charge", "GST", "Total", "Status"],
            [[b.tracking_id, b.customer.name, b.booking_date, b.courier_charge,
              b.gst_amount, b.total_amount, b.payment_status] for b in bookings]
        )

    summary = {
        "total_bookings": len(bookings),
        "revenue": round(sum(b.total_amount for b in bookings), 2),
        "gst": round(sum(b.gst_amount for b in bookings), 2),
        "payments": round(sum(p.amount for p in payments), 2),
        "outstanding": round(sum(b.total_amount for b in bookings if b.payment_status == "credit"), 2),
        "expenses": round(sum(e.amount for e in expenses), 2),
    }
    summary["net"] = round(summary["revenue"] - summary["expenses"], 2)
    return render_template("report_monthly.html", start_d=start_d, end_d=end_d, summary=summary,
                            month_str=f"{year}-{month:02d}")


@app.route("/reports/customer")
@login_required
def report_customer():
    customers = store_scoped_query(Customer.query, Customer.store_id).order_by(Customer.name).all()
    rows = []
    for c in customers:
        total_billed = round(sum(b.total_amount for b in c.bookings), 2)
        total_paid = round(sum(p.amount for p in c.payments), 2)
        rows.append({
            "customer": c, "bookings": len(c.bookings), "total_billed": total_billed,
            "total_paid": total_paid, "outstanding": c.outstanding_balance,
        })
    if request.args.get("export") == "csv":
        return _csv_response(
            "customer_report.csv",
            ["Customer", "Bookings", "Total Billed", "Total Paid", "Outstanding"],
            [[r["customer"].name, r["bookings"], r["total_billed"], r["total_paid"],
              r["outstanding"]] for r in rows]
        )
    return render_template("report_customer.html", rows=rows)


@app.route("/reports/gst")
@login_required
def report_gst():
    start_d, end_d = _date_range_from_request()
    bookings = store_scoped_query(Booking.query, Booking.store_id).filter(
        Booking.booking_date >= start_d, Booking.booking_date <= end_d).all()
    taxable = round(sum(b.courier_charge for b in bookings), 2)
    total_gst = round(sum(b.gst_amount for b in bookings), 2)
    cgst = round(total_gst / 2, 2)
    sgst = round(total_gst - cgst, 2)

    if request.args.get("export") == "csv":
        return _csv_response(
            f"gst_report_{start_d}_{end_d}.csv",
            ["Tracking ID", "Date", "Taxable", "CGST", "SGST", "Total GST"],
            [[b.tracking_id, b.booking_date, b.courier_charge, round(b.gst_amount / 2, 2),
              round(b.gst_amount / 2, 2), b.gst_amount] for b in bookings]
        )
    return render_template("report_gst.html", start_d=start_d, end_d=end_d,
                            taxable=taxable, cgst=cgst, sgst=sgst, total_gst=total_gst)


def _csv_response(filename, header, rows):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(header)
    writer.writerows(rows)
    mem = io.BytesIO(buf.getvalue().encode("utf-8"))
    return send_file(mem, mimetype="text/csv", as_attachment=True, download_name=filename)


# ---------------------------------------------------------------------------
# Admin: Users & Stores
# ---------------------------------------------------------------------------
@app.route("/users")
@login_required
@roles_required("admin")
def users_list():
    users = User.query.order_by(User.name).all()
    return render_template("users_list.html", users=users)


@app.route("/users/add", methods=["GET", "POST"])
@login_required
@roles_required("admin")
def user_add():
    stores = Store.query.all()
    if request.method == "POST":
        u = User(
            name=request.form["name"].strip(),
            email=request.form["email"].strip().lower(),
            role=request.form.get("role", "staff"),
            store_id=int(request.form["store_id"]),
            status="active",
        )
        u.set_password(request.form["password"])
        db.session.add(u)
        log_action(f"User '{u.name}' created with role '{u.role}'.")
        db.session.commit()
        flash("User created.", "success")
        return redirect(url_for("users_list"))
    return render_template("user_form.html", stores=stores, roles=ROLES)


@app.route("/users/<int:user_id>/toggle")
@login_required
@roles_required("admin")
def user_toggle(user_id):
    u = User.query.get_or_404(user_id)
    u.status = "disabled" if u.status == "active" else "active"
    log_action(f"User '{u.name}' status changed to {u.status}.")
    db.session.commit()
    flash(f"User {u.name} is now {u.status}.", "info")
    return redirect(url_for("users_list"))


@app.route("/stores")
@login_required
@roles_required("admin")
def stores_list():
    stores = Store.query.all()
    return render_template("stores_list.html", stores=stores)


@app.route("/stores/add", methods=["GET", "POST"])
@login_required
@roles_required("admin")
def store_add():
    if request.method == "POST":
        s = Store(
            store_name=request.form["store_name"].strip(),
            address=request.form.get("address", "").strip(),
            phone=request.form.get("phone", "").strip(),
            gstin=request.form.get("gstin", "").strip(),
            owner=request.form.get("owner", "").strip(),
        )
        db.session.add(s)
        log_action(f"Store '{s.store_name}' created.")
        db.session.commit()
        flash("Store added.", "success")
        return redirect(url_for("stores_list"))
    return render_template("store_form.html")


@app.route("/audit-log")
@login_required
@roles_required("admin")
def audit_log():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(500).all()
    return render_template("audit_log.html", logs=logs)


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
@app.errorhandler(403)
def forbidden(e):
    return render_template("error.html", code=403, message="You don't have access to this page."), 403


@app.errorhandler(404)
def not_found(e):
    return render_template("error.html", code=404, message="Page not found."), 404


if __name__ == "__main__":
    with app.app_context():
        bootstrap_database()
    app.run(debug=True, host="0.0.0.0", port=5000)
