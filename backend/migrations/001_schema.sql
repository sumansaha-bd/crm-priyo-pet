-- Priyo Pet & Vet Care CRM: core schema.
-- Every table has id, created_at, updated_at, created_by, deleted_at.
CREATE EXTENSION IF NOT EXISTS pg_trgm;
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE users (
  name text NOT NULL, email text NOT NULL, password_hash text NOT NULL,
  role text NOT NULL CHECK (role IN ('doctor','reception','manager','admin')),
  phone text, registration_no text,
  commission_rate numeric(5,2) NOT NULL DEFAULT 0 CHECK (commission_rate BETWEEN 0 AND 100),
  is_active boolean NOT NULL DEFAULT true,
  totp_secret text, totp_enabled boolean NOT NULL DEFAULT false, totp_last_step bigint NOT NULL DEFAULT 0,
  failed_logins int NOT NULL DEFAULT 0, locked_until timestamptz,
  token_version int NOT NULL DEFAULT 1
);
CREATE TABLE settings (key text NOT NULL UNIQUE, value text NOT NULL DEFAULT '');

CREATE TABLE clients (
  name text NOT NULL, phone text NOT NULL, whatsapp text, email text, address text, note text,
  opt_in boolean NOT NULL DEFAULT false, opt_changed_at timestamptz
);
CREATE TABLE pets (
  client_id bigint NOT NULL, name text NOT NULL,
  species text NOT NULL CHECK (species IN ('dog','cat','other')),
  breed text, sex text NOT NULL DEFAULT 'unknown' CHECK (sex IN ('male','female','unknown')),
  dob date, color text, microchip text, profile_photo text,
  allergies text, behavior_alert text, is_aggressive boolean NOT NULL DEFAULT false,
  is_deceased boolean NOT NULL DEFAULT false
);
CREATE TABLE pet_photos (pet_id bigint NOT NULL, file_path text NOT NULL, taken_on date NOT NULL DEFAULT current_date, caption text);

CREATE TABLE appointments (
  pet_id bigint NOT NULL, doctor_id bigint NOT NULL,
  starts_at timestamptz NOT NULL, ends_at timestamptz NOT NULL,
  type text NOT NULL DEFAULT 'consultation',
  status text NOT NULL DEFAULT 'scheduled'
    CHECK (status IN ('scheduled','arrived','in_progress','completed','cancelled','no_show')),
  note text, CHECK (ends_at > starts_at)
);
CREATE TABLE visits (
  appointment_id bigint, pet_id bigint NOT NULL, doctor_id bigint NOT NULL,
  visit_at timestamptz NOT NULL DEFAULT now(),
  weight_kg numeric(6,2) CHECK (weight_kg > 0), temperature_f numeric(5,1),
  symptoms text, diagnosis text, treatment_note text
);
CREATE TABLE visit_attachments (
  visit_id bigint NOT NULL, kind text NOT NULL CHECK (kind IN ('xray','lab','other')),
  file_path text NOT NULL, file_name text NOT NULL, note text
);

-- Vaccine / dewormer catalogue maintained by the manager
CREATE TABLE protocols (
  kind text NOT NULL CHECK (kind IN ('vaccine','deworming')), name text NOT NULL,
  species text NOT NULL DEFAULT 'all' CHECK (species IN ('all','dog','cat','other')),
  interval_value int NOT NULL CHECK (interval_value > 0),
  interval_unit text NOT NULL CHECK (interval_unit IN ('day','month')),
  product_id bigint
);
CREATE TABLE vaccinations_deworming (
  pet_id bigint NOT NULL, visit_id bigint, protocol_id bigint,
  kind text NOT NULL CHECK (kind IN ('vaccine','deworming')), name text NOT NULL,
  given_on date NOT NULL, batch_no text, next_due date, doctor_id bigint, note text
);
CREATE TABLE checkups (pet_id bigint NOT NULL, visit_id bigint, checkup_on date NOT NULL, next_checkup date, note text);

