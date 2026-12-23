# প্রিয় পেট অ্যান্ড ভেট কেয়ার CRM

ভেট ক্লিনিক, ফার্মেসি ও পেট শপের জন্য এক জায়গায় ক্লায়েন্ট, ভিজিট, প্রেসক্রিপশন, বিলিং, ইনভেন্টরি ও রিমাইন্ডার।
ডেভেলপার গাইডলাইন v2.0-এর দুই ধাপই (Phase 1 ও Phase 2) আছে। দ্বিতীয় ধাপে যোগ হয়েছে:

- **গ্রুমিং ও বোর্ডিং**: বুকিং, গ্রুমার, কেনেলের ক্যালেন্ডার, আগে/পরের ছবি, দৈনিক যত্নের নোট, সেখান থেকেই ইনভয়েস
- **পয়েন্ট ও বার্ষিক মেম্বারশিপ**: পয়েন্ট শুরুতে বন্ধ; সেটিংসে হার দিলে চালু হয়
- **ক্লায়েন্ট অ্যাপ** (`/portal`): অনলাইন বুকিং, টিকার তারিখ, প্রেসক্রিপশন, বিল। ফোনে ব্রাউজার থেকে ইনস্টল করা যায়; Play Store বা App Store-এর অ্যাপ নয়
- **অনলাইন পেমেন্ট**: SSLCommerz, bKash, Nagad
- **একাধিক শাখা**: স্টক, ক্যাশ, অ্যাপয়েন্টমেন্ট ও ইনভয়েস শাখা অনুযায়ী আলাদা; ক্লায়েন্ট ও পেট এক

FastAPI · PostgreSQL · Redis/Celery · WeasyPrint · React + Tailwind

## Vercel-এ চালু করা

> Vercel-এর ফ্রি **Hobby** প্ল্যান শুধু ব্যক্তিগত/অ-বাণিজ্যিক কাজের জন্য। যাচাইয়ের জন্য চলবে, কিন্তু ক্লিনিকে ব্যবহার করতে **Pro** প্ল্যান লাগবে।

1. Vercel → **Add New → Project** থেকে এই রিপোজিটরি import করুন। **Root Directory** বদলাবেন না (`./` থাকবে)। **Framework Preset** হবে **Services**; অন্য কিছু (যেমন FastAPI) দেখালে Settings → Build and Deployment থেকে বদলে দিন, নইলে সাইটে `FUNCTION_INVOCATION_FAILED` আসে। বাকিটা `vercel.json` ও `Dockerfile.vercel` ঠিক করে দেয়।
2. প্রজেক্টের **Storage → Create Database → Neon** থেকে ডেটাবেস নিন, Region **Singapore**; তারপর প্রজেক্টে **Connect** করুন (Production)। `DATABASE_URL` নিজে থেকে বসে।
3. **Settings → Environment Variables**-এ যোগ করুন:

   | নাম | মান |
   |---|---|
   | `SECRET_KEY` | কমপক্ষে ৩২ অক্ষরের এলোমেলো লেখা |
   | `CRON_SECRET` | কমপক্ষে ১৬ অক্ষরের এলোমেলো লেখা |
   | `ADMIN_EMAIL` | আপনার লগইন ইমেইল |
   | `ADMIN_PASSWORD` | কমপক্ষে ১০ অক্ষর (ডেমো পাসওয়ার্ড চলবে না) |
   | `SUPER_ADMIN_EMAIL`, `SUPER_ADMIN_PASSWORD` | ঐচ্ছিক: সুপার অ্যাডমিনের লগইন; আগে থেকে কোনো সুপার অ্যাডমিন না থাকলে তৈরি হয় |

4. **Deployments → Redeploy**। কিছু বাদ পড়লে সাইট নিজেই বলে দেবে কোনটি, আর `SECRET_KEY` ও `CRON_SECRET`-এর জন্য তৈরি মান দেখাবে।
5. লগইন করে ২-ধাপ যাচাই চালু করুন। এরপর `ADMIN_PASSWORD` মুছে দিতে পারেন; সেটি শুধু প্রথম অ্যাডমিন বানাতে লাগে। `SECRET_KEY` আর বদলাবেন না, বদলালে সবাই লগআউট হবে।

