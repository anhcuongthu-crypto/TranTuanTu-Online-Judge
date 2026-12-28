"""Personal problem workspace for TranTu Online Judge."""
import json
import re
import uuid
from flask import Blueprint, current_app, jsonify, render_template, request, session
from oj.database import connect

bp = Blueprint("personal_tasks", __name__)

def _db():
    return connect(current_app.config["DATABASE_PATH"])

def _ensure_table(db):
    if str(current_app.config["DATABASE_PATH"]).lower().startswith(("postgres://", "postgresql://", "postgresql+psycopg://")):
        db.execute("""CREATE TABLE IF NOT EXISTS personal_tasks (
            id TEXT PRIMARY KEY, user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            problem_code TEXT NOT NULL, title TEXT NOT NULL, difficulty TEXT NOT NULL DEFAULT 'Trung bình',
            statement TEXT NOT NULL, input_desc TEXT NOT NULL DEFAULT '', output_desc TEXT NOT NULL DEFAULT '',
            sample_json TEXT NOT NULL DEFAULT '[]', subtasks_json TEXT NOT NULL DEFAULT '[]',
            time_limit REAL NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, problem_code))""")
    else:
        db.execute("""CREATE TABLE IF NOT EXISTS personal_tasks (
            id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            problem_code TEXT NOT NULL, title TEXT NOT NULL, difficulty TEXT NOT NULL DEFAULT 'Trung bình',
            statement TEXT NOT NULL, input_desc TEXT NOT NULL DEFAULT '', output_desc TEXT NOT NULL DEFAULT '',
            sample_json TEXT NOT NULL DEFAULT '[]', subtasks_json TEXT NOT NULL DEFAULT '[]',
            time_limit REAL NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(user_id, problem_code))""")

def _user_id():
    return session.get("user_id")

def _clean_payload(data):
    if not isinstance(data, dict):
        raise ValueError("Dữ liệu gửi lên không hợp lệ.")
    title = str(data.get("title", "")).strip()
    code = re.sub(r"[^A-Za-z0-9_-]", "_", str(data.get("code", "")).strip().upper())[:48]
    statement = str(data.get("statement", "")).strip()
    if not title or not code or not statement:
        raise ValueError("Vui lòng nhập tên bài, mã bài và đề bài.")
    samples = data.get("samples", [])
    subtasks = data.get("subtasks", [])
    if isinstance(samples, str):
        samples = json.loads(samples or "[]")
    if isinstance(subtasks, str):
        subtasks = json.loads(subtasks or "[]")
    if not isinstance(samples, list) or not isinstance(subtasks, list) or not subtasks:
        raise ValueError("Cần có ít nhất một Subtask; dữ liệu mẫu phải là danh sách.")
    for i, sub in enumerate(subtasks):
        if not isinstance(sub, dict):
            raise ValueError("Subtask không hợp lệ.")
        sub.setdefault("id", str(i + 1))
        sub.setdefault("name", "Subtask " + str(i + 1))
        sub.setdefault("score", 10 if len(subtasks) == 1 else 0)
        sub.setdefault("tests", [])
        if not isinstance(sub["tests"], list):
            raise ValueError("Danh sách test của Subtask không hợp lệ.")
    try:
        limit = float(data.get("time_limit", 1))
    except (TypeError, ValueError):
        raise ValueError("Giới hạn thời gian không hợp lệ.")
    if limit <= 0 or limit > 30:
        raise ValueError("Giới hạn thời gian phải từ 0 đến 30 giây.")
    return {
        "title": title, "code": code, "difficulty": str(data.get("difficulty", "Trung bình")),
        "statement": statement, "input_desc": str(data.get("input_desc", "")),
        "output_desc": str(data.get("output_desc", "")),
        "samples": samples, "subtasks": subtasks, "time_limit": limit
    }

@bp.get("/my-tasks")
def page():
    if not _user_id():
        return render_template("login.html", next_url="/my-tasks"), 401
    return render_template("personal_tasks.html")

