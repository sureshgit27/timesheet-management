# Timesheet Management System

Full-stack workforce timesheet management application
with role-based access control, project tracking,
weekly timesheets, approvals and reporting.

## Technology Stack

- React, Vite, Tailwind CSS
- FastAPI, Python, SQLAlchemy
- MySQL, Alembic
- JWT Authentication

## Current Version

V0.1.0 — Project Foundation

## Backend Setup

1. Navigate to backend.
2. Create and activate a Python virtual environment.
3. Install requirements.lock.txt.
4. Copy .env.example to .env.
5. Configure database credentials and JWT secret.
6. Run:

   python -m uvicorn app.main:app --reload

## Frontend Setup

1. Navigate to frontend.
2. Run npm ci.
3. Copy .env.example to .env.
4. Run npm run dev.

## Development URLs

- Frontend: http://localhost:5173
- Backend: http://localhost:8000
- Swagger: http://localhost:8000/docs

## Testing

Backend:

    python -m pytest tests -v

Frontend:

    npm run lint
    npm run build

## Development Roadmap

- Phase 1: Project Initialization
- Phase 2: Database and SQLAlchemy Models
- Phase 3: FastAPI Backend
- Phase 4: React Foundation
- Phase 5: Core UI Development
- Phase 6: Reporting and Analytics
- Phase 7: Testing and Security
- Phase 8: Production Deployment
