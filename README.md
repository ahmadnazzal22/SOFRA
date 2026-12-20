# SOFRA — WhatsApp-Based Authentication Platform

SOFRA is an authentication and authorization platform built with **Next.js 16** (frontend) and **FastAPI** (backend), using **PostgreSQL** for data storage and **WAHA (WhatsApp HTTP API)** for OTP delivery via WhatsApp.

## 📋 Features

### Customer Authentication
- **Phone + Password Login**: Customers authenticate with E.164 phone numbers and Argon2id-hashed passwords.
- **Forgot Password / Password Recovery**: Phone → WhatsApp OTP → new password flow with rate limiting and generic error messages.
- **Session Management**: Access tokens (120s TTL) and refresh tokens with revocation support.

### Staff Authentication (Admin/Courier/Staff)
- **Username + Password Login**: Staff members authenticate with username and password.
- **Admin MFA**: Multi-factor authentication enrollment and verification for admin accounts.
- **Admin User Provisioning**: Create new admin users through a protected API endpoint.
- **Emergency Admin Password Recovery**: CLI-based password recovery for the sole admin account.

### Security
- **Argon2id password hashing** with configurable cost parameters.
- **HMAC-based OTP codes** with single-use, expiry, and rate limiting.
- **JWT access tokens** with short TTL and refresh token rotation.
- **Audit logging** for all authentication events.
- **No secrets in code**: All API keys and secrets loaded from environment variables.

## 🏗️ Architecture

```
┌─────────────┐      HTTP/JSON      ┌──────────────┐
│   Frontend  │ ◄──────────────────► │   Backend    │
│  (Next.js)  │      Port 3102      │ (FastAPI)    │
└─────────────┘      Port 8002      └──────┬───────┘
                                           │
                                  WhatsApp OTP
                                           │
                                    ┌──────▼──────┐
                                    │   WAHA      │
                                    │ (GOWS)      │
                                    │ Port 3100   │
                                    └─────────────┘
```

### Tech Stack
- **Frontend**: Next.js 16, React 19, Tailwind CSS, TypeScript, Arabic (RTL) support
- **Backend**: FastAPI, Python 3.14, SQLAlchemy, Alembic, PostgreSQL
- **Authentication**: JWT (HS256), Argon2id, HMAC-based OTP
- **WhatsApp Gateway**: WAHA (WhatsApp HTTP API) with GOWS engine
- **Database**: PostgreSQL with Alembic migrations

## 📁 Project Structure

```
SOFRA/
├── app/                          # Next.js frontend (App Router)
│   ├── page.tsx                  # Landing page
│   ├── signin/                   # Customer login page
│   ├── customer/                 # Customer dashboard
│   ├── forgot-password/          # Password recovery flow
│   ├── globals.css               # Global styles
│   ├── layout.tsx                # Root layout
│   └── favicon.ico
├── backend/                      # FastAPI backend
│   ├── app/
│   │   ├── api/
│   │   │   ├── routes/
│   │   │   │   ├── auth.py       # Auth routes (login, register, OTP, password recovery)
│   │   │   │   └── admin.py      # Admin routes (user provisioning, etc.)
│   │   │   └── deps.py           # Dependencies (DB, auth settings, current user)
│   │   ├── core/
│   │   │   ├── auth_settings.py  # Authentication settings from env
│   │   │   └── config.py         # Database URL configuration
│   │   ├── db/
│   │   │   ├── base.py           # SQLAlchemy base
│   │   │   └── session.py        # Database engine and session
│   │   ├── models/
│   │   │   ├── identity.py       # User, Role models
│   │   │   ├── authentication.py # PhoneVerificationCode, Admin MFA models
│   │   │   └── stores.py         # Store membership models
│   │   ├── schemas/
│   │   │   └── auth.py           # Pydantic request/response schemas
│   │   ├── services/
│   │   │   ├── auth.py           # Core authentication logic
│   │   │   ├── mfa.py            # Admin MFA service
│   │   │   ├── otp.py            # OTP generation, verification, rate limiting
│   │   │   ├── password.py       # Argon2id password hashing
│   │   │   ├── phone.py          # Phone number normalization
│   │   │   ├── whatsapp.py       # WhatsApp OTP delivery via WAHA
│   │   │   ├── sessions.py       # Session management
│   │   │   ├── tokens.py         # JWT access/refresh tokens
│   │   │   ├── refresh.py        # Refresh token rotation
│   │   │   ├── audit.py          # Audit event logging
│   │   │   ├── invitations.py    # Invitation OTP flow
│   │   │   └── password.py       # Password reset service
│   │   └── main.py               # FastAPI application entry point
│   ├── migrations/               # Alembic database migrations
│   ├── scripts/
│   │   ├── bootstrap_admin.py    # Initial admin bootstrap CLI
│   │   └── recover_admin.py      # Emergency admin password recovery CLI
│   ├── tests/
│   │   ├── test_whatsapp_provider.py   # WhatsApp provider unit tests
│   │   ├── test_password_recovery.py   # Password recovery tests
│   │   ├── test_auth_services.py       # Auth service tests
│   │   ├── test_auth_e2e.py            # End-to-end auth tests
│   │   └── test_auth_models.py         # Auth model tests
│   ├── .env.example              # Environment variables template
│   └── pyproject.toml            # Python project configuration
├── README.md                     # This file
└── .gitignore                    # Git ignore rules
```

