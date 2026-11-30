# Replacing the Laravel backend with Python

Every URL the old Laravel app (`backend/project`, 357 routes) answered is now answered by this app with
the **same URL, the same JSON and the same database writes**, so the mobile apps, website and attendance
machine need no change.

## How it works

- `app/legacy/` holds the rebuilt controllers (`c_*.py`), models (`m_*.py`) and a small Laravel layer:
  - `kernel.py` requests, responses, routes; `dispatch.py` guards and error pages;
  - `phpjson.py` PHP's `json_encode`; `php.py` PHP behaviour (warnings, `==`, `round`, AES);
  - `qb.py` Laravel's query builder, the same SQL; `ldb.py` database access with PDO's types;
  - `validation.py` Laravel's rules and messages; `jwtauth.py` tymon/jwt-auth tokens; `eloquent.py` model output;
  - `sms.py`, `juspay.py`, `crypto.py`, `pdfnote.py`.
- `staff_routes.py` is the staff route table, generated from `routes/api.php`.
- `app/controllers/mobile_api.py` sends `/api/...`, `/payment/...` and `/unauthenticated` to `legacy.dispatch`.
  Laravel is contacted only when `legacy_api.enabled` is true **and** the URL is not ported, or while
  `legacy_api.jwt_secret` is empty (old login tokens could not be checked without it).
- `tests/legacy_compare.py` runs Laravel and Python side by side, each on its own copy of the database, sends
  both the same requests and compares the answers and the changed tables
  (`--only customer,driver,payment,staff`, `--name text`, `--verbose`).

## Status

| Area | Laravel controller | Routes |
|---|---|---|
| Customer app | CustomerController | 28 |
| Driver app | DriverController | 14 |
| Payments (Juspay / HDFC) | JuspayController, PaymentController | 15 |
| Staff, rooms, attendance | Auth, Admin, Manager, CounterManager, StoreManager, Coordinator, Executive, kitchen, Waiter, Aspirant, Roons, AttendancePullApi, MobileAPI | 299 |

Unported: none.

### Not covered by the comparison

The code is ported, but these were not run against Laravel because they change or send something real:

- `delete_data` (all roles), `manager/delete_task`, `copyimage`, `manager/run`;
- anything that sends an SMS (OTP, order messages) or talks to the payment gateway with a real order;
- `book` / `verifyotp` beyond their first checks: the `users` table does not exist in this database
  (`verifyotp` always ended in an error: the guard `users` is not defined in Laravel's `config/auth.php`);
- photo / PDF uploads in `store_data` and `create_task_report`;
- saving a procurement, issuing or consumption note to the end. The PDF is drawn in Python, with the same
  texts and table as the dompdf one but not the same bytes, and without the remote logo image.

### Known differences

- HTML error pages (browser requests that fail): same status, but not Laravel's debug page.
- JSON error answers have the same message and exception; `file`, `line` and `trace` are empty.
- Tokens logged out in Laravel are kept in Laravel's cache, so they are valid again here until logged out again.
- E-mails of `auth/register` and `auth/forgot_password2` are not sent. Both always failed before that step:
  `function_field` has no rows for their forms.

## Switching Laravel off

1. Back up the database and the `public` folder.
2. `db_config.json`, section `legacy_api`: set `jwt_secret` and `jwt_ttl` to `JWT_SECRET` and `JWT_TTL` of Laravel's
   `.env`, and `public_base_url` to its `APP_URL`. Keep `enabled` true for now. Restart.
3. Run `deploy/005_legacy_api_tables.sql` (adds `ks_jwt_blacklist`).
4. Keep Laravel's `public` folder: `uploads.base_dir` must point at `public/uploads`. Pictures, note PDFs and the
   payment keys are read from there. The web server keeps serving those folders, and nothing else of it:

   ```nginx
   location ^~ /uploads/      { root /path/to/public; }
   location ^~ /storage/      { root /path/to/public; }
   location ^~ /task_reports/ { root /path/to/public; }
   location ~* \.(pem|key|env|log|zip|json)$ { deny all; }
   location / { proxy_pass http://127.0.0.1:5000; proxy_set_header Host $host;
                proxy_set_header X-Forwarded-For $remote_addr; proxy_set_header X-Forwarded-Proto $scheme; }
   ```

5. Test the apps. `legacy_api.enabled` can stay true for a few days as a safety net.
6. Set `legacy_api.enabled` to `false`, then stop Laravel (php-fpm / artisan serve).

To go back: set `jwt_secret` to `""`, `enabled` to `true` and `base_url` to the running Laravel. Everything is
forwarded again.
