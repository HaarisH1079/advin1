ASSETDESK v3.3 — Python backend + React app (Vite)

RUN (no Node.js needed: the React app is already built into static/)
1. Install Python 3.8 or newer (see requirements.txt).
2. Open a terminal in this folder and run:   python server.py
3. Your browser opens http://localhost:8000  (keep the terminal open; Ctrl+C stops it).
   Another port:  python server.py 9000

WORK ON THE REACT APP (needs Node.js 18 or newer)
   cd frontend
   npm install            (once)
   npm run dev            -> http://localhost:5173 with live reload; keep `python server.py` running for the API
   npm run build          -> rebuilds static/ so `python server.py` serves your changes on :8000
   npm run lint           -> checks the code

LOGIN (created on first run; change them in Settings > Users & logins)
   admin / admin123   full access
   staff / adv123     no "Manage" section (Employees, Locations, Reports, Settings), cannot delete products.
                      When staff add a product it is sent to the admin as a request (Product Requests page);
                      the product is created only when an admin approves it. Admins add products directly.

TRASH (Assignments & Shifts > Trash tab)
   Drag products or the basket onto Trash to mark them dead (with a reason and date). The list shows how long
   each product lived, its purchase and repair cost and how much of its life it was in use. "Life report" prints
   one product's full lifetime report; "Report" prints all dead stock; "Excel" downloads it (.xlsx). Admins can restore.

Every assignment, shift, stock transaction, maintenance record and product added stores the name of
the user who made it, shown as "by ..." in the logs and in the reports.

DAILY ACTIVITY ENTRY (sidebar > Daily Entry, every login)
   Name, activity date (today or earlier) and Declare (None / Leave / Week off). Nine activity tabs: Class,
   Seminar / Work Shop, Marketing Support, Course Preparation, Self Learning / Knowledge Sharing, Faculty
   Development, Travelling Time, Others, Raise Complaint. Each entry has Time from / Time to (HH:MM; the next
   entry starts where the last one ended, day starts 09:00), Worked at (Center / College / Corporate / Work from
   home), worked hours, the tab's own fields and "Did you face any issue?". Overlapping slots are refused.
   Save (or Ctrl+S), Clear, Delete, Exit. "Entries for the day" lists the day: select a row, then Edit.
   "My entries" lists your days and hours. Staff enter only their own day; an admin can pick anyone.
   Admin edits the dropdown lists (colleges, depts, courses, issue names, Others headings ...) in
   Settings > Dropdown values. Reports > "Daily activity" lists every entry (Excel export with filters).
   Saved in MongoDB collections "dailyEntries" and "dayStatus".

CUPBOARDS, SHELVES AND BOXES (Inventory > "Cupboards & shelves" tab)
   Add a cupboard (name + room), shelves inside it and boxes on a shelf. Add items to a shelf or a box: any item
   (name, quantity such as "5", "4&2" or "NA", type, condition, remarks) or a product from Inventory (its ID,
   serial and condition are shown and the move is logged). "Storage report" shows the paper-style register:
   one table per cupboard, shelf written once with its items (Location, Box, Name, Quantity, Remarks + every
   detail), with Print and Excel (one sheet per cupboard + an "All cupboards" sheet). Staff can add and edit;
   only an admin can delete a cupboard, shelf or box. Also under Reports > "Storage (cupboards)".
   Saved in MongoDB collections "storage" and "storeItems" (or data/data.json).

IMPORT PRODUCTS (Inventory > "Import Excel / JSON")
   The popup shows the columns, an Excel template to download and a JSON example. Upload a .xlsx, .json or
   .csv file: every row becomes a product (staff imports become requests for the admin). Rows with problems are
   skipped and listed with the reason. Required: Product name, Product type.

WARRANTY STAR AND PHOTOS
   A gold star sits beside a product's name while it is inside its warranty years. Open the device popup and
   press "Remove star" to hide it for that product ("Show star" brings it back).
   Add / Edit Product has "Add photo": the image is stored like invoices (MongoDB invoice_files as binary, or
   data/uploads) and shows as the product picture in Inventory, the device popup and the Asset register report.

