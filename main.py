from fastapi import FastAPI, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from datetime import datetime
import sqlite3
import csv
from io import StringIO
# from qr_scanner import decode_qr_from_image  # 一時無効化


app = FastAPI(title="勤怠管理API", version="2.0.0")
DB_PATH = "attendance.db"

app.mount("/static", StaticFiles(directory="frontend"), name="static")

class PunchRequest(BaseModel):
    employee_id: int | None = None
    punch_type: str
    qr_token: str | None = None

class EmployeeRequest(BaseModel):
    name: str
    department: str = ""
    qr_token: str = ""

def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def get_latest_punch(employee_id: int):
    """最新の打刻情報を取得"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT punch_type, punch_time FROM attendance
        WHERE employee_id = ? ORDER BY punch_time DESC LIMIT 1
    """, (employee_id,))
    row = cur.fetchone()
    conn.close()
    return dict(row) if row else None

def can_punch(employee_id: int, punch_type: str) -> tuple[bool, str]:
    """打刻可能かチェック：(許可フラグ, メッセージ)"""
    latest = get_latest_punch(employee_id)
    if not latest:
        if punch_type == "in":
            return True, "打刻を記録しました"
        return False, "最初の打刻は「出勤」から行ってください"
    if latest["punch_type"] == punch_type:
        action = "出勤" if punch_type == "in" else "退勤"
        return False, f"連続して{action}はできません。先に{'退勤' if punch_type == 'in' else '出勤'}してください"
    return True, "打刻を記録しました"

def get_employee_by_qr(token: str):
    """QRトークンから従業員を取得"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM employees WHERE qr_token = ? AND is_active = 1", (token,))
    emp = cur.fetchone()
    conn.close()
    return dict(emp) if emp else None

@app.get("/")
def root():
    return {"message": "勤怠管理API v2.0 - QR対応", "docs": "http://127.0.0.1:8000/docs"}

@app.get("/api/employees")
def list_employees():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM employees WHERE is_active = 1 ORDER BY id")
    rows = cur.fetchall()
    conn.close()
    return {"employees": [dict(row) for row in rows]}

@app.post("/api/employees")
def add_employee(emp: EmployeeRequest):
    conn = get_db_connection()
    cur = conn.cursor()
    try:
        cur.execute(
            "INSERT INTO employees (name, department, qr_token) VALUES (?, ?, ?)",
            (emp.name, emp.department, emp.qr_token)
        )
        conn.commit()
        emp_id = cur.lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(400, "QRトークンが重複しています")
    finally:
        conn.close()
    return {"status": "success", "id": emp_id, "name": emp.name}

@app.post("/api/attendance/punch")
def punch(punch_req: PunchRequest):
    if punch_req.punch_type not in ["in", "out"]:
        raise HTTPException(400, "punch_type は 'in' または 'out' を指定してください")

    # QRトークンからの打刻をサポート
    employee_id = punch_req.employee_id
    if punch_req.qr_token:
        emp = get_employee_by_qr(punch_req.qr_token)
        if not emp:
            raise HTTPException(404, "QRコードから従業員が見つかりません")
        employee_id = emp["id"]
    if not employee_id:
        raise HTTPException(400, "employee_id または qr_token を指定してください")

    # 重複打刻チェック
    ok, msg = can_punch(employee_id, punch_req.punch_type)
    if not ok:
        raise HTTPException(400, msg)

    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT name FROM employees WHERE id = ? AND is_active = 1", (employee_id,))
    emp = cur.fetchone()
    if not emp:
        conn.close()
        raise HTTPException(404, "従業員が見つかりません")
    now = datetime.now().isoformat()
    cur.execute(
        "INSERT INTO attendance (employee_id, punch_type, punch_time) VALUES (?, ?, ?)",
        (employee_id, punch_req.punch_type, now)
    )
    conn.commit()
    conn.close()
    return {"status": "success", "message": msg, "punch_time": now}

@app.post("/api/attendance/scan-qr")
async def scan_qr_and_punch(punch_type: str, file: UploadFile = File(...)):
    """アップロードされた画像からQRを読み取って打刻"""
    if punch_type not in ["in", "out"]:
        raise HTTPException(400, "punch_type は 'in' または 'out' を指定してください")
    image_bytes = await file.read()
    qr_token = decode_qr_from_image(image_bytes)
    if not qr_token:
        raise HTTPException(400, "QRコードを読み取れませんでした")
    emp = get_employee_by_qr(qr_token)
    if not emp:
        raise HTTPException(404, "このQRコードに対応する従業員が見つかりません")
    ok, msg = can_punch(emp["id"], punch_type)
    if not ok:
        raise HTTPException(400, msg)
    conn = get_db_connection()
    cur = conn.cursor()
    now = datetime.now().isoformat()
    cur.execute(
        "INSERT INTO attendance (employee_id, punch_type, punch_time) VALUES (?, ?, ?)",
        (emp["id"], punch_type, now)
    )
    conn.commit()
    conn.close()
    return {"status": "success", "employee_name": emp["name"], "message": msg, "punch_time": now}

@app.get("/api/attendance/history")
def get_history(limit: int = 30):
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT a.id, e.name, a.punch_type, a.punch_time
        FROM attendance a JOIN employees e ON a.employee_id = e.id
        ORDER BY a.punch_time DESC LIMIT ?
    """, (limit,))
    rows = cur.fetchall()
    conn.close()
    return {"count": len(rows), "history": [dict(row) for row in rows]}

