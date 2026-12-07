# BlogHub

BlogHub is a text-first social publishing platform built with Flask and SQLite.

## Features

- Username/password and email OTP login
- Text-only posts with comments and likes
- Personal profiles and follow/unfollow relationships
- Personalized home feed and community explore page
- Persistent direct messages with Socket.IO real-time delivery
- Peer-to-peer voice and video calls using WebRTC

## Setup

```powershell
cd bloghub
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
python app.py
```

Open `http://127.0.0.1:5000`.

## Email OTP

Set `MAIL_SERVER`, `MAIL_PORT`, `MAIL_USE_TLS`, `MAIL_USERNAME`, and `MAIL_PASSWORD` in `.env`.
Without SMTP credentials, OTP codes are printed in the server log and shown temporarily in the UI.

## Calls

Calls use browser WebRTC. STUN is used for basic NAT traversal; production deployments behind restrictive networks should add TURN credentials.

## Deployment

The repository includes `render.yaml` and a production Gunicorn entrypoint. Connect the GitHub repository to Render, provision the included PostgreSQL database, and set `SECRET_KEY` plus optional SMTP variables.