VPS-এর তুলনায় পার্থক্য: রিমাইন্ডার দিনে একবার, সকাল ৯টা থেকে ১০টার মধ্যে যায় (UTC 03:00); একবারে ৪.৫ MB-এর বেশি আপলোড হয় না (বড় ছবি নিজে থেকে ছোট হয়, বড় PDF হয় না); ছবি ও রিপোর্ট ডেটাবেসে জমা হয়, `S3_BUCKET` দিলে সেখানে। প্রতিদিনের ব্যাকআপ শুধু `BACKUP_S3_BUCKET` দিলে চলে, মাসিক রিস্টোর টেস্ট চলে না। WhatsApp, SMS ও ইমেইলের নামগুলো `.env.example`-এ আছে, সেগুলোও Environment Variables-এ বসবে।

## নিজের সার্ভারে (VPS) চালু করা

দরকার: Ubuntu 24.04-এর একটি VPS (কমপক্ষে ২ GB RAM), এবং একটি ডোমেইন যার A রেকর্ড VPS-এর IP-তে পয়েন্ট করা। VPS-এর ফায়ারওয়ালে পোর্ট 22, 80 ও 443 খোলা রাখুন। VPS-এ `ssh root@আপনার-IP` দিয়ে ঢুকে একে একে চালান।

Docker ইনস্টল:

```bash
curl -fsSL https://get.docker.com | sh
```

কোড আনা ও সেটিংস ফাইল তৈরি (ডেটাবেস পাসওয়ার্ড ও `SECRET_KEY` নিজে থেকে তৈরি হয়; শুধু প্রথমবার চালাবেন):

```bash
git clone https://github.com/sumansaha-bd/crm-priyo-pet.git && cd crm-priyo-pet
```

```bash
cp -n .env.example .env && chmod 600 .env && sed -i "s/^DB_PASSWORD=$/DB_PASSWORD=$(openssl rand -hex 24)/; s/^SECRET_KEY=$/SECRET_KEY=$(openssl rand -hex 32)/" .env
```

নিজের ডোমেইন বসান (`crm.yourclinic.com`-এর জায়গায়):

```bash
sed -i "s/^DOMAIN=.*/DOMAIN=crm.yourclinic.com/" .env
```

চালু করুন (প্রথমবার কয়েক মিনিট লাগে):

```bash
docker compose up -d --build --wait
```

`.env` ফাইলের একটি কপি নিরাপদ জায়গায় রাখুন, GitHub-এ নয়।

প্রথম অ্যাডমিন তৈরি (পাসওয়ার্ড জিজ্ঞেস করবে):

```bash
docker compose exec api python -m app.seed admin you@example.com "আপনার নাম"
```

সুপার অ্যাডমিন (`/super` প্যানেল; অ্যাডমিনদের অ্যাকাউন্ট শুধু তিনিই তৈরি বা বদল করতে পারেন):

```bash
docker compose exec api python -m app.seed superadmin owner@example.com "মালিকের নাম"
```

`https://DOMAIN` খুলে লগইন করুন। অ্যাডমিনকে প্রথমেই ২-ধাপ যাচাই চালু করতে হবে। এরপর:

1. **সেটিংস**: ক্লিনিকের নাম, ঠিকানা, ফোন, লোগো, খোলার সময়, ম্যানেজারের ইমেইল।
2. **ইউজার**: ডাক্তার (রেজিস্ট্রেশন নং ও কমিশন সহ), রিসেপশন ও ম্যানেজার।
3. **ইনভেন্টরি**: পণ্য, সার্ভিস ও স্টক এন্ট্রি। **টিকা ও কৃমিনাশক → শিডিউল তালিকা**: ডোজের ব্যবধান।

কিছু না চললে লগ দেখুন:

```bash
docker compose ps && docker compose logs --tail 50 api caddy
```

নতুন ভার্সন বসাতে:

```bash
git pull && docker compose up -d --build --wait
```

## মেসেজ চালু করা

শুরুতে `MESSAGING_DRY_RUN=true`: মেসেজ লগে জমা হয়, কাউকে যায় না।

