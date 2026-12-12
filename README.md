# Express Salon POS

A point-of-sale web app for a hair and nails salon in Nairobi. Staff open a ticket per customer, add services and stylists, take cash or M-Pesa, and close the ticket. The owner sees daily takings and what each stylist is owed.

**Status:** working MVP, preparing a pilot at one salon.

## Features
- Tickets with services, stylists and the price actually charged (void with a reason, never delete)
- Cash and M-Pesa (Daraja STK Push) on the same ticket, with a review screen for payments that don't match
- Stylist commission, end-of-day payouts, daily report and charts
- Owner, receptionist and stylist roles, enforced on the server

## Stack
Python 3.13, Django 6, SQLite, django-axes, WhiteNoise. Plain HTML and CSS.

## Run it (Windows PowerShell)
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```
Create a `.env` file (never commit it) with `DJANGO_DEBUG=True`, `DJANGO_ALLOWED_HOSTS=127.0.0.1,localhost`, the secret key and the Daraja credentials. See `config/settings.py` for the names.

The public page is at `/` and the staff app at `/app/`.

## Tests
```powershell
python manage.py test
```

## Licence
All rights reserved.