CREATE TABLE suppliers (name text NOT NULL, phone text, email text, address text);
CREATE TABLE products (
  name text NOT NULL, generic_name text,
  type text NOT NULL CHECK (type IN ('medicine','food','accessory','service')),
  sku text, barcode text,
  -- prices and stock are always per base unit (piece / ml / ...)
  purchase_price numeric(12,4) NOT NULL DEFAULT 0 CHECK (purchase_price >= 0),
  sale_price numeric(12,2) NOT NULL CHECK (sale_price >= 0),
  reorder_level numeric(12,3) NOT NULL DEFAULT 0,
  base_unit text NOT NULL DEFAULT 'pc',
  strip_unit text, strip_factor numeric(10,3) CHECK (strip_factor > 0),
  pack_unit text, conversion_factor numeric(10,3) NOT NULL DEFAULT 1 CHECK (conversion_factor > 0),
  -- dose calculator inputs
  dose_mg_per_kg numeric(10,4) CHECK (dose_mg_per_kg > 0), strength_mg numeric(10,4) CHECK (strength_mg > 0)
);
CREATE TABLE stock_batches (
  product_id bigint NOT NULL, batch_no text NOT NULL,
  quantity numeric(12,3) NOT NULL DEFAULT 0 CHECK (quantity >= 0),
  expiry date, supplier_id bigint, purchase_price numeric(12,4) NOT NULL DEFAULT 0
);
CREATE TABLE stock_transactions (
  product_id bigint NOT NULL, batch_id bigint NOT NULL,
  type text NOT NULL CHECK (type IN ('purchase','sale','return','damage','adjustment')),
  quantity numeric(12,3) NOT NULL, unit_cost numeric(12,4) NOT NULL DEFAULT 0,
  ref_type text, ref_id bigint, note text
);

CREATE TABLE prescriptions (
  visit_id bigint NOT NULL, doctor_id bigint NOT NULL, parent_prescription_id bigint,
  version_number int NOT NULL DEFAULT 1,
  status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','final')),
  rx_date date NOT NULL DEFAULT current_date, instructions text,
  qr_hash text UNIQUE, finalized_at timestamptz
);
CREATE TABLE prescription_items (
  prescription_id bigint NOT NULL, product_id bigint, medicine_name text NOT NULL,
  dose text NOT NULL, times_per_day text NOT NULL, days int CHECK (days > 0),
  quantity numeric(12,3) CHECK (quantity > 0), instructions text
);
CREATE TABLE prescription_templates (name text NOT NULL, instructions text, items jsonb NOT NULL DEFAULT '[]');

