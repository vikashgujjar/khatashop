-- Pickup / delivery orders sent to the kitchen from New Bill ("KOT & Print").
-- Each open order gets a temporary table ("Pickup 1", "Delivery 1") on the Table View; this table
-- remembers which tables those are, with the order type, container charge and customer.
-- Adds one table, changes nothing else; safe to run again. Run it BEFORE starting the new code:
-- the Table View needs this table.
CREATE TABLE IF NOT EXISTS ks_temp_table (
  serving_table_id INT NOT NULL PRIMARY KEY,
  company_detail_id INT NOT NULL,
  order_type TINYINT NOT NULL,
  seq INT NOT NULL,
  container_mode VARCHAR(10) NULL,
  container_value DECIMAL(10,2) NOT NULL DEFAULT 0,
  customer_name VARCHAR(100) NOT NULL DEFAULT '',
  customer_phone VARCHAR(20) NOT NULL DEFAULT '',
  opened DATETIME NULL,
  KEY company_type (company_detail_id, order_type)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
