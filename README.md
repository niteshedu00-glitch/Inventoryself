# Courier Franchise Inventory & Payment Management System

A web-based system for running a courier franchise: bookings, tracking IDs,
walk-in vs. monthly-credit customers, GST invoicing, payment collection,
expenses, store-wise data isolation, role-based access, and reports.

Built with **Python** — Flask, Flask-SQLAlchemy, Flask-Login, SQLite, and
ReportLab for PDF invoices.

## 1. Setup

Requires Python 3.10+.

```bash
cd courier_system
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app.py
```

The app starts at **http://localhost:5000**. On first run it automatically:
- Creates the SQLite database at `instance/courier.db`
- Creates a default store ("Main Franchise Store")
- Creates a default admin account:
  - **Email:** admin@example.com
  - **Password:** admin123

**Change this password immediately** (via a new admin user + disabling the
default one, or by editing it directly) before using this in production.

## 2. What's included

| Module | What it does |
|---|---|
| **Auth & Roles** | Login, password hashing, roles: `admin`, `manager`, `staff`. Admin sees all stores; others are locked to their own store's data. |
| **Customers** | Walk-in (pay immediately) or Credit (monthly billing) types, credit limits, opening balances, live outstanding-balance calculation. |
| **Bookings** | Auto-generated tracking IDs, auto GST calculation (18%, configurable in `models.py`), immediate payment or added-to-credit flow. |
| **Payments** | Cash/UPI/Bank/Card/Other, tied to a booking, an invoice, or recorded generally. Outstanding balances update automatically. |
| **GST Invoices** | Select a credit customer + date range → bundles all unbilled credit bookings into one invoice with CGST/SGST breakdown. Printable and downloadable as PDF. |
| **Expenses** | Category, description, amount, payment method — for tracking true store profitability. |
| **Dashboard** | Today's and this month's bookings/revenue/collections/outstanding, quick actions, top outstanding customers. |
| **Tracking Search** | Look up any booking instantly by tracking ID. |
| **Reports** | Daily, Monthly, Customer, and GST reports — all exportable to CSV. |
| **Admin** | Manage users (roles + store assignment, enable/disable), manage stores/franchises, and view a full audit log ("User X did Y at time Z"). |

## 3. Multi-store support

The system starts with one store but is built to support many. As admin, go
to **Admin → Stores → Add Store**, then **Admin → Users → Add User** to
assign staff/managers to that store. Each store's bookings, customers,
payments, and invoices are isolated from other stores; only `admin` users can
see across all stores (switchable from the dashboard's store selector).

## 4. Notes & things to configure before going live

- **GST_RATE** in `models.py` (default 18%, split into 9% CGST + 9% SGST) —
  adjust per your actual applicable rate, or extend the model to support
  per-booking / per-service GST rates and IGST for interstate shipments.
- **SECRET_KEY** in `app.py` — change this to a long random value.
- **Database** — SQLite is fine for a single franchise or light multi-store
  use. For heavier concurrent multi-store use, switch
  `SQLALCHEMY_DATABASE_URI` to PostgreSQL (the schema will work unchanged
  since it uses SQLAlchemy).
- **HTTPS** — put this behind a reverse proxy (e.g. Nginx) with HTTPS in
  production; `debug=True` should also be turned off.
- **Backups** — schedule regular backups of `instance/courier.db` (or your
  PostgreSQL database).

## 5. Project structure

```
courier_system/
├── app.py              # All routes / application logic
├── models.py            # Database models (Store, User, Customer, Booking, Payment, Invoice, Expense, AuditLog)
├── utils.py              # Role decorators, ID generators, audit logging, PDF invoice rendering
├── requirements.txt
├── templates/            # Jinja2 + Bootstrap 5 templates
└── static/css/style.css
```
