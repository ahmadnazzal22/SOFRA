# 🍽️ سُـفـرة — SOFRA
### A smarter way to discover food, order, and deliver.

<p align="center">
  <strong>من أول اختيارك… لحد ما توصلك سفرتك.</strong>
  <br/>
  <em>Discover. Order. Enjoy.</em>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white" />
  <img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" />
  <img src="https://img.shields.io/badge/Dart-0175C2?style=for-the-badge&logo=dart&logoColor=white" />
  <img src="https://img.shields.io/badge/Next.js-000000?style=for-the-badge&logo=next.js&logoColor=white" />
  <img src="https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white" />
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" />
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Platform-Food%20%26%20Delivery-c89b3c?style=flat-square" />
  <img src="https://img.shields.io/badge/Languages-Arabic%20%7C%20English-2d6a4f?style=flat-square" />
  <img src="https://img.shields.io/badge/Origin-Jordan-000000?style=flat-square" />
</p>

---

## ✨ More than ordering food

**SOFRA** is a food ordering and delivery platform designed to bring customers, restaurants, couriers, and administrators together in one connected experience.

Built with a focus on simplicity, clear workflows, and a conversation-first customer experience.

Whether you're choosing your next meal, managing restaurant orders, coordinating deliveries, or overseeing the platform — SOFRA brings the experience together.

## 🧡 One platform. Four experiences.

| Experience | What it offers |
|---|---|
| 🍔 **Customer** | Discover restaurants, explore menus, and place orders. |
| 🏪 **Restaurant** | Manage incoming orders and restaurant operations. |
| 🛵 **Courier** | Access delivery workflows and order information. |
| ⚙️ **Administration** | Manage platform operations and oversee activity. |

## 🌟 Designed around the experience

- **Simple discovery** — explore food and restaurant options.
- **Conversation-first ordering** — a chat-oriented way to interact with the platform.
- **Arabic & English** — designed for bilingual experiences.
- **Connected workflows** — customer, restaurant, courier, and administration experiences.
- **Modern interface** — a focused design that keeps essential actions easy to find.
- **Structured backend** — APIs and data services supporting the platform.

## 🧩 Technology

| Layer | Technologies |
|---|---|
| Web application | Next.js, React, TypeScript |
| Backend API | Python, FastAPI |
| Mobile application | Flutter, Dart |
| Database | PostgreSQL, PostGIS |
| Mapping | MapLibre |
| Testing | Pytest, Flutter tests, Playwright |

## 🏗️ Architecture

```mermaid
flowchart TD
    C[Customer Web] --> W[Next.js Application]
    R[Restaurant Web] --> W
    A[Admin Web] --> W
    W --> API[FastAPI Backend]
    D[Courier App] --> API
    API --> DB[(PostgreSQL)]
    API --> MAP[Mapping Services]
```

## 🔌 Integration status

SOFRA is being developed with a clear distinction between implemented functionality and integrations that still require configuration or real-world validation.

| Integration | Current status |
|---|---|
| Core application and APIs | Implemented; ongoing validation |
| Google sign-in | Disabled |
| PayTabs payments | Not enabled for live payments |
| WhatsApp messaging | Mock/testing only |
| Push notifications | Not fully configured |
| Maps | MapLibre integration; provider configuration may be required |
| Physical-device GPS | Real-device validation pending |
| Background location | Not yet implemented |

## 🚀 Getting started

### Requirements

- Node.js
- Python
- PostgreSQL
- Flutter SDK (for the courier mobile application)

### Run locally

The exact commands and environment variables depend on the project configuration. Start by reviewing the setup documentation and the relevant application directories.

1. Clone the repository.
2. Install the web and backend dependencies.
3. Configure the local development environment.
4. Prepare the development database.
5. Start the backend and web application.
6. Run the tests before making changes.

**Important:** Never commit environment files, passwords, API keys, or private credentials.

## 🧪 Testing

The project includes automated tests for backend services, assistant behavior, and application functionality.

Run the relevant test suites in your local environment and review any skipped or blocked tests before treating a feature as verified.

## 📁 Project structure

```text
SOFRA/
├── app/                 # Web application routes
├── components/          # Shared UI components
├── lib/                 # Shared utilities and application logic
├── backend/             # FastAPI backend and services
├── mobile/              # Mobile application, if present
├── tests/               # Automated tests
├── docs/                # Project documentation
└── README.md
```

*Directory names may vary as the project evolves.*

## 🔐 Development principles

- Keep customer and operational workflows clear.
- Protect credentials and sensitive information.
- Validate integrations before enabling live services.
- Keep test and production environments separate.
- Prefer reliable, maintainable solutions over unnecessary complexity.

---

## 👨‍💻 Project

**SOFRA — سُفرة**

Created by **Ahmad Nazzal**

[GitHub Profile](https://github.com/ahmadnazzal22) · [SOFRA Repository](https://github.com/ahmadnazzal22/SOFRA)

<p align="center">
  <strong>سُـفـرة — SOFRA</strong>
  <br/>
  <em>Good food. Better experiences.</em>
  <br/><br/>
  Made with care in Jordan 🇯🇴
</p>
