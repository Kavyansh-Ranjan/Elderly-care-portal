# ElderEase – Elderly Care & Assistance Portal
### Final MVP (Minimum Viable Product)

CareConnect is an elderly care and assistance portal designed to simplify daily care coordination and help elderly individuals independently manage their everyday needs. The platform provides a centralized interface for managing medicine schedules, appointments, daily well-being check-ins, emergency contacts, and assistance requests.

The Final MVP focuses on delivering a functional and accessible experience for the **Elderly Person role**, with an emphasis on simplicity, usability, security, and reliable information management.

## Features

- **Secure Authentication:** Elderly user login with password hashing and secure session management.
- **Personal Dashboard:** Centralized overview of important information and daily activities.
- **Daily Well-being Check-in:** Record daily health-related status as WELL or NOT WELL.
- **Medicine Management:** Add, view, and manage medicines and their schedules.
- **Appointment Management:** Organize and maintain personal appointment details.
- **Emergency Contacts:** Store important contacts with a direct call action.
- **Help Requests:** Request assistance with groceries, transportation, companionship, home help, and technology support.
- **Notifications:** Access relevant reminders and application updates.
- **Profile Management:** View and update personal profile information.

### New: Health, Reminders & Emergency

- **Quarterly Health Checkups:** Every new elderly account gets a *Quarterly full-body checkup* (every 3 months). Add more (eye, dental, BP & sugar ...), choose 1/3/6/12-month intervals, and press **Done today** to roll the next due date forward automatically. Reminders arrive in-app and by email **14 days, 7 days and 1 day before**, then **weekly while overdue** (family is told when a checkup is overdue).
- **Automated Email, Twice a Day:** A morning and an evening email with today's medicine times, appointments in the next 24 hours, checkups that are due, and a check-in nudge. Each email is sent at most once per slot per day (retry-safe); failed sends are retried on the next run. Elderly users can switch emails off in *Profile > Reminders*.
- **Emergency SOS Alert:** A large red **SOS** button on every page for elderly users (with a confirmation step). It instantly notifies all approved family members (in-app + email) and every emergency contact that has an email address. Location is attached afterwards if the browser allows it, so it can never delay the alert. Family can **acknowledge** ("I am responding") and **resolve**; the elderly person can mark themselves **safe** or cancel a **false alarm**. A second press within 10 minutes reuses the live alert instead of spamming people.
- **Escalation:** An alert nobody acknowledges within `ALERT_ESCALATION_MINUTES` (default 10) is re-sent to family and contacts and flagged to the admin.
- **Gentle missed check-in notice:** If an elderly user has not checked in by the evening run, family get a calm message that says *this may not be an emergency*. A missing check-in is still never treated as danger.
- **Admin visibility:** Emergency alerts and an email delivery log (status only, no message bodies) on the admin dashboard.

## Configuration

Copy `.env.example` to `.env`.

