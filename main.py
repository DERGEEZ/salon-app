from fastapi import FastAPI, Request, Form, Depends, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from datetime import datetime, timedelta
from database import get_db, init_db
from auth import hash_password, verify_password, make_token, read_token

app = FastAPI()
app.mount("/static", StaticFiles(directory="static"), name="static")
templates = Jinja2Templates(directory="templates")

init_db()

WORK_START = 10   # салон работает с 10:00
WORK_END = 20     # до 20:00
SLOT_STEP = 30    # шаг слотов в минутах

def current_user(request: Request):
    token = request.cookies.get("session")
    if not token:
        return None
    data = read_token(token)
    if not data:
        return None
    conn = get_db()
    row = conn.execute("SELECT * FROM users WHERE id=?", (data["uid"],)).fetchone()
    conn.close()
    return row

def require_admin(request: Request):
    user = current_user(request)
    if not user or user["role"] != "admin":
        raise HTTPException(403, "Только администратор")
    return user

# ---------- АВТОРИЗАЦИЯ ----------
@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    return templates.TemplateResponse(request, "register.html")

@app.post("/register")
def register(request: Request, name: str = Form(...), phone: str = Form(...), password: str = Form(...)):
    conn = get_db()
    try:
        conn.execute(
            "INSERT INTO users(name, phone, password_hash, role) VALUES (?,?,?,?)",
            (name, phone, hash_password(password), "client")
        )
        conn.commit()
    except Exception:
        conn.close()
        raise HTTPException(400, "Телефон уже зарегистрирован")
    conn.close()
    return RedirectResponse("/login", status_code=303)

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request):
    return templates.TemplateResponse(request, "login.html")

@app.post("/login")
def login(request: Request, phone: str = Form(...), password: str = Form(...)):
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE phone=?", (phone,)).fetchone()
    conn.close()
    if not user or not verify_password(password, user["password_hash"]):
        raise HTTPException(401, "Неверный телефон или пароль")
    token = make_token(user["id"], user["role"])
    resp = RedirectResponse("/" if user["role"] == "admin" else "/booking", status_code=303)
    resp.set_cookie("session", token, httponly=True)
    return resp

@app.get("/logout")
def logout():
    resp = RedirectResponse("/login", status_code=303)
    resp.delete_cookie("session")
    return resp

# ---------- ГЛАВНАЯ ----------
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user["role"] == "admin":
        return RedirectResponse("/schedule", status_code=303)
    return RedirectResponse("/booking", status_code=303)

# ---------- ЛОГИКА СЛОТОВ ----------
def free_slots(master_id: int, day: datetime.date, duration_min: int):
    """Возвращает список свободных datetime для мастера на день."""
    conn = get_db()
    busy = conn.execute(
        "SELECT start_time FROM appointments WHERE master_id=? AND status IN ('booked','done') AND date(start_time)=?",
        (master_id, day.isoformat())
    ).fetchall()
    conn.close()
    busy_dt = [datetime.fromisoformat(r["start_time"]) for r in busy]

    slots = []
    t = datetime.combine(day, datetime.min.time()).replace(hour=WORK_START)
    end_limit = datetime.combine(day, datetime.min.time()).replace(hour=WORK_END)
    while t + timedelta(minutes=duration_min) <= end_limit:
        slot_end = t + timedelta(minutes=duration_min)
        conflict = any(t < b + timedelta(minutes=60) and b < slot_end for b in busy_dt)
        if not conflict:
            slots.append(t)
        t += timedelta(minutes=SLOT_STEP)
    return slots

# ---------- ОНЛАЙН-ЗАПИСЬ ----------
@app.get("/booking", response_class=HTMLResponse)
def booking_page(request: Request):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    conn = get_db()
    services = conn.execute("SELECT * FROM services").fetchall()
    masters = conn.execute("""
        SELECT m.id, u.name, m.specialization
        FROM masters m JOIN users u ON u.id=m.user_id
    """).fetchall()
    links = conn.execute("SELECT master_id, service_id FROM master_services").fetchall()
    conn.close()
    # словарь: master_id -> список service_id
    ms_map = {}
    for l in links:
        ms_map.setdefault(l["master_id"], []).append(l["service_id"])
    return templates.TemplateResponse(request, "booking.html", {
        "services": services, "masters": masters, "ms_map": ms_map, "user": user
    })

@app.get("/api/slots")
def api_slots(master_id: int, service_id: int, date: str):
    conn = get_db()
    # проверяем, что мастер умеет эту услугу
    ok = conn.execute(
        "SELECT 1 FROM master_services WHERE master_id=? AND service_id=?",
        (master_id, service_id)
    ).fetchone()
    svc = conn.execute("SELECT duration_min FROM services WHERE id=?", (service_id,)).fetchone()
    conn.close()
    if not ok:
        raise HTTPException(400, "Мастер не выполняет эту услугу")
    if not svc:
        raise HTTPException(404, "Услуга не найдена")
    day = datetime.fromisoformat(date).date()
    slots = free_slots(master_id, day, svc["duration_min"])
    return {"slots": [s.isoformat() for s in slots]}

