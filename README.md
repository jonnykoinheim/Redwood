# Redwood Funding Network

A self-hosted prospecting CRM for a small team. Built with Python (Django), with no Google or Microsoft accounts needed. You issue each person a username and password.

## How it works

| Tab | Who sees it | What happens there |
|---|---|---|
| **Dashboard** | Everyone | Key numbers, upcoming appointments, pipeline and a live team activity feed. |
| **New Leads** | Admin, Follow-up | Upload CSV or Excel lists. Call each prospect and mark **Not Interested**, **Disconnected**, **Other Reason** or **Appointment Set**. Appointment Set asks for a date, time, consultant and notes, then puts it on the calendar. |
| **Company Calendar** | Everyone | Month view of every appointment. Click one to open it. When a consultant saves call notes, the prospect moves to **Working**. |
| **Working** | Admin, AI Consultant | Prospects being pitched. Open the file to add notes, or **Mark sale**: pick the package, log the amount. |
| **Clients** | Admin, AI Consultant | Searchable client database (name, phone, email, company, package). Each client file keeps the full history, from the first call to the final payment. |
| **Collecting** | Admin, AI Consultant | Every sale waiting on payment, with notes and **Mark collected**. Collected items stay on the client's file. |
| **Team Chat** | Everyone | Chat between workers. **#general** is a whole-team channel; click any teammate under **Start a chat** for a private one-to-one conversation. Admins can add more channels with **New channel**. |

Changes show up for everyone within about 5 seconds, without refreshing. If someone is in the middle of typing, they get a "New updates" notice instead, so nothing they're writing gets wiped.

**Team Chat details:** new messages appear within a few seconds. Unread counts show on the **Team Chat** tab and next to each conversation, and a pop-up shows new messages while you're on other pages. Press Enter to send, Shift+Enter for a new line. Direct messages are private to the two people in them on the chat screens. Admins can still see and delete any message under **Team & packages → Chat messages**, for moderation. Chat works with the same setup as the rest of the app, so there's nothing extra to deploy.

To change which role sees which tab, edit the table in `crm/roles.py`.

**Packages and prices:** three placeholder packages are created automatically. Sign in as admin, click **Team & packages** at the bottom left, then **Packages**, to rename them, set prices or add more. When a consultant picks a package with a price, the sale amount fills in automatically, and they can still change it.

---

## Try it on your own computer (5 minutes)

You need Python 3.11 or newer.

```bash
cd redwood-funding-network
python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo         # optional sample data
python manage.py runserver
```

Open http://127.0.0.1:8000 and sign in as `jonny`, `followup`, `consultant1` or `consultant2`. The demo password is `demo-pass-123`. Use `sample_leads.csv` to try an upload.

Locally it uses a SQLite file (`db.sqlite3`). Delete that file to start fresh. **Don't run `seed_demo` on the live server.**

---

## Creating logins

**From the app (easiest):** sign in as admin, then **Team & packages → Users → Add user**. Set the username, name, role and password. To reset someone's password, open their user and click the "this form" link under Password. To remove someone, untick **Active**. That keeps their history.

**From the server's command line:**

```bash
python manage.py create_crm_user jonny      --role admin      --name "Jonny"
python manage.py create_crm_user sam        --role followup   --name "Sam Smith"
python manage.py create_crm_user alex       --role consultant --name "Alex Jones"
python manage.py create_crm_user taylor     --role consultant --name "Taylor Lee"
```

It asks for each password. Passwords must be at least 10 characters. Running it again for an existing username resets that person's password and role. Users can change their own password from the **Password** link.

Roles: `admin` (everything, including Team & packages), `followup` (Dashboard, New Leads, Calendar), `consultant` (Dashboard, Calendar, Working, Clients, Collecting).

---

## Putting it online

Pick one. Render is the least work. A VPS is cheaper and gives you full control.

### Option A: Render (no server to manage)

Render runs the app and the Postgres database for you, with HTTPS included. At the time of writing that's roughly $7/month for the web service plus about $6/month for the database. Check render.com/pricing for current prices.

1. Put these files in a private GitHub repository (Render deploys from Git). The repository's top level must look exactly like this, with the folders included:

   ```
   .python-version   README.md   build.sh   manage.py   render.yaml   requirements.txt   sample_leads.csv
   config/           (__init__.py, settings.py, urls.py, wsgi.py)
   crm/              (models.py, views.py … plus the management/, migrations/, static/ and templates/ folders)
   deploy/
   ```

   On github.com, use **Add file → Upload files** and drag in the *contents* of the unzipped `redwood-funding-network` folder, folders and all (selecting only the loose files leaves `config/` and `crm/` behind). Afterwards, check that `config` and `crm` show up as folders in the repository.