DEVICE DETAILS
   Click a device name anywhere (dashboard, inventory, assignments, basket, locations, history, trash) to open its
   details popup: serial, location, system, employee, purchase, warranty, invoice, notes and recent history.
   Buttons: Edit, Not working / Mark working, and Dead (asks to confirm with a reason and date, then moves it to
   the Dead stock list in Assignments > Trash).

WARRANTY
   In Add / Edit Product the warranty is a number of years (−1 / +1 buttons, 0-20), starting on the purchase
   date. No end date is typed or shown; lists show e.g. "2 yrs" with Active / Ends in N d / Expired.
   Older data with an end date is turned into years automatically.

REPORTS (Manage > Reports, admin)
   Six main report cards (Asset register, Employee allocation, Maintenance, Stock transactions, Dead stock,
   Inventory summary) and a
   "More reports" row. Click one and it shows below. Reports: Inventory summary, Asset register, Employee allocation, Products by location,
   Maintenance, Stock transactions, Movement history, Stock log, Dead stock, Product requests.
   Each opens as a table on screen with filters (product type, location, status, condition, employee ... and a
   date range), a search box and a totals row; "Export to Excel" downloads exactly the filtered rows;
   "Export all to Excel" downloads one workbook with a sheet per report. Dashboard, Inventory, Stock
   Transactions (with the current filters) and Trash also have an Excel button. Staff can export Trash and the stock log.

MONGODB ATLAS (optional locally, required on Vercel)
1. pip install -r requirements.txt          (installs pymongo)
2. Open .env and replace the example MONGODB_URI with your Atlas connection string (real password in it).
   Optional: change SECRET_KEY to any long random text.
3. python server.py   ->  it prints "Data is stored in: MongoDB Atlas (database 'assetdesk')".
On the first start the server copies your current data/data.json, logins and data/uploads files into Atlas.
Atlas collections: assets, people, systems, movements, transactions, maintenance, requests, users, settings,
and invoice_files: each invoice (PDF / image) is one document holding the file itself as BSON binary data
("data"), with its name, contentType, size, uploadedBy and uploadedOn. Files saved in GridFS by v2.4-2.6 still open
and are copied into invoice_files on the next start. Leave the example MONGODB_URI in .env to use local files.
.env holds your database password: it is in .gitignore, so it is never pushed to GitHub.

VERCEL
Push this folder to GitHub (without .env), import it in Vercel (Framework Preset: Other; vercel.json sets the
build), add MONGODB_URI, MONGODB_DB and SECRET_KEY under Settings > Environment Variables, and allow 0.0.0.0/0 in
Atlas > Network Access. Invoice files are limited to 3 MB on Vercel. Full steps: see the guide in the thread.

FILES
server.py                Backend: login, roles, all rules, IDs, statuses, assignments, repairs, validation, reports, Excel (.xlsx) export, uploads.
requirements.txt         Python dependencies (pymongo, only needed for MongoDB Atlas).
.env                     Your settings: MONGODB_URI, MONGODB_DB, SECRET_KEY (private, not pushed to GitHub).
.env.example             The same file with example values, safe to share.
api/index.py             Vercel entry point (runs server.py).
vercel.json              Vercel settings: builds frontend/ into static/, sends /api/* to api/index.py.
data/data.json           Your live inventory data when not using Atlas.
data/demo_data.json      Demo data used by Settings > Reset demo data.
data/secret.key          Key that signs login cookies (created on first run).
data/users.json          Logins (created on first run; passwords stored as salted hashes).
data/uploads/            Uploaded invoice files when not using Atlas.
static/                  The built React app (made by `npm run build`; do not edit by hand).
frontend/                React source code (Vite project):
  package.json, vite.config.js, index.html
  src/main.jsx           Starts React.
  src/App.jsx            App shell: login check, sidebar menu, pages, basket, modals.
  src/api.js             Calls to the Python backend (/api/...).
  src/utils.js           Shared helpers (money, dates, icons, drag & drop, dead-stock maths).
  src/style.css          Styling.
  src/components/        ui.jsx (buttons, tags, modal, form fields), modals.jsx (all forms),
                         devices.jsx, dragdrop.jsx (basket, drop zones, lab systems), trash.jsx (Trash + reports)
  src/pages/             One file per screen: Dashboard, Inventory, Maintenance, Transactions, Assignments,
                         Requests, Employees, EmployeeDetail, Locations, LocationDetail, Reports, Settings, Login