@app.post("/booking")
def create_booking(request: Request, master_id: int = Form(...), service_id: int = Form(...), start_time: str = Form(...)):
    user = current_user(request)
    if not user:
        return RedirectResponse("/login", status_code=303)
    conn = get_db()
    ok = conn.execute(
        "SELECT 1 FROM master_services WHERE master_id=? AND service_id=?",
        (master_id, service_id)
    ).fetchone()
    if not ok:
        conn.close()
        raise HTTPException(400, "Мастер не выполняет эту услугу")
    # ПРОВЕРКА КОНФЛИКТА на бэкенде
    row = conn.execute("""
        SELECT id FROM appointments
        WHERE master_id=? AND start_time=? AND status IN ('booked','done')
    """, (master_id, start_time)).fetchone()
    if row:
        conn.close()
        raise HTTPException(409, "Это время уже занято")
    conn.execute(
        "INSERT INTO appointments(client_id, master_id, service_id, start_time) VALUES (?,?,?,?)",
        (user["id"], master_id, service_id, start_time)
    )
    conn.commit()
    conn.close()
    return RedirectResponse("/booking", status_code=303)

# ---------- ГРАФИК (АДМИН) ----------
@app.get("/schedule", response_class=HTMLResponse)
def schedule_page(request: Request, admin=Depends(require_admin)):
    conn = get_db()
    rows = conn.execute("""
        SELECT a.id, a.start_time, a.status, a.client_id,
       cu.name AS client_name, mu.name AS master_name,
       s.name AS service_name, s.price
        FROM appointments a
        JOIN users cu ON cu.id=a.client_id
        JOIN masters m ON m.id=a.master_id
        JOIN users mu ON mu.id=m.user_id
        JOIN services s ON s.id=a.service_id
        ORDER BY a.start_time DESC
        LIMIT 100
    """).fetchall()
    conn.close()
    return templates.TemplateResponse(request, "schedule.html", {"appointments": rows})

@app.post("/appointments/{appt_id}/status")
def change_status(appt_id: int, status: str = Form(...), admin=Depends(require_admin)):
    if status not in ("done", "cancelled", "no_show"):
        raise HTTPException(400, "Некорректный статус")
    conn = get_db()
    appt = conn.execute("SELECT * FROM appointments WHERE id=?", (appt_id,)).fetchone()
    if not appt:
        conn.close()
        raise HTTPException(404, "Запись не найдена")
    conn.execute("UPDATE appointments SET status=? WHERE id=?", (status, appt_id))
    if status == "done":
        price = conn.execute("SELECT price FROM services WHERE id=?", (appt["service_id"],)).fetchone()["price"]
        conn.execute("INSERT INTO payments(appointment_id, amount) VALUES (?,?)", (appt_id, price))
    conn.commit()
    conn.close()
    return RedirectResponse("/schedule", status_code=303)

# ---------- КАРТОЧКА КЛИЕНТА ----------
@app.get("/client/{client_id}", response_class=HTMLResponse)
def client_card(client_id: int, request: Request, admin=Depends(require_admin)):
    conn = get_db()
    client = conn.execute("SELECT * FROM users WHERE id=?", (client_id,)).fetchone()
    if not client:
        conn.close()
        raise HTTPException(404, "Клиент не найден")
    visits = conn.execute("""
        SELECT a.start_time, a.status, s.name AS service_name, s.price, mu.name AS master_name
        FROM appointments a
        JOIN services s ON s.id=a.service_id
        JOIN masters m ON m.id=a.master_id
        JOIN users mu ON mu.id=m.user_id
        WHERE a.client_id=?
        ORDER BY a.start_time DESC
    """, (client_id,)).fetchall()
    total = conn.execute("""
        SELECT COALESCE(SUM(p.amount),0) AS total
        FROM payments p JOIN appointments a ON a.id=p.appointment_id
        WHERE a.client_id=?
    """, (client_id,)).fetchone()["total"]
    conn.close()
    return templates.TemplateResponse(request, "client.html", {
    "client": client, "visits": visits, "total": total
})

# ---------- стартовый админ (демо) ----------
@app.on_event("startup")
def seed_admin():
    conn = get_db()
    if not conn.execute("SELECT * FROM users WHERE role='admin'").fetchone():
        uid = conn.execute(
            "INSERT INTO users(name, phone, password_hash, role) VALUES (?,?,?,?)",
            (("Админ", "+79166991442", hash_password("12345678910azAZ"), "admin"))
        ).lastrowid
    if conn.execute("SELECT COUNT(*) FROM masters").fetchone()[0] == 0:
        # создаём двух мастеров
        for name, phone, spec in [("Мастер Анна", "+79991111111", "парикмахер"),
                                   ("Мастер Ольга", "+79992222222", "маникюр")]:
            uid = conn.execute(
                "INSERT INTO users(name, phone, password_hash, role) VALUES (?,?,?,?)",
                (name, phone, hash_password("master123"), "master")
            ).lastrowid
            conn.execute("INSERT INTO masters(user_id, specialization) VALUES (?,?)", (uid, spec))
    conn.commit()
    conn.close()