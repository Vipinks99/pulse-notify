# PulseNotify

Flight price alert backend: Django REST Framework, Celery, Redis and PostgreSQL.

## Setup

Requires Python 3.10+ and Docker.

```bash
python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env              # then set SECRET_KEY and POSTGRES_PASSWORD
docker compose up -d              # PostgreSQL and Redis
python manage.py migrate
```

## Run

Three processes, each in its own terminal with the virtual environment active:

```bash
python manage.py runserver
celery -A pulsenotify worker --loglevel=info    # Windows: add --pool=solo
celery -A pulsenotify beat --loglevel=info
```

Beat queues `check_prices` every 60 seconds. The worker runs it, and runs
`send_notification` for each alert whose threshold is met.

## Tests

PostgreSQL must be running.

```bash
python manage.py test
```

## Postman

Import `PulseNotify.postman_collection.json` and run the whole collection in
order, with all three processes running. Request 12 needs an admin user that
matches the collection's `admin_username` and `admin_password` variables:

```bash
python manage.py shell -c "from django.contrib.auth.models import User; u = User.objects.create_user('pulseadmin', 'admin@example.com', 'adminpass123'); u.profile.role = 'admin'; u.profile.save()"
```

Request 13 creates an alert that always meets its threshold and waits up to 75
seconds for Celery to trigger it. To see the row in PGAdmin, run
`SELECT * FROM pulse_notificationlog ORDER BY notified_at DESC;`