| Variable | Purpose | Default |
|---|---|---|
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_SECURITY` | Outgoing email. **If `SMTP_HOST` is empty, emails are only logged (nothing is sent).** | log-only, 587, starttls |
| `SMTP_FROM` | Sender address | `CareConnect <no-reply@example.com>` |
| `APP_BASE_URL` | Adds links to emails | none |
| `CRON_SECRET` | Required by `/internal/reminders` and `/internal/escalate` | none (endpoints disabled) |
| `EMERGENCY_NUMBER` | Number shown on screen and in emails | `112` |
| `ALERT_ESCALATION_MINUTES` | When an unanswered SOS is re-sent | `10` |
| `MORNING_HOUR`, `EVENING_HOUR` | Local hours used by `slot=auto` | `8`, `19` |

### Scheduling the reminder emails

`vercel.json` runs two crons per day (times are **UTC**; the defaults are 07:00 and 19:00 India time):

| Cron | Endpoint | Default UTC | India (IST) |
|---|---|---|---|
| Morning | `/internal/reminders?slot=morning` | 01:30 | 07:00 |
| Evening | `/internal/reminders?slot=evening` | 13:30 | 19:00 |

Change the schedules if your users are in another time zone. Fixed slots email everyone at the same moment. If you can run an **hourly** job (Vercel Pro or any external scheduler), call `/internal/reminders?slot=auto` instead and each person gets their emails in their *own* local `MORNING_HOUR` / `EVENING_HOUR`. `slot=none` only creates in-app notifications.

Vercel Hobby plans allow two crons that each run once a day (which is what this uses) and may fire any time within the scheduled hour. SOS escalation needs a frequent trigger: ping `GET /internal/escalate` with the header `Authorization: Bearer <CRON_SECRET>` every 5 minutes from an external scheduler (Vercel Pro cron, cron-job.org, GitHub Actions ...). Without it, unanswered alerts are still escalated whenever the reminder cron runs.

### Database migration

Existing databases: `alembic upgrade head` (adds 4 tables and the optional email column on emergency contacts; no data is changed).

## New API endpoints

| Endpoint | Who | Purpose |
|---|---|---|
| `GET/POST /checkups`, `PATCH/DELETE /checkups/{id}`, `POST /checkups/{id}/done` | Elderly | Manage recurring checkups |
| `GET/PUT /reminder-settings` | Elderly | Email preferences |
| `POST /emergency/sos`, `POST /emergency/alerts/{id}/location` | Elderly | Raise an alert / attach location |
| `GET /emergency/alerts` | Elderly, connected family, admin | List alerts |
| `POST /emergency/alerts/{id}/acknowledge` | Connected family | "I am responding" |
| `POST /emergency/alerts/{id}/resolve` | Elderly, connected family | Resolve |
| `POST /emergency/alerts/{id}/cancel` | Elderly | False alarm |
| `GET /admin/emails` | Admin | Email delivery log |
| `GET /internal/reminders?slot=...`, `GET /internal/escalate` | Cron | Scheduled jobs |

## Technology Stack

| Component | Technology |
|---|---|
| Backend | Python, FastAPI |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Data Validation | Pydantic |
| Frontend | Jinja2, HTML, CSS, JavaScript |
| Authentication | JWT-based authentication |
| Password Security | bcrypt hashing |
| Session Management | HttpOnly Cookie |

## Demo Credentials

The following synthetic credentials can be used to explore the application:

- **Email:** `elder@example.com`
- **Password:** `Demo12345!`

*Note: Change demonstration credentials before any production deployment.*

## Installation and Setup

### Prerequisites

- Python 3.10+
- PostgreSQL
- pip

### Steps

1. Clone the repository:

   ```bash
   git clone <repository-url>
   cd <project-folder>
   ```

2. Create and activate a virtual environment:

   ```bash
   python -m venv .venv
   ```

   **Windows:**
   ```bash
   .venv\Scripts\activate
   ```

   **Linux/macOS:**
   ```bash
   source .venv/bin/activate
   ```

3. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

4. Configure environment variables by copying `.env.example` to `.env` and setting the required database connection and secret key.

5. Initialize the demo account and required data:

   ```bash
   python -m scripts.seed
   ```

6. Start the application:

   ```bash
   uvicorn index:app --reload
   ```

7. Open the application:

   ```text
   http://127.0.0.1:8000/login
   ```

## Accessibility and User Experience

CareConnect is designed with elderly users as its primary audience. Its interface emphasizes:

- Large, readable text and clearly identifiable buttons.
- High-contrast visual elements.
- Simple navigation and accessible form labels.
- Visible keyboard focus indicators.
- Text and icons alongside status indicators.
- Responsive layouts for different screen sizes.

## Current MVP Scope

- The current release delivers the core elderly-user as the intended user for this application.
- The other users such as family and volunteer users for assistance to the elderly user. 
- The current release has user logins and registrations for family and volunteer users.
- The family members can request the connection the elderly-user and a notification will be sent to the elderly-user.
- The elderly user can accept or decline the family connection.
- The elderly-user can request for help through the Help Request option, a notification will be sent to the volunteer with the details for the help request.
- There is only one admin user which tracks all the user activities and can deactivate any user account in case of any mischief.

## Disclaimer

CareConnect is a care coordination and reminder application. It is **not a medical device or an emergency-response service**. Daily well-being check-ins do not constitute medical assessments, and the application does not provide emergency dispatch or medical intervention.

The SOS feature is a **best-effort** way to tell the people you chose. It depends on email delivery, internet access and someone reading the message, and it **does not contact police, ambulance or any emergency service**. In danger, always call your local emergency number (112 in India) first. Checkup reminders are not medical advice; follow your own doctor's guidance on how often to be examined.

---

**Project:** CareConnect – Elderly Care & Assistance Portal  
**Release:** Final MVP  
**Project Type:** Academic Community Project  
**Primary User:** Elderly Person
