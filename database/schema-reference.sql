-- REFERENCE ONLY. Do not execute manually. Run Alembic upgrade head instead.
-- Alembic creates and tracks its own alembic_version table.

CREATE TABLE clients (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    name VARCHAR(200) NOT NULL, 
    contact_name VARCHAR(150), 
    contact_email VARCHAR(254), 
    contact_phone VARCHAR(40), 
    notes TEXT, 
    is_active BOOL NOT NULL DEFAULT 1, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_clients PRIMARY KEY (id), 
    CONSTRAINT uq_clients_name UNIQUE (name)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE users (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    full_name VARCHAR(150) NOT NULL, 
    email VARCHAR(254) NOT NULL, 
    password_hash VARCHAR(255) NOT NULL, 
    `role` ENUM('admin','manager','employee') NOT NULL DEFAULT 'employee', 
    manager_id BIGINT, 
    is_active BOOL NOT NULL DEFAULT 1, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_users PRIMARY KEY (id), 
    CONSTRAINT fk_users_manager_id_users FOREIGN KEY(manager_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_users_email UNIQUE (email)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_users_manager_id ON users (manager_id);

CREATE INDEX ix_users_role_active ON users (`role`, is_active);

CREATE TABLE audit_logs (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    actor_id BIGINT, 
    action VARCHAR(80) NOT NULL, 
    entity_type VARCHAR(80) NOT NULL, 
    entity_id BIGINT, 
    details JSON, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_audit_logs PRIMARY KEY (id), 
    CONSTRAINT fk_audit_logs_actor_id_users FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_audit_logs_actor_created ON audit_logs (actor_id, created_at);

CREATE INDEX ix_audit_logs_created_at ON audit_logs (created_at);

CREATE INDEX ix_audit_logs_entity ON audit_logs (entity_type, entity_id);

CREATE TABLE projects (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    code VARCHAR(50) NOT NULL, 
    name VARCHAR(200) NOT NULL, 
    description TEXT, 
    client_id BIGINT, 
    manager_id BIGINT NOT NULL, 
    is_billable BOOL NOT NULL DEFAULT 1, 
    hourly_rate NUMERIC(12, 2) NOT NULL DEFAULT 0.00, 
    status ENUM('active','on_hold','completed','archived') NOT NULL DEFAULT 'active', 
    start_date DATE, 
    end_date DATE, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_projects PRIMARY KEY (id), 
    CONSTRAINT ck_projects_valid_dates CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date), 
    CONSTRAINT ck_projects_nonnegative_rate CHECK (hourly_rate >= 0), 
    CONSTRAINT fk_projects_client_id_clients FOREIGN KEY(client_id) REFERENCES clients (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_projects_manager_id_users FOREIGN KEY(manager_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_projects_code UNIQUE (code)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_projects_client_id ON projects (client_id);

CREATE INDEX ix_projects_manager_status ON projects (manager_id, status);

CREATE TABLE refresh_tokens (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    user_id BIGINT NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    family_id VARCHAR(36) NOT NULL, 
    expires_at DATETIME NOT NULL, 
    revoked_at DATETIME, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_refresh_tokens PRIMARY KEY (id), 
    CONSTRAINT fk_refresh_tokens_user_id_users FOREIGN KEY(user_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_refresh_tokens_token_hash UNIQUE (token_hash)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_refresh_tokens_expires_at ON refresh_tokens (expires_at);

CREATE INDEX ix_refresh_tokens_family_id ON refresh_tokens (family_id);

CREATE INDEX ix_refresh_tokens_user_family ON refresh_tokens (user_id, family_id);

CREATE TABLE timesheets (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    employee_id BIGINT NOT NULL, 
    approver_id BIGINT, 
    week_start DATE NOT NULL, 
    status ENUM('draft','submitted','approved','rejected') NOT NULL DEFAULT 'draft', 
    submitted_at DATETIME, 
    reviewed_at DATETIME, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_timesheets PRIMARY KEY (id), 
    CONSTRAINT ck_timesheets_status_dates CHECK ((status = 'draft' AND submitted_at IS NULL AND reviewed_at IS NULL) OR (status = 'submitted' AND submitted_at IS NOT NULL AND reviewed_at IS NULL) OR (status IN ('approved', 'rejected') AND submitted_at IS NOT NULL AND reviewed_at IS NOT NULL AND reviewed_at >= submitted_at)), 
    CONSTRAINT ck_timesheets_monday_start CHECK (WEEKDAY(week_start) = 0), 
    CONSTRAINT fk_timesheets_approver_id_users FOREIGN KEY(approver_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_timesheets_employee_id_users FOREIGN KEY(employee_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_timesheets_employee_id_week_start UNIQUE (employee_id, week_start), 
    CONSTRAINT uq_timesheets_id_employee_id UNIQUE (id, employee_id)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_timesheets_approver_status_week ON timesheets (approver_id, status, week_start);

CREATE INDEX ix_timesheets_status_week ON timesheets (status, week_start);

CREATE TABLE approval_events (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    timesheet_id BIGINT NOT NULL, 
    actor_id BIGINT NOT NULL, 
    action ENUM('submitted','approved','rejected') NOT NULL, 
    comment VARCHAR(2000), 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_approval_events PRIMARY KEY (id), 
    CONSTRAINT ck_approval_events_rejection_comment CHECK (action <> 'rejected' OR (comment IS NOT NULL AND length(trim(comment)) > 0)), 
    CONSTRAINT fk_approval_events_actor_id_users FOREIGN KEY(actor_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_approval_events_timesheet_id_timesheets FOREIGN KEY(timesheet_id) REFERENCES timesheets (id) ON DELETE RESTRICT
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_approval_events_actor_id ON approval_events (actor_id);

CREATE INDEX ix_approval_events_timesheet_id ON approval_events (timesheet_id, id);

CREATE TABLE project_assignments (
    project_id BIGINT NOT NULL, 
    employee_id BIGINT NOT NULL, 
    is_active BOOL NOT NULL DEFAULT 1, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_project_assignments PRIMARY KEY (project_id, employee_id), 
    CONSTRAINT fk_project_assignments_employee_id_users FOREIGN KEY(employee_id) REFERENCES users (id) ON DELETE RESTRICT, 
    CONSTRAINT fk_project_assignments_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE RESTRICT
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_assignments_employee_active ON project_assignments (employee_id, is_active);

CREATE TABLE tasks (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    project_id BIGINT NOT NULL, 
    name VARCHAR(150) NOT NULL, 
    description TEXT, 
    is_active BOOL NOT NULL DEFAULT 1, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_tasks PRIMARY KEY (id), 
    CONSTRAINT fk_tasks_project_id_projects FOREIGN KEY(project_id) REFERENCES projects (id) ON DELETE RESTRICT, 
    CONSTRAINT uq_tasks_id_project_id UNIQUE (id, project_id), 
    CONSTRAINT uq_tasks_project_id_name UNIQUE (project_id, name)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE timesheet_entries (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    timesheet_id BIGINT NOT NULL, 
    employee_id BIGINT NOT NULL, 
    project_id BIGINT NOT NULL, 
    task_id BIGINT NOT NULL, 
    day_index SMALLINT NOT NULL, 
    hours NUMERIC(4, 2) NOT NULL, 
    notes VARCHAR(2000), 
    is_billable BOOL NOT NULL, 
    hourly_rate NUMERIC(12, 2) NOT NULL, 
    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP, 
    CONSTRAINT pk_timesheet_entries PRIMARY KEY (id), 
    CONSTRAINT ck_timesheet_entries_valid_day CHECK (day_index >= 0 AND day_index <= 6), 
    CONSTRAINT ck_timesheet_entries_nonnegative_rate CHECK (hourly_rate >= 0), 
    CONSTRAINT ck_timesheet_entries_valid_hours CHECK (hours > 0 AND hours <= 24), 
    CONSTRAINT fk_timesheet_entries_project_id_employee_id_project_assignments FOREIGN KEY(project_id, employee_id) REFERENCES project_assignments (project_id, employee_id) ON DELETE RESTRICT, 
    CONSTRAINT fk_timesheet_entries_task_id_project_id_tasks FOREIGN KEY(task_id, project_id) REFERENCES tasks (id, project_id) ON DELETE RESTRICT, 
    CONSTRAINT fk_timesheet_entries_timesheet_id_employee_id_timesheets FOREIGN KEY(timesheet_id, employee_id) REFERENCES timesheets (id, employee_id) ON DELETE RESTRICT, 
    CONSTRAINT uq_timesheet_entries_timesheet_id_project_id_task_id_day_index UNIQUE (timesheet_id, project_id, task_id, day_index)
)CHARSET=utf8mb4 ENGINE=InnoDB COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_entries_project_employee ON timesheet_entries (project_id, employee_id);

CREATE INDEX ix_entries_task_project ON timesheet_entries (task_id, project_id);

CREATE INDEX ix_entries_timesheet_employee ON timesheet_entries (timesheet_id, employee_id);

