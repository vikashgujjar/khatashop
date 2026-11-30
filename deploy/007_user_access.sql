-- Per-user page access ("assign control"): which pages and reports one staff login may open.
-- Logins without a row keep their role's defaults, so nothing changes until an admin edits someone.
-- Adds one table, changes nothing else; safe to run again. Run it BEFORE starting the new code.
CREATE TABLE IF NOT EXISTS ks_user_access (
  user_id INT NOT NULL PRIMARY KEY,
  company_detail_id INT NOT NULL,
  access TEXT NOT NULL,
  updated DATETIME NOT NULL,
  updated_by INT NOT NULL DEFAULT 0
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
