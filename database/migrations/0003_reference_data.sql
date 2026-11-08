-- Reference data: roles, permissions, role matrix and plans.
-- Plan prices are intentionally NULL: pricing is configured per deployment
-- (UPDATE plans SET price_monthly_cents = ... WHERE id = ...).

INSERT INTO roles (id, name, description, rank) VALUES
  ('owner',         'Owner',         'Full control including deletion, billing and ownership transfer', 100),
  ('admin',         'Administrator', 'Manage members, roles, settings, providers and all projects',       90),
  ('billing_admin', 'Billing admin', 'Plans, invoices, payment methods and usage reports',                70),
  ('researcher',    'Researcher',    'Create, edit, run and share projects; submit hardware jobs',        60),
  ('developer',     'Developer',     'Create and edit code, circuits and experiments; run simulations',   50),
  ('viewer',        'Viewer',        'Read-only access to permitted artefacts',                           10);

INSERT INTO permissions (id, description) VALUES
  ('workspace.manage',  'Edit workspace settings and delete the workspace'),
  ('workspace.members', 'Invite, remove and change roles of members'),
  ('project.read',      'View projects, files, circuits, experiments and results'),
  ('project.create',    'Create projects'),
  ('project.edit',      'Edit project files, circuits, experiments and settings'),
  ('project.delete',    'Archive or delete projects'),
  ('project.share',     'Share projects with collaborators'),
  ('job.run',           'Run simulations'),
  ('job.hardware',      'Submit jobs to external hardware providers'),
  ('export',            'Export and download artefacts'),
  ('provider.manage',   'Connect, rotate and revoke provider credentials'),
  ('billing.manage',    'Change plans and view invoices'),
  ('audit.view',        'View audit history');

INSERT INTO role_permissions (role_id, permission_id)
SELECT 'owner', id FROM permissions;
INSERT INTO role_permissions (role_id, permission_id)
SELECT 'admin', id FROM permissions WHERE id <> 'billing.manage';
INSERT INTO role_permissions (role_id, permission_id) VALUES
  ('billing_admin','project.read'), ('billing_admin','billing.manage'), ('billing_admin','audit.view'),
  ('researcher','project.read'), ('researcher','project.create'), ('researcher','project.edit'),
  ('researcher','project.share'), ('researcher','job.run'), ('researcher','job.hardware'),
  ('researcher','export'), ('researcher','provider.manage'),
  ('developer','project.read'), ('developer','project.create'), ('developer','project.edit'),
  ('developer','job.run'), ('developer','export'),
  ('viewer','project.read');

INSERT INTO plans (id, name, description, price_monthly_cents, currency, sort_order, entitlements) VALUES
 ('free', 'Community', 'Local simulation, core SDK workflows and personal projects.', 0, 'USD', 1,
  '{"max_projects": 10, "max_statevector_qubits": 20, "max_density_qubits": 8, "max_shots": 100000,
    "jobs_per_day": 200, "concurrent_jobs": 2, "job_timeout_seconds": 60, "storage_mb": 500, "seats": 1,
    "hardware_jobs": false, "ai_calls_per_month": 0, "team_workspaces": false}'),
 ('individual', 'Professional', 'Higher simulation quotas, hardware provider links and AI Copilot.', NULL, 'USD', 2,
  '{"max_projects": 100, "max_statevector_qubits": 24, "max_density_qubits": 10, "max_shots": 1000000,
    "jobs_per_day": 2000, "concurrent_jobs": 4, "job_timeout_seconds": 300, "storage_mb": 10240, "seats": 1,
    "hardware_jobs": true, "ai_calls_per_month": 500, "team_workspaces": false}'),
 ('researcher', 'Research', 'Team workspaces, shared compute, experiment registry and collaboration.', NULL, 'USD', 3,
  '{"max_projects": 500, "max_statevector_qubits": 24, "max_density_qubits": 12, "max_shots": 1000000,
    "jobs_per_day": 10000, "concurrent_jobs": 8, "job_timeout_seconds": 600, "storage_mb": 51200, "seats": 10,
    "hardware_jobs": true, "ai_calls_per_month": 2000, "team_workspaces": true}'),
 ('institution', 'University / Institution', 'Institutional administration, cohorts and seat-based licensing.', NULL, 'USD', 4,
  '{"max_projects": 5000, "max_statevector_qubits": 24, "max_density_qubits": 12, "max_shots": 1000000,
    "jobs_per_day": 50000, "concurrent_jobs": 16, "job_timeout_seconds": 600, "storage_mb": 512000, "seats": 250,
    "hardware_jobs": true, "ai_calls_per_month": 10000, "team_workspaces": true}'),
 ('enterprise', 'Enterprise', 'SSO, policy controls, dedicated quotas and private deployment options.', NULL, 'USD', 5,
  '{"max_projects": null, "max_statevector_qubits": 24, "max_density_qubits": 12, "max_shots": 1000000,
    "jobs_per_day": null, "concurrent_jobs": 32, "job_timeout_seconds": 1800, "storage_mb": null, "seats": null,
    "hardware_jobs": true, "ai_calls_per_month": null, "team_workspaces": true}');