1. Meta Business-এ WhatsApp Cloud API নম্বর নিন। `.env`-এ `WA_*` বসান।
2. Webhook URL: `https://DOMAIN/api/webhooks/whatsapp`। `messages` ফিল্ড সাবস্ক্রাইব করুন (STOP ও ডেলিভারি স্ট্যাটাস এখান দিয়ে আসে)।
3. **সেটিংস → মেসেজের লেখা** অনুযায়ী টেমপ্লেট বানিয়ে Meta-র অনুমোদন নিন। `{client}`, `{pet}`… যে ক্রমে আসে সেই ক্রমে `{{1}}`, `{{2}}`… হবে।
4. ইমেইলের `SMTP_*` ও SMS গেটওয়ের `SMS_*` বসান। SMS গেটওয়ে HTTP POST form নেয় ধরে নেওয়া হয়েছে; ফিল্ডের নাম `.env`-এ বদলানো যায়।
5. `MESSAGING_DRY_RUN=false` করে `docker compose up -d` চালান। আগে নিজের নম্বরে পরীক্ষা করুন।

প্রতিদিন সকাল ৯টায় (ঢাকা) ৭ দিন ও ১ দিন আগের রিমাইন্ডার যায়।

## অনলাইন পেমেন্ট চালু করা

প্রতিটি গেটওয়ের জন্য আলাদা মার্চেন্ট অ্যাকাউন্ট লাগে। কী বসালেই সেই পদ্ধতি ক্লায়েন্টদের কাছে দেখা যায়; নামগুলো `.env.example`-এ আছে (Vercel-এ Environment Variables-এ বসবে)।

1. আগে স্যান্ডবক্সে পরীক্ষা করুন: `SSLCZ_URL=https://sandbox.sslcommerz.com`, `BKASH_URL=https://tokenized.sandbox.bka.sh/v1.2.0-beta`, আর Nagad-এর টেস্ট ঠিকানা তাদের কাছ থেকে নিন। কোডটি নকল গেটওয়ে দিয়ে পরীক্ষা করা; আসল অ্যাকাউন্টে এখনো পরীক্ষা হয়নি।
2. ইনভয়েসের পেজ থেকে **পেমেন্ট লিংক কপি** করে ক্লায়েন্টকে দিন, বা ক্লায়েন্ট অ্যাপ থেকেই দেবেন। গেটওয়ে নিশ্চিত করলে তবেই টাকা ইনভয়েসে যোগ হয়।
3. **ইনভয়েস → অনলাইন পেমেন্ট**-এ "দেখা দরকার" থাকলে টাকা এসেছে কিন্তু ইনভয়েসে বসেনি (যেমন একই বিল কাউন্টারেও দেওয়া হয়েছে)। ফেরত দেওয়া হয় গেটওয়ের নিজের প্যানেল থেকে।

## ক্লায়েন্ট অ্যাপে লগইন

SMS বা WhatsApp চালু থাকলে ক্লায়েন্ট ফোনে কোড পেয়ে লগইন করেন (WhatsApp-এ `priyo_login_code` নামে Authentication টেমপ্লেট লাগবে)। না থাকলে ক্লায়েন্টের পেজ থেকে **লগইন লিংক** তৈরি করে দিন। বুকিং করতে লগইন লাগে না।

## ব্যাকআপ

প্রতি রাত ২টায় ব্যাকআপ, ৩০ দিন সংরক্ষণ। প্রতি মাসের ১ তারিখে নিজে থেকে রিস্টোর টেস্ট হয়; ব্যর্থ হলে worker লগে (ও Sentry-তে) এরর আসে।
**`BACKUP_S3_BUCKET` সেট না করলে ব্যাকআপ একই সার্ভারে থাকে**, সার্ভার নষ্ট হলে তা-ও হারাবে। এটি সেট থাকলে ডেটাবেসের সাথে ছবি ও ল্যাব রিপোর্টও প্রতি রাতে `files/` ফোল্ডারে কপি হয়; ফেরত আনতে সেগুলো `/data/files`-এ রাখুন। `S3_BUCKET` দিলে ফাইল সরাসরি ক্লাউডেই থাকে, আলাদা কপি হয় না।