CREATE SEQUENCE invoice_no_seq;
CREATE TABLE invoices (
  invoice_no text NOT NULL UNIQUE, client_id bigint, pet_id bigint, visit_id bigint, doctor_id bigint,
  commission_rate numeric(5,2) NOT NULL DEFAULT 0,
  invoice_date date NOT NULL DEFAULT current_date,
  subtotal numeric(12,2) NOT NULL, discount numeric(12,2) NOT NULL DEFAULT 0,
  total numeric(12,2) NOT NULL CHECK (total >= 0),
  returned numeric(12,2) NOT NULL DEFAULT 0, paid numeric(12,2) NOT NULL DEFAULT 0,
  status text NOT NULL CHECK (status IN ('unpaid','partial','paid','returned')),
  qr_hash text NOT NULL UNIQUE, note text,
  CHECK (discount >= 0 AND discount <= subtotal), CHECK (paid <= total - returned), CHECK (paid >= 0)
);
CREATE TABLE invoice_items (
  invoice_id bigint NOT NULL, product_id bigint NOT NULL, item_name text NOT NULL, item_type text NOT NULL,
  unit text NOT NULL, unit_factor numeric(10,3) NOT NULL DEFAULT 1,
  unit_price numeric(12,2) NOT NULL, quantity numeric(12,3) NOT NULL CHECK (quantity > 0),
  total numeric(12,2) NOT NULL, net_total numeric(12,2) NOT NULL, cost_total numeric(12,2) NOT NULL DEFAULT 0
);
CREATE TABLE invoice_returns (
  invoice_id bigint NOT NULL, return_date date NOT NULL DEFAULT current_date,
  amount numeric(12,2) NOT NULL, refunded numeric(12,2) NOT NULL DEFAULT 0, reason text
);
CREATE TABLE invoice_return_items (
  return_id bigint NOT NULL, invoice_item_id bigint NOT NULL, quantity numeric(12,3) NOT NULL CHECK (quantity > 0),
  amount numeric(12,2) NOT NULL, cost_total numeric(12,2) NOT NULL DEFAULT 0, restocked boolean NOT NULL
);
CREATE TABLE cash_closings (
  closing_date date NOT NULL DEFAULT current_date, opening_balance numeric(12,2) NOT NULL,
  cash_movement numeric(12,2) NOT NULL, system_cash numeric(12,2) NOT NULL,
  counted_cash numeric(12,2) NOT NULL, difference numeric(12,2) NOT NULL, note text, closed_by bigint NOT NULL
);
CREATE TABLE payments (
  invoice_id bigint NOT NULL, kind text NOT NULL DEFAULT 'payment' CHECK (kind IN ('payment','refund')),
  amount numeric(12,2) NOT NULL, method text NOT NULL CHECK (method IN ('cash','bkash','nagad','card')),
  transaction_id text, paid_at timestamptz NOT NULL DEFAULT now(), closing_id bigint,
  CHECK ((kind='payment' AND amount > 0) OR (kind='refund' AND amount < 0)),
  CHECK (kind='refund' OR method='cash' OR coalesce(transaction_id,'') <> '')
);

CREATE TABLE message_templates (key text NOT NULL UNIQUE, wa_template text, wa_language text NOT NULL DEFAULT 'bn', body text NOT NULL);
CREATE TABLE messages (
  client_id bigint, channel text NOT NULL CHECK (channel IN ('whatsapp','email','sms')),
  recipient text, template text, params jsonb NOT NULL DEFAULT '{}', content text NOT NULL, subject text,
  status text NOT NULL DEFAULT 'queued'
    CHECK (status IN ('queued','sending','sent','delivered','read','failed','simulated','blocked')),
  automatic boolean NOT NULL DEFAULT false, dedupe_key text UNIQUE,
  fallback_of bigint, provider_id text, error text, sent_at timestamptz
);

