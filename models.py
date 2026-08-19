"""
Database models for the Courier Franchise Inventory & Payment Management System.
"""
from datetime import datetime, date
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash

db = SQLAlchemy()

GST_RATE = 0.18          # 18% total GST (9% CGST + 9% SGST) - configurable per store later
ROLES = ["admin", "manager", "staff"]
CUSTOMER_TYPES = ["walkin", "credit"]
PAYMENT_STATUSES = ["paid", "partial", "unpaid", "credit", "refunded"]
PAYMENT_METHODS = ["cash", "upi", "bank_transfer", "card", "other"]


class Store(db.Model):
    __tablename__ = "stores"
    id = db.Column(db.Integer, primary_key=True)
    store_name = db.Column(db.String(150), nullable=False)
    address = db.Column(db.String(300))
    phone = db.Column(db.String(20))
    gstin = db.Column(db.String(20))
    owner = db.Column(db.String(150))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    users = db.relationship("User", backref="store", lazy=True)
    customers = db.relationship("Customer", backref="store", lazy=True)
    bookings = db.relationship("Booking", backref="store", lazy=True)


class User(UserMixin, db.Model):
    __tablename__ = "users"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(150), nullable=False)
    email = db.Column(db.String(150), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="staff")  # admin/manager/staff
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=True)
    status = db.Column(db.String(20), default="active")  # active/disabled
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, raw_password):
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password):
        return check_password_hash(self.password_hash, raw_password)

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_manager(self):
        return self.role in ("admin", "manager")


class Customer(db.Model):
    __tablename__ = "customers"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=False)
    name = db.Column(db.String(150), nullable=False)
    company_name = db.Column(db.String(150))
    phone = db.Column(db.String(20))
    email = db.Column(db.String(150))
    address = db.Column(db.String(300))
    gstin = db.Column(db.String(20))
    customer_type = db.Column(db.String(20), default="walkin")  # walkin/credit
    credit_limit = db.Column(db.Float, default=0)
    opening_balance = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    bookings = db.relationship("Booking", backref="customer", lazy=True)
    payments = db.relationship("Payment", backref="customer", lazy=True)
    invoices = db.relationship("Invoice", backref="customer", lazy=True)

    @property
    def outstanding_balance(self):
        """Opening balance + unbilled credit bookings + unpaid invoice balances."""
        unbilled = sum(
            b.total_amount for b in self.bookings
            if b.payment_status == "credit" and b.invoice_id is None
        )
        invoice_outstanding = sum(inv.outstanding_amount for inv in self.invoices)
        return round(self.opening_balance + unbilled + invoice_outstanding, 2)


class Booking(db.Model):
    __tablename__ = "bookings"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=True)

    tracking_id = db.Column(db.String(50), unique=True, nullable=False)
    booking_date = db.Column(db.Date, default=date.today)
    sender_name = db.Column(db.String(150))
    receiver_name = db.Column(db.String(150))
    receiver_mobile = db.Column(db.String(20))
    pickup_address = db.Column(db.String(300))
    delivery_address = db.Column(db.String(300))
    parcel_type = db.Column(db.String(80))
    weight = db.Column(db.Float, default=0)
    courier_service = db.Column(db.String(80))
    delivery_type = db.Column(db.String(50))  # standard/express

    courier_charge = db.Column(db.Float, default=0)
    gst_amount = db.Column(db.Float, default=0)
    total_amount = db.Column(db.Float, default=0)

    payment_status = db.Column(db.String(20), default="unpaid")
    payment_method = db.Column(db.String(20))
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    payments = db.relationship("Payment", backref="booking", lazy=True)
    creator = db.relationship("User", foreign_keys=[created_by])

    def compute_amounts(self):
        self.gst_amount = round(self.courier_charge * GST_RATE, 2)
        self.total_amount = round(self.courier_charge + self.gst_amount, 2)

    @property
    def paid_amount(self):
        return round(sum(p.amount for p in self.payments), 2)


class Payment(db.Model):
    __tablename__ = "payments"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)
    booking_id = db.Column(db.Integer, db.ForeignKey("bookings.id"), nullable=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey("invoices.id"), nullable=True)

    amount = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(20), default="cash")
    payment_date = db.Column(db.Date, default=date.today)
    reference_number = db.Column(db.String(80))
    received_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    receiver = db.relationship("User", foreign_keys=[received_by])


class Invoice(db.Model):
    __tablename__ = "invoices"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=False)
    customer_id = db.Column(db.Integer, db.ForeignKey("customers.id"), nullable=False)

    invoice_number = db.Column(db.String(50), unique=True, nullable=False)
    invoice_date = db.Column(db.Date, default=date.today)
    period_start = db.Column(db.Date)
    period_end = db.Column(db.Date)

    taxable_amount = db.Column(db.Float, default=0)
    cgst = db.Column(db.Float, default=0)
    sgst = db.Column(db.Float, default=0)
    igst = db.Column(db.Float, default=0)
    total_amount = db.Column(db.Float, default=0)

    previous_outstanding = db.Column(db.Float, default=0)
    paid_amount = db.Column(db.Float, default=0)
    outstanding_amount = db.Column(db.Float, default=0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    bookings = db.relationship("Booking", backref="invoice", lazy=True)
    payments = db.relationship("Payment", backref="invoice", lazy=True)

    def recalc_outstanding(self):
        self.paid_amount = round(sum(p.amount for p in self.payments), 2)
        self.outstanding_amount = round(
            self.previous_outstanding + self.total_amount - self.paid_amount, 2
        )


class Expense(db.Model):
    __tablename__ = "expenses"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"), nullable=False)
    category = db.Column(db.String(80), nullable=False)
    description = db.Column(db.String(300))
    amount = db.Column(db.Float, nullable=False)
    date = db.Column(db.Date, default=date.today)
    payment_method = db.Column(db.String(20), default="cash")
    created_by = db.Column(db.Integer, db.ForeignKey("users.id"))
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    creator = db.relationship("User", foreign_keys=[created_by])


class AuditLog(db.Model):
    """Records who performed which important action and when."""
    __tablename__ = "audit_logs"
    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(db.Integer, db.ForeignKey("stores.id"))
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"))
    action = db.Column(db.String(300), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship("User", foreign_keys=[user_id])