```bash
docker compose exec api python -m app.backup verify
```

আসল রিস্টোর (বর্তমান ডেটা মুছে যাবে; আগে `api worker beat` বন্ধ করুন):

```bash
docker compose run --rm api sh -c 'pg_restore --clean --if-exists --no-owner -d "$DATABASE_URL" /data/backups/FILE.dump'
```

## পুরোনো ডেটা আনা

কলামের তালিকা `backend/app/import_csv.py`-এর শুরুতে আছে। প্রথমে `--commit` ছাড়া চালালে শুধু ভুল দেখায়, কিছু সেভ হয় না। আনা ক্লায়েন্টদের মেসেজ সম্মতি **বন্ধ** থাকে; সম্মতি চেয়ে নিয়ে চালু করতে হবে।

```bash
docker compose run --rm -v "$PWD/old.csv:/tmp/old.csv:ro" api python -m app.import_csv /tmp/old.csv
```

## Development

Needs Python 3.13, Node 22, PostgreSQL 16+, Redis, and Pango (`libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0`). The database user must be a superuser or own the `pg_trgm` and `btree_gist` extensions.

```bash
cd backend && pip install -r requirements-dev.txt
export ENV=development REQUIRE_ADMIN_2FA=false TASKS_INLINE=true DATABASE_URL=postgresql://priyo:priyo@localhost:5432/priyo
python -m app.migrate && python -m app.seed demo && uvicorn app.main:app --reload
```

```bash
cd frontend && npm ci && npm run dev
```

Demo sign-in: `admin`, `manager`, `reception`, `doctor` or `doctor2` `@demo.local`, password `PriyoDemo#2026`. Never load demo data in production.

Tests create and drop their own database (`TEST_DATABASE_URL` sets the server):

```bash
cd backend && pytest -q
```

API docs: `/api/docs` on a running server, or `docs/openapi.json`. Schema: `backend/migrations/`.

### Where things are

| Path | What |
|---|---|
| `backend/app/security.py` | The whole role policy (`PERMS`), sessions, signed links |
| `backend/app/routers/` | One file per module |
| `backend/app/messaging.py`, `tasks.py` | Consent, fallback, schedule |
| `backend/app/rewards.py`, `gateways.py` | Points and membership rules; payment gateways |
| `frontend/src/pages/portal.tsx`, `backend/app/routers/portal.py` | Client app |
| `backend/app/pdf.py`, `templates/` | Prescription, consent form, invoice, receipt, reports |
| `backend/tests/test_acceptance.py` | Tests grouped by the acceptance checklist |
| `frontend/src/pages/` | Screens; `t('English', 'বাংলা')` holds both languages |

### Rules worth knowing

- Audit rows are written by database triggers, so no code path can skip them; update, delete and truncate are refused. A database superuser could still disable triggers, so guard the database password.
- Double booking is stopped by a row lock on the doctor and again by an exclusion constraint.
- Stock changes only through `inventory.move()`, which writes the batch and the ledger together. Expired batches are never sold.
- All revenue, commission and profit figures read the `sales_lines` view. Income is counted on the invoice date; returns count on the day they happen.
- Commission applies to services only, at the doctor's rate on the invoice date, after discount.
- Returned value first reduces what the client owes; only the rest is refunded.
- The branch of a request is set in `need()` as `app.branch_id`. New rows take it by default, and `sales_lines` and `product_stock` filter by it; empty means all branches and is only allowed on the dashboard and reports.
- Points are an append-only ledger. They follow money received, so a refund takes them back; what was paid with points is returned as points.
- Membership prices are worked out only on the server (`price_up`), for the preview and the invoice alike. A membership works once its invoice is fully paid.
- An online payment is recorded only after a server-to-server check, once, under the invoice lock. The browser's return address proves nothing.
- Client sign-ins use a different key from staff sessions, so neither works in place of the other.
- Only a super admin can create or change admin accounts (`only_super` in `routers/admin.py`); a super admin passes every check in `can()`.
- Managers can see invoices but not create them; doctors cannot see invoices or purchase prices. Change `PERMS` to alter this.
- The allergy check matches words in the allergy note against brand and generic names. It is an aid; it does not know every drug class.