CREATE TABLE audit_logs (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, user_id bigint, action text NOT NULL,
  table_name text NOT NULL, record_id bigint, old_value jsonb, new_value jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

-- ---------- common columns, updated_at, audit ----------
CREATE FUNCTION app_user() RETURNS bigint LANGUAGE sql STABLE AS
$$ SELECT nullif(current_setting('app.user_id', true), '')::bigint $$;

CREATE FUNCTION touch_row() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN NEW.updated_at := now(); RETURN NEW; END $$;

CREATE FUNCTION audit_row() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
  hidden text[] := ARRAY['password_hash','totp_secret','totp_last_step','failed_logins','locked_until','updated_at'];
  o jsonb; n jsonb; act text := initcap(TG_OP);
BEGIN
  IF TG_OP <> 'INSERT' THEN o := to_jsonb(OLD) - hidden; END IF;
  IF TG_OP <> 'DELETE' THEN n := to_jsonb(NEW) - hidden; END IF;
  IF TG_OP = 'UPDATE' THEN
    IF NEW IS NOT DISTINCT FROM OLD THEN RETURN NULL; END IF;
    IF o = n THEN
      -- a hidden column changed: record that it happened, never the value
      IF TG_TABLE_NAME <> 'users' OR (to_jsonb(OLD)->'password_hash' = to_jsonb(NEW)->'password_hash'
         AND to_jsonb(OLD)->'totp_secret' = to_jsonb(NEW)->'totp_secret') THEN RETURN NULL; END IF;
      n := n || '{"credentials":"changed"}';
    END IF;
    IF OLD.deleted_at IS NULL AND NEW.deleted_at IS NOT NULL THEN act := 'Delete'; END IF;
  ELSIF TG_OP = 'INSERT' THEN act := 'Create'; END IF;
  INSERT INTO audit_logs(user_id, action, table_name, record_id, old_value, new_value)
  VALUES (app_user(), act, TG_TABLE_NAME, coalesce((n->>'id')::bigint, (o->>'id')::bigint), o, n);
  RETURN NULL;
END $$;

DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename NOT IN ('audit_logs','schema_migrations') LOOP
    EXECUTE format('ALTER TABLE %I ADD COLUMN id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
      ADD COLUMN created_at timestamptz NOT NULL DEFAULT now(), ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now(),
      ADD COLUMN created_by bigint DEFAULT app_user(), ADD COLUMN deleted_at timestamptz', t);
    EXECUTE format('CREATE TRIGGER t_touch BEFORE UPDATE ON %I FOR EACH ROW EXECUTE FUNCTION touch_row()', t);
    EXECUTE format('CREATE TRIGGER t_audit AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION audit_row()', t);
  END LOOP;
END $$;

-- foreign keys (added after ids exist)
DO $$
DECLARE r text[];
BEGIN
  FOREACH r SLICE 1 IN ARRAY ARRAY[
    ['pets','client_id','clients'],['pet_photos','pet_id','pets'],
    ['appointments','pet_id','pets'],['appointments','doctor_id','users'],
    ['visits','appointment_id','appointments'],['visits','pet_id','pets'],['visits','doctor_id','users'],
    ['visit_attachments','visit_id','visits'],['protocols','product_id','products'],
    ['vaccinations_deworming','pet_id','pets'],['vaccinations_deworming','visit_id','visits'],
    ['vaccinations_deworming','protocol_id','protocols'],['vaccinations_deworming','doctor_id','users'],
    ['checkups','pet_id','pets'],['checkups','visit_id','visits'],
    ['stock_batches','product_id','products'],['stock_batches','supplier_id','suppliers'],
    ['stock_transactions','product_id','products'],['stock_transactions','batch_id','stock_batches'],
    ['prescriptions','visit_id','visits'],['prescriptions','doctor_id','users'],['prescriptions','parent_prescription_id','prescriptions'],
    ['prescription_items','prescription_id','prescriptions'],['prescription_items','product_id','products'],
    ['invoices','client_id','clients'],['invoices','pet_id','pets'],['invoices','visit_id','visits'],['invoices','doctor_id','users'],
    ['invoice_items','invoice_id','invoices'],['invoice_items','product_id','products'],
    ['invoice_returns','invoice_id','invoices'],['invoice_return_items','return_id','invoice_returns'],
    ['invoice_return_items','invoice_item_id','invoice_items'],
    ['cash_closings','closed_by','users'],['payments','invoice_id','invoices'],['payments','closing_id','cash_closings'],
    ['messages','client_id','clients'],['messages','fallback_of','messages'],['audit_logs','user_id','users']]
  LOOP
    EXECUTE format('ALTER TABLE %I ADD FOREIGN KEY (%I) REFERENCES %I(id)', r[1], r[2], r[3]);
    EXECUTE format('CREATE INDEX ON %I (%I)', r[1], r[2]);
  END LOOP;
END $$;

-- ---------- uniqueness and search ----------
CREATE UNIQUE INDEX users_email_uq ON users (lower(email)) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX clients_phone_uq ON clients (phone) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX products_sku_uq ON products (sku) WHERE deleted_at IS NULL AND sku IS NOT NULL;
CREATE UNIQUE INDEX products_barcode_uq ON products (barcode) WHERE deleted_at IS NULL AND barcode IS NOT NULL;
CREATE UNIQUE INDEX visits_appt_uq ON visits (appointment_id) WHERE deleted_at IS NULL;
CREATE UNIQUE INDEX rx_one_revision_uq ON prescriptions (parent_prescription_id) WHERE deleted_at IS NULL;
CREATE INDEX clients_name_trgm ON clients USING gin (name gin_trgm_ops);
CREATE INDEX clients_phone_trgm ON clients USING gin (phone gin_trgm_ops);
CREATE INDEX pets_name_trgm ON pets USING gin (name gin_trgm_ops);
CREATE INDEX products_name_trgm ON products USING gin (name gin_trgm_ops);
CREATE INDEX products_generic_trgm ON products USING gin (generic_name gin_trgm_ops);
CREATE INDEX ON appointments (starts_at);
CREATE INDEX ON invoices (invoice_date);
CREATE INDEX ON vaccinations_deworming (next_due);
CREATE INDEX ON stock_batches (product_id, expiry) WHERE quantity > 0;
CREATE INDEX ON stock_transactions (ref_type, ref_id);
CREATE INDEX ON messages (provider_id);
CREATE INDEX ON audit_logs (created_at DESC);
CREATE INDEX ON audit_logs (table_name, record_id);

-- last line of defence against double booking, whatever the application does
ALTER TABLE appointments ADD CONSTRAINT no_double_booking EXCLUDE USING gist
  (doctor_id WITH =, tstzrange(starts_at, ends_at) WITH &&)
  WHERE (status NOT IN ('cancelled','no_show') AND deleted_at IS NULL);

-- ---------- immutability ----------
CREATE FUNCTION deny_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% records are immutable', TG_TABLE_NAME USING ERRCODE = 'restrict_violation'; END $$;
CREATE TRIGGER t_immutable BEFORE UPDATE OR DELETE ON audit_logs FOR EACH ROW EXECUTE FUNCTION deny_change();
CREATE TRIGGER t_no_truncate BEFORE TRUNCATE ON audit_logs FOR EACH STATEMENT EXECUTE FUNCTION deny_change();
CREATE TRIGGER t_immutable BEFORE UPDATE OR DELETE ON invoice_items FOR EACH ROW EXECUTE FUNCTION deny_change();
CREATE TRIGGER t_immutable BEFORE UPDATE OR DELETE ON stock_transactions FOR EACH ROW EXECUTE FUNCTION deny_change();
CREATE TRIGGER t_immutable BEFORE UPDATE OR DELETE ON cash_closings FOR EACH ROW EXECUTE FUNCTION deny_change();

CREATE FUNCTION guard_rx() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status = 'final' THEN RAISE EXCEPTION 'finalized prescriptions are immutable' USING ERRCODE = 'restrict_violation'; END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER t_guard BEFORE UPDATE OR DELETE ON prescriptions FOR EACH ROW EXECUTE FUNCTION guard_rx();
CREATE FUNCTION guard_rx_item() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE pid bigint := CASE WHEN TG_OP = 'INSERT' THEN NEW.prescription_id ELSE OLD.prescription_id END;
BEGIN
  IF (SELECT status FROM prescriptions WHERE id = pid) = 'final' THEN
    RAISE EXCEPTION 'finalized prescriptions are immutable' USING ERRCODE = 'restrict_violation'; END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER t_guard BEFORE INSERT OR UPDATE OR DELETE ON prescription_items FOR EACH ROW EXECUTE FUNCTION guard_rx_item();

-- ---------- views ----------
-- Every revenue/commission/profit figure reads this one ledger, so reports always agree.
CREATE VIEW sales_lines AS
SELECT i.invoice_date AS day, i.id AS invoice_id, i.doctor_id, it.product_id, it.item_name, it.item_type,
       it.quantity * it.unit_factor AS qty, it.net_total AS amount, it.cost_total AS cost,
       CASE WHEN it.item_type = 'service' THEN round(it.net_total * i.commission_rate / 100, 2) ELSE 0 END AS commission
FROM invoice_items it JOIN invoices i ON i.id = it.invoice_id
UNION ALL
SELECT r.return_date, i.id, i.doctor_id, it.product_id, it.item_name, it.item_type,
       -ri.quantity * it.unit_factor, -ri.amount, -ri.cost_total,
       CASE WHEN it.item_type = 'service' THEN -round(ri.amount * i.commission_rate / 100, 2) ELSE 0 END
FROM invoice_return_items ri JOIN invoice_returns r ON r.id = ri.return_id
JOIN invoice_items it ON it.id = ri.invoice_item_id JOIN invoices i ON i.id = it.invoice_id;

-- Latest dose per pet and medicine decides what is due; an older dose is superseded.
CREATE VIEW dues AS
SELECT d.*, p.name AS pet_name, p.species, c.id AS client_id, c.name AS client_name, c.phone, c.opt_in
FROM (
  SELECT * FROM (SELECT DISTINCT ON (pet_id, kind, lower(name)) kind, id AS ref_id, pet_id, name, next_due AS due_on
    FROM vaccinations_deworming WHERE deleted_at IS NULL ORDER BY pet_id, kind, lower(name), given_on DESC, id DESC) v
  UNION ALL
  SELECT * FROM (SELECT DISTINCT ON (pet_id) 'checkup', id, pet_id, 'Checkup', next_checkup
    FROM checkups WHERE deleted_at IS NULL ORDER BY pet_id, checkup_on DESC, id DESC) k
) d JOIN pets p ON p.id = d.pet_id AND p.deleted_at IS NULL AND NOT p.is_deceased
JOIN clients c ON c.id = p.client_id AND c.deleted_at IS NULL
WHERE d.due_on IS NOT NULL;

CREATE VIEW product_stock AS
SELECT p.id AS product_id,
  coalesce(sum(b.quantity) FILTER (WHERE b.expiry IS NULL OR b.expiry >= current_date), 0) AS stock,
  coalesce(sum(b.quantity) FILTER (WHERE b.expiry < current_date), 0) AS expired_stock,
  min(b.expiry) FILTER (WHERE b.quantity > 0) AS nearest_expiry
FROM products p LEFT JOIN stock_batches b ON b.product_id = p.id AND b.deleted_at IS NULL GROUP BY p.id;

-- ---------- defaults ----------
INSERT INTO settings(key, value) VALUES
 ('clinic_name','Priyo Pet & Vet Care'),('clinic_name_bn','প্রিয় পেট অ্যান্ড ভেট কেয়ার'),
 ('clinic_address',''),('clinic_phone',''),('clinic_email',''),('logo',''),
 ('open_time','10:00'),('close_time','21:00'),('slot_minutes','30'),
 ('fallback_order','whatsapp,email,sms'),('manager_email',''),('expiry_alert_days','60');
INSERT INTO message_templates(key, wa_template, body) VALUES
 ('reminder_vaccine','priyo_reminder_vaccine','প্রিয় {client}, {pet}-এর {name} টিকার তারিখ {date}। অনুগ্রহ করে সময়মতো আসুন। — {clinic} {phone}। বন্ধ করতে STOP লিখুন।'),
 ('reminder_deworming','priyo_reminder_deworming','প্রিয় {client}, {pet}-এর কৃমিনাশক ({name}) দেওয়ার তারিখ {date}। — {clinic} {phone}। বন্ধ করতে STOP লিখুন।'),
 ('reminder_checkup','priyo_reminder_checkup','প্রিয় {client}, {pet}-এর নিয়মিত চেকআপের তারিখ {date}। — {clinic} {phone}। বন্ধ করতে STOP লিখুন।'),
 ('reschedule','priyo_reschedule','প্রিয় {client}, দুঃখিত, {date} তারিখে ডা. {doctor} উপস্থিত থাকতে পারছেন না। {pet}-এর অ্যাপয়েন্টমেন্টের নতুন সময় ঠিক করতে কল করুন: {phone}। — {clinic}'),
 ('custom','priyo_custom','প্রিয় {client}, {text} — {clinic}');
