CREATE TABLE IF NOT EXISTS employees (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    department TEXT DEFAULT '',
    qr_token TEXT UNIQUE DEFAULT '',
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    is_active INTEGER DEFAULT 1
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    punch_type TEXT NOT NULL CHECK(punch_type IN ('in', 'out')),
    punch_time DATETIME NOT NULL,
    location TEXT DEFAULT '',
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_attendance_time ON attendance(punch_time);
CREATE INDEX IF NOT EXISTS idx_attendance_emp ON attendance(employee_id, punch_time);

INSERT INTO employees (name, department, qr_token) VALUES
('山田 太郎', '営業部', 'EMP001'),
('佐藤 花子', '総務部', 'EMP002'),
('鈴木 一郎', '開発部', 'EMP003')
ON CONFLICT DO NOTHING;

CREATE TABLE IF NOT EXISTS correction_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL,
    punch_type TEXT NOT NULL CHECK(punch_type IN ('in', 'out')),
    requested_time TEXT NOT NULL,
    reason TEXT DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
);