@app.get("/api/reports/monthly")
def get_monthly(year: int, month: int):
    conn = get_db_connection()
    cur = conn.cursor()
    start = f"{year}-{month:02d}-01"
    end = f"{year}-{month+1:02d}-01" if month < 12 else f"{year+1}-01-01"
    cur.execute("""
        SELECT e.id, e.name, e.department, COUNT(a.id) AS days
        FROM employees e LEFT JOIN attendance a
        ON e.id = a.employee_id AND a.punch_time >= ? AND a.punch_time < ?
        WHERE e.is_active = 1 GROUP BY e.id
    """, (start, end))
    rows = cur.fetchall()
    conn.close()
    return {"year": year, "month": month, "results": [dict(row) for row in rows]}

@app.get("/api/reports/csv")
def csv_download(year: int, month: int):
    data = get_monthly(year, month)
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(["ID", "氏名", "部署", "出勤日数"])
    for r in data["results"]:
        writer.writerow([r["id"], r["name"], r["department"], r["days"]])
    output.seek(0)
    return StreamingResponse(output, media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=report_{year}{month:02d}.csv"})
from typing import Literal


class CorrectionRequestCreate(BaseModel):
    employee_id: int
    punch_type: Literal["in", "out"]
    requested_time: str  # 例: "2026-12-02T18:00:00" または "2026-12-02 18:00:00"
    reason: str = ""


def ensure_corrections_table():
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS correction_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            employee_id INTEGER NOT NULL,
            punch_type TEXT NOT NULL CHECK(punch_type IN ('in', 'out')),
            requested_time TEXT NOT NULL,
            reason TEXT DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'approved', 'rejected')),
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (employee_id) REFERENCES employees(id) ON DELETE CASCADE
        )
    """)
    conn.commit()
    conn.close()


ensure_corrections_table()


@app.get("/api/attendance/alerts")
def get_unclosed_alerts(min_hours: float = 0.0):
    """直近の打刻が 'in' のまま退勤記録がない従業員を抽出（min_hoursで経過時間フィルタ可能）"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("""
        SELECT e.id AS employee_id, e.name, e.department, a.punch_type, a.punch_time
        FROM employees e
        JOIN attendance a ON a.id = (
            SELECT id FROM attendance
            WHERE employee_id = e.id
            ORDER BY punch_time DESC, id DESC
            LIMIT 1
        )
        WHERE e.is_active = 1 AND a.punch_type = 'in'
        ORDER BY a.punch_time DESC
    """)
    rows = cur.fetchall()
    conn.close()

    now = datetime.now()
    alerts = []
    for r in rows:
        row_dict = dict(r)
        try:
            punch_dt = datetime.fromisoformat(str(row_dict["punch_time"]).replace(" ", "T"))
            elapsed_hours = round((now - punch_dt).total_seconds() / 3600, 1)
        except ValueError:
            elapsed_hours = 0.0
        if elapsed_hours >= min_hours:
            row_dict["elapsed_hours"] = elapsed_hours
            alerts.append(row_dict)

    return {"count": len(alerts), "alerts": alerts}


@app.post("/api/corrections")
def create_correction(req: CorrectionRequestCreate):
    """打刻修正申請を登録"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT id, name FROM employees WHERE id = ? AND is_active = 1", (req.employee_id,))
    emp = cur.fetchone()
    if not emp:
        conn.close()
        raise HTTPException(404, "従業員が見つかりません")

    cur.execute("""
        INSERT INTO correction_requests (employee_id, punch_type, requested_time, reason, status)
        VALUES (?, ?, ?, ?, 'pending')
    """, (req.employee_id, req.punch_type, req.requested_time, req.reason))
    conn.commit()
    req_id = cur.lastrowid
    conn.close()
    return {
        "status": "success",
        "id": req_id,
        "employee_name": emp["name"],
        "message": "修正申請を受け付けました"
    }


@app.get("/api/corrections")
def list_corrections(status: str | None = None):
    """修正申請一覧を取得"""
    conn = get_db_connection()
    cur = conn.cursor()
    if status:
        cur.execute("""
            SELECT c.id, c.employee_id, e.name AS employee_name, c.punch_type,
                   c.requested_time, c.reason, c.status, c.created_at
            FROM correction_requests c
            JOIN employees e ON c.employee_id = e.id
            WHERE c.status = ?
            ORDER BY c.id DESC
        """, (status,))
    else:
        cur.execute("""
            SELECT c.id, c.employee_id, e.name AS employee_name, c.punch_type,
                   c.requested_time, c.reason, c.status, c.created_at
            FROM correction_requests c
            JOIN employees e ON c.employee_id = e.id
            ORDER BY c.id DESC
        """)
    rows = cur.fetchall()
    conn.close()
    return {"count": len(rows), "corrections": [dict(r) for r in rows]}


@app.post("/api/corrections/{correction_id}/approve")
def approve_correction(correction_id: int):
    """修正申請を承認し、attendance テーブルへ打刻を反映"""
    conn = get_db_connection()
    cur = conn.cursor()
    cur.execute("SELECT * FROM correction_requests WHERE id = ?", (correction_id,))
    corr = cur.fetchone()
    if not corr:
        conn.close()
        raise HTTPException(404, "修正申請が見つかりません")
    if corr["status"] != "pending":
        conn.close()
        raise HTTPException(400, "すでに処理済みの申請です")

    iso_time = str(corr["requested_time"]).replace(" ", "T")
    cur.execute("""
        INSERT INTO attendance (employee_id, punch_type, punch_time)
        VALUES (?, ?, ?)
    """, (corr["employee_id"], corr["punch_type"], iso_time))

    cur.execute("""
        UPDATE correction_requests SET status = 'approved' WHERE id = ?
    """, (correction_id,))
    conn.commit()
    conn.close()
    return {"status": "success", "message": "修正申請を承認し、打刻履歴に反映しました"}

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000, reload=True)