## 🚀 Quick Start

### Prerequisites
- **Node.js** 18+ and **npm**
- **Python** 3.12+ and **pip**
- **PostgreSQL** 14+ (or use the provided Docker setup)
- **WAHA** (WhatsApp HTTP API) instance for OTP delivery

### Backend Setup

```powershell
# From the backend directory
cd backend

# Create virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements.txt

# Copy environment template
copy .env.example .env
# Edit .env with your actual values (secrets are NOT committed)

# Run database migrations
alembic upgrade head

# Start the server
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8002
```

The backend health endpoint: `http://127.0.0.1:8002/health`

### Frontend Setup

```powershell
# From the project root
npm install

# Start development server
npm run dev
```

The frontend runs on `http://127.0.0.1:3102`

### Environment Variables

Create a `.env` file in the `backend/` directory (see `.env.example`):

| Variable | Description | Required |
|----------|-------------|----------|
| `DATABASE_URL` | PostgreSQL connection string | Yes |
| `AUTH_JWT_SIGNING_SECRET` | JWT signing secret (min 32 bytes) | Yes |
| `AUTH_OTP_HMAC_SECRET` | OTP HMAC secret (min 32 bytes, different from JWT secret) | Yes |
| `AUTH_WHATSAPP_ENABLED` | Enable WhatsApp OTP delivery | No (default: false) |
| `AUTH_WHATSAPP_API_URL` | WAHA API base URL | No |
| `AUTH_WHATSAPP_API_KEY` | WAHA API key | No |
| `AUTH_WHATSAPP_SESSION` | WAHA session name | No |

**Note**: `.env` files are gitignored. Only `.env.example` is committed.

## 🔐 API Endpoints

### Authentication
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/auth/register` | Customer registration (sends OTP via WhatsApp) |
| `POST` | `/auth/login` | Customer login (phone + password) |
| `POST` | `/auth/verify-phone` | Verify phone with OTP code |
| `POST` | `/auth/resend-otp` | Resend OTP code |
| `POST` | `/auth/forgot-password` | Request password reset OTP |
| `POST` | `/auth/reset-password` | Reset password with OTP |
| `POST` | `/auth/logout` | Logout current session |
| `POST` | `/auth/logout-all` | Logout all sessions |
| `GET` | `/auth/me` | Get current user profile |
| `POST` | `/auth/refresh` | Refresh access token |

### Staff/Admin
| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/auth/staff/login` | Staff login (username + password) |
| `POST` | `/auth/staff/mfa-verify` | Verify staff MFA challenge |
| `POST` | `/auth/admin/provision` | Provision new admin user |
| `POST` | `/admin/users` | Create admin user |

## 🧪 Testing

Run backend tests against `sofra_test` database:

```powershell
cd backend
pytest tests/ -v
```

### Test Coverage
- `test_whatsapp_provider.py` — WhatsApp OTP provider (8 tests)
- `test_password_recovery.py` — Customer password recovery (17 tests)
- `test_auth_services.py` — Authentication services
- `test_auth_e2e.py` — End-to-end authentication
- `test_auth_models.py` — Authentication models
- `test_security_recovery.py` — Admin emergency recovery security

## 🗄️ Database Migrations

```powershell
cd backend

# Create a new migration
alembic revision --autogenerate -m "description"

# Apply migrations
alembic upgrade head

# Check migration status
alembic current
```

## 🛡️ Security Notes

- **Never commit `.env` files** containing real secrets.
- **`AUTH_JWT_SIGNING_SECRET`** and **`AUTH_OTP_HMAC_SECRET`** must be different and at least 32 bytes each.
- **`AUTH_WHATSAPP_API_KEY`** is loaded from environment only, never hardcoded.
- Test accounts and credentials must never be committed to the repository.

## 📄 License

Private project — all rights reserved.
