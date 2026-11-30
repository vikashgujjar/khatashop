-- Table used by the Python port of the old Laravel API (app/legacy).
-- It holds the login tokens that were logged out. Adds one table, changes nothing else; safe to run again.
CREATE TABLE IF NOT EXISTS ks_jwt_blacklist (
  jti VARCHAR(64) NOT NULL PRIMARY KEY,
  valid_until INT NOT NULL,
  created DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