2. In Render, choose **New → Blueprint** and select the repository. It reads `render.yaml` and creates the web service and the database, with a random `SECRET_KEY`. If you already made the service, open the Blueprint and click **Sync** (or **Manual Deploy**) after pushing changes. If you set the web service up by hand instead, use Build Command `bash build.sh`, Start Command `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT`, and add `SECRET_KEY`, `DATABASE_URL` and `TIME_ZONE` under Environment.
3. `TIME_ZONE` is preset to `America/Phoenix` (Arizona). Change it only if your team moves, for example to `America/Denver` or `America/Los_Angeles`.
4. When the deploy finishes, open the web service's **Shell** tab and create your admin login:
   `python manage.py create_crm_user jonny --role admin --name "Jonny"`
5. Visit the `https://redwood-funding-network-xxxx.onrender.com` address, sign in and create the other users.

**Your own web address:** add it under the service's **Settings → Custom Domains**, then add environment variables `ALLOWED_HOSTS=crm.yourcompany.com` and `CSRF_TRUSTED_ORIGINS=https://crm.yourcompany.com`.

Paid Render Postgres plans include daily backups.

### Option B: Your own small server (DigitalOcean, Linode, Hetzner and similar, about $6–12/month)

These steps use Ubuntu 24.04 and a domain name, such as `crm.yourcompany.com`, pointed at the server's IP address (an "A record" at your domain registrar).

```bash
# 1. As root on the new server: packages, firewall, app user
apt update && apt -y upgrade
apt -y install python3-venv python3-pip postgresql caddy ufw
ufw allow OpenSSH && ufw allow 80 && ufw allow 443 && ufw --force enable
adduser --system --group --home /opt/redwood-funding-network crm

# 2. Database
sudo -u postgres psql -c "CREATE USER crm WITH PASSWORD 'pick-a-strong-db-password';"
sudo -u postgres psql -c "CREATE DATABASE crm OWNER crm;"

# 3. Copy this folder to /opt/redwood-funding-network (from your computer):
#    scp -r redwood-funding-network/* redwood-funding-network/.env.example root@SERVER_IP:/opt/redwood-funding-network/
cd /opt/redwood-funding-network
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 4. Settings: copy the example and edit it
cp .env.example .env
python3 -c "import secrets; print(secrets.token_urlsafe(50))"   # paste as SECRET_KEY
nano .env      # set SECRET_KEY, ALLOWED_HOSTS, CSRF_TRUSTED_ORIGINS, DATABASE_URL, TIME_ZONE
chown -R crm:crm /opt/redwood-funding-network && chmod 600 .env

# 5. Set up the database and static files
set -a; . ./.env; set +a
sudo -E -u crm .venv/bin/python manage.py migrate
sudo -E -u crm .venv/bin/python manage.py collectstatic --no-input
sudo -E -u crm .venv/bin/python manage.py create_crm_user jonny --role admin --name "Jonny"

# 6. Run it as a service, with Caddy in front for automatic HTTPS
cp deploy/redwood-funding-network.service /etc/systemd/system/
systemctl daemon-reload && systemctl enable --now redwood-funding-network
cp deploy/Caddyfile /etc/caddy/Caddyfile && nano /etc/caddy/Caddyfile   # put your domain in
systemctl reload caddy
```

Visit `https://crm.yourcompany.com` and sign in.

**Backups:** run `crontab -e` as root and add `0 2 * * * /opt/redwood-funding-network/deploy/backup.sh`. That keeps 30 days of nightly database dumps in `/var/backups/crm`. Copy them off the server now and then, or turn on your provider's snapshot backups (about $1–2/month).

**Updating the app later:** copy the new files over, then run:

```bash
cd /opt/redwood-funding-network && set -a; . ./.env; set +a
sudo -E -u crm .venv/bin/pip install -r requirements.txt
sudo -E -u crm .venv/bin/python manage.py migrate
sudo -E -u crm .venv/bin/python manage.py collectstatic --no-input
systemctl restart redwood-funding-network
```

**If something's wrong:** `journalctl -u redwood-funding-network -n 100` shows the app's recent errors.

---

## Upload format

The first row must be column headers. These are recognized automatically (case and spacing don't matter):

- **Name:** `First Name` + `Last Name`, or a single `Name` / `Full Name` / `Contact` column
- **Phone:** `Phone`, `Phone Number`, `Mobile`, `Cell`, `Telephone`
- **Email:** `Email`, `Email Address`
- **Company:** `Company`, `Business`, `Organization`

Every other column (Source, Best Time, City…) is kept and shown on the lead. Phone numbers are formatted as (555) 123-4567. With "Skip phone numbers already in the system" ticked, people already in the CRM aren't added twice.

## Project layout

```
config/            Django settings and URLs (settings read from environment variables)
crm/models.py      Leads, appointments, clients, sales, collections, notes/history, packages, chat
crm/views.py       All the screens and actions
crm/chat.py        Team chat: channels, direct messages, unread counts
crm/roles.py       Which role sees which tab
crm/importer.py    CSV / Excel upload parsing
crm/templates/     HTML pages
crm/static/crm/    Styles (app.css), live-update script (app.js), chat script (chat.js)
crm/tests.py       End-to-end workflow tests:  python manage.py test crm
deploy/            systemd service, Caddy config, backup script for a VPS
render.yaml        Render blueprint
```
