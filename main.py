from flask import Flask, render_template, request, redirect, url_for, session
import sqlite3
import json
import smtplib
from email.message import EmailMessage
from pathlib import Path
import os

def load_env():
    path = Path(".env")
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())

load_env()

APP_PASSWORD = os.getenv("APP_PASSWORD", "1234")
SMTP_ENABLED = os.getenv("SMTP_ENABLED", "false").lower() == "true"
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USERNAME = os.getenv("SMTP_USERNAME", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SMTP_FROM = os.getenv("SMTP_FROM", "")
DB_PATH = os.getenv("DB_PATH", "data/tasks.db")
EMPLOYEES_PATH = os.getenv("EMPLOYEES_PATH", "data/employees.json")

app = Flask(__name__)
app.secret_key = "task-assistant-secret"

def init_db():
    Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(DB_PATH) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignee_name TEXT NOT NULL,
                assignee_email TEXT NOT NULL,
                task_text TEXT NOT NULL,
                deadline_text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.commit()

def get_tasks():
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM tasks WHERE status='active' ORDER BY id DESC"
        ).fetchall()
        return [dict(row) for row in rows]

def employees_file():
    path = Path(EMPLOYEES_PATH)
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[]", encoding="utf-8")
    return path

def load_employees():
    try:
        return json.loads(employees_file().read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        employees_file().write_text("[]", encoding="utf-8")
        return []

def save_employees(employees):
    employees_file().write_text(
        json.dumps(employees, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

def add_employee(name, email):
    name = name.strip()
    email = email.strip()
    employees = load_employees()

    for emp in employees:
        if emp.get("name", "").strip().lower() == name.lower():
            return False, "Сотрудник с таким именем уже есть."
        if emp.get("email", "").strip().lower() == email.lower():
            return False, "Сотрудник с такой почтой уже есть."

    employees.append({"name": name, "email": email})
    save_employees(employees)
    return True, "Сотрудник сохранён в справочник."

def find_employee_by_name(name):
    target = name.strip().lower()
    for emp in load_employees():
        if emp.get("name", "").strip().lower() == target:
            return emp
    return None

def get_employee(index):
    employees = load_employees()
    if 0 <= index < len(employees):
        return employees[index]
    return None

def delete_employee(index):
    employees = load_employees()
    if 0 <= index < len(employees):
        employees.pop(index)
        save_employees(employees)
        return True
    return False

def valid_email(email):
    email = email.strip()
    return "@" in email and "." in email.split("@")[-1] and " " not in email

def send_email(name, email, task, deadline):
    if not SMTP_ENABLED:
        return "SMTP выключен, письмо не отправлялось."

    msg = EmailMessage()
    msg["Subject"] = "Новая задача: " + task[:40]
    msg["From"] = SMTP_FROM
    msg["To"] = email
    msg.set_content(
        f"Здравствуйте, {name}!\n\n"
        f"Вам поставлена задача:\n{task}\n\n"
        f"Срок: {deadline}\n\n"
        f"Сообщение сформировано автоматически."
    )

    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=30) as server:
            server.starttls()
            server.login(SMTP_USERNAME, SMTP_PASSWORD)
            server.send_message(msg)
        return "Письмо отправлено."
    except Exception as exc:
        return f"Ошибка отправки письма: {exc}"

def is_auth():
    return session.get("auth") is True

@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        if request.form.get("password", "") == APP_PASSWORD:
            session["auth"] = True
            return redirect(url_for("dashboard"))
        return render_template("login.html", error="Неверный пароль")
    return render_template("login.html")

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.route("/dashboard")
def dashboard():
    if not is_auth():
        return redirect(url_for("login"))
    return render_template("dashboard.html", tasks=get_tasks())

@app.route("/employees", methods=["GET", "POST"])
def employees():
    if not is_auth():
        return redirect(url_for("login"))

    message = None
    error = None

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()

        if not name or not email:
            error = "Заполни имя и email."
        elif not valid_email(email):
            error = "Введите корректный email."
        else:
            ok, msg = add_employee(name, email)
            if ok:
                message = msg
            else:
                error = msg

    return render_template(
        "employees.html",
        employees=load_employees(),
        message=message,
        error=error
    )

@app.route("/employees/delete/<int:index>", methods=["POST"])
def employees_delete(index):
    if not is_auth():
        return redirect(url_for("login"))
    delete_employee(index)
    return redirect(url_for("employees"))

@app.route("/employees/task/<int:index>", methods=["GET", "POST"])
def employee_task(index):
    if not is_auth():
        return redirect(url_for("login"))

    employee = get_employee(index)
    if not employee:
        return redirect(url_for("employees"))

    if request.method == "POST":
        task = request.form.get("task", "").strip()
        deadline = request.form.get("deadline", "").strip()

        if not task or not deadline:
            return render_template(
                "employee_task.html",
                employee=employee,
                index=index,
                error="Заполни задачу и срок."
            )

        session["draft"] = {
            "name": employee["name"],
            "email": employee["email"],
            "task": task,
            "deadline": deadline
        }
        return redirect(url_for("confirm"))

    return render_template("employee_task.html", employee=employee, index=index)

@app.route("/new", methods=["GET", "POST"])
def new_task():
    if not is_auth():
        return redirect(url_for("login"))

    employees_list = load_employees()

    if request.method == "POST":
        employee_index = request.form.get("employee_index", "").strip()
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        task = request.form.get("task", "").strip()
        deadline = request.form.get("deadline", "").strip()
        save = request.form.get("save") == "yes"

        if employee_index != "":
            try:
                selected = get_employee(int(employee_index))
            except ValueError:
                selected = None
            if selected:
                name = selected["name"]
                email = selected["email"]

        if name and not email:
            found = find_employee_by_name(name)
            if found:
                email = found["email"]

        if not name or not email or not task or not deadline:
            return render_template(
                "new_task.html",
                employees=employees_list,
                error="Заполни все поля. Если выбираешь сотрудника из списка, email подставится сам."
            )

        if not valid_email(email):
            return render_template(
                "new_task.html",
                employees=employees_list,
                error="Введите корректный email."
            )

        if save:
            add_employee(name, email)

        session["draft"] = {
            "name": name,
            "email": email,
            "task": task,
            "deadline": deadline
        }
        return redirect(url_for("confirm"))

    return render_template("new_task.html", employees=employees_list)

@app.route("/confirm", methods=["GET", "POST"])
def confirm():
    if not is_auth():
        return redirect(url_for("login"))

    draft = session.get("draft")
    if not draft:
        return redirect(url_for("new_task"))

    if request.method == "POST":
        action = request.form.get("action")
        if action == "cancel":
            session.pop("draft", None)
            return redirect(url_for("dashboard"))

        with sqlite3.connect(DB_PATH) as conn:
            cur = conn.execute(
                "INSERT INTO tasks (assignee_name, assignee_email, task_text, deadline_text, status) VALUES (?, ?, ?, ?, 'active')",
                (draft["name"], draft["email"], draft["task"], draft["deadline"])
            )
            conn.commit()
            task_id = cur.lastrowid

        mail_status = send_email(draft["name"], draft["email"], draft["task"], draft["deadline"])
        session.pop("draft", None)
        return render_template("result.html", task_id=task_id, status=mail_status)

    return render_template("confirm.html", draft=draft)

@app.route("/done/<int:task_id>", methods=["POST"])
def done(task_id):
    if not is_auth():
        return redirect(url_for("login"))

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE tasks SET status='done' WHERE id=?", (task_id,))
        conn.commit()
    return redirect(url_for("dashboard"))

@app.route("/cancel/<int:task_id>", methods=["POST"])
def cancel(task_id):
    if not is_auth():
        return redirect(url_for("login"))

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("UPDATE tasks SET status='cancelled' WHERE id=?", (task_id,))
        conn.commit()
    return redirect(url_for("dashboard"))

if __name__ == "__main__":
    init_db()
    app.run(debug=True)
