# FreshBasket — Online Grocery Store DBMS

Flask and Oracle Database grocery-store management system with separate normalized tables, role-based customer/admin access, live Oracle CRUD foundations, cart pricing, inventory controls, PDF invoices, and a responsive UI.

## Stack

Python, Flask, Jinja2, Oracle Database (`oracledb`), HTML/CSS/JavaScript, and ReportLab.

## Setup (VS Code terminal on Windows)

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` with the Oracle schema credentials. Create a schema/user in Oracle as an administrator, grant it `CREATE SESSION, CREATE TABLE, CREATE SEQUENCE, CREATE TRIGGER`, then run the setup from the `database` directory:

```powershell
cd database
sql user/password@localhost:1521/FREEPDB1 @complete_database.sql
cd ..
python app.py
```

Open `http://127.0.0.1:5000`. The scripts create 550 products (55 grocery types × 10 pack variants) and their inventory rows.

## Demo administrator

Email: `admin@freshbasket.demo`

Password: set/reset the demo user password using `werkzeug.security.generate_password_hash` before first use. The supplied SQL deliberately does not include a plaintext password.

## Notes

- All production data actions are written for Oracle; no SQLite, browser storage, or spreadsheet database is used.
- `18_data_sync.sql` adds automatic status synchronization and an Activity Log. Any insert, update, delete, or status change made through the app or directly in Oracle appears under **Activity Log** in the admin area.
- For an already-created database, run `@18_data_sync.sql` from the `database` folder once before starting the app.
- Payment card fields must never be persisted. Google Pay/PhonePe should remain labelled **DEMO PAYMENT MODE** until a real gateway is integrated.
- `complete_database.sql` is a SQL*Plus/SQLcl driver script. It must be run from the `database` directory so its relative includes resolve.
- Run tests with `pytest` after configuring dependencies. Oracle-dependent integration tests can be added with an isolated test schema.

## Project layout

`database/` contains the independently executable table scripts and seed data; `templates/` contains customer/admin pages; `static/` holds presentation assets; generated invoices are written to `invoices/`.