@bp.get("/api/my-tasks")
def list_tasks():
    uid = _user_id()
    if not uid:
        return jsonify(error="Vui lòng đăng nhập."), 401
    with _db() as db:
        _ensure_table(db)
        rows = db.execute("SELECT id, problem_code, title, difficulty, created_at, updated_at FROM personal_tasks WHERE user_id=? ORDER BY updated_at DESC", (uid,)).fetchall()
    return jsonify(tasks=[dict(r) for r in rows])

@bp.post("/api/my-tasks")
def create_task():
    uid = _user_id()
    if not uid:
        return jsonify(error="Vui lòng đăng nhập."), 401
    try:
        p = _clean_payload(request.get_json(silent=True) or {})
        task_id = uuid.uuid4().hex
        with _db() as db:
            _ensure_table(db)
            db.execute("""INSERT INTO personal_tasks
                (id,user_id,problem_code,title,difficulty,statement,input_desc,output_desc,sample_json,subtasks_json,time_limit)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (task_id,uid,p["code"],p["title"],p["difficulty"],p["statement"],p["input_desc"],p["output_desc"],json.dumps(p["samples"],ensure_ascii=False),json.dumps(p["subtasks"],ensure_ascii=False),p["time_limit"]))
        return jsonify(ok=True,id=task_id,message="Đã lưu bài tập vào Kho bài tập cá nhân.")
    except Exception as exc:
        msg = str(exc)
        if "UNIQUE" in msg or "unique" in msg.lower():
            return jsonify(error="Mã bài này đã tồn tại trong kho cá nhân."), 409
        return jsonify(error=msg), 400

@bp.get("/api/my-tasks/<task_id>")
def get_task(task_id):
    uid = _user_id()
    if not uid:
        return jsonify(error="Vui lòng đăng nhập."), 401
    with _db() as db:
        _ensure_table(db)
        row = db.execute("SELECT * FROM personal_tasks WHERE id=? AND user_id=?", (task_id,uid)).fetchone()
    if not row:
        return jsonify(error="Không tìm thấy bài tập."), 404
    p = dict(row)
    p["samples"] = json.loads(p.pop("sample_json") or "[]")
    p["subtasks"] = json.loads(p.pop("subtasks_json") or "[]")
    return jsonify(task=p)

@bp.put("/api/my-tasks/<task_id>")
def update_task(task_id):
    uid = _user_id()
    if not uid:
        return jsonify(error="Vui lòng đăng nhập."), 401
    try:
        p = _clean_payload(request.get_json(silent=True) or {})
        with _db() as db:
            _ensure_table(db)
            result = db.execute("""UPDATE personal_tasks SET problem_code=?,title=?,difficulty=?,statement=?,input_desc=?,output_desc=?,sample_json=?,subtasks_json=?,time_limit=?,updated_at=CURRENT_TIMESTAMP WHERE id=? AND user_id=?""",
                (p["code"],p["title"],p["difficulty"],p["statement"],p["input_desc"],p["output_desc"],json.dumps(p["samples"],ensure_ascii=False),json.dumps(p["subtasks"],ensure_ascii=False),p["time_limit"],task_id,uid))
            if result.rowcount == 0:
                return jsonify(error="Không tìm thấy bài tập."), 404
        return jsonify(ok=True,message="Đã cập nhật bài tập.")
    except Exception as exc:
        return jsonify(error=str(exc)), 400

@bp.delete("/api/my-tasks/<task_id>")
def delete_task(task_id):
    uid = _user_id()
    if not uid:
        return jsonify(error="Vui lòng đăng nhập."), 401
    with _db() as db:
        _ensure_table(db)
        result = db.execute("DELETE FROM personal_tasks WHERE id=? AND user_id=?", (task_id,uid))
    if result.rowcount == 0:
        return jsonify(error="Không tìm thấy bài tập."), 404
    return jsonify(ok=True)
