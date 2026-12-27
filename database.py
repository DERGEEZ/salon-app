import sqlite3

DB_PATH = "salon.db"

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        phone TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        role TEXT NOT NULL DEFAULT 'client'
    );
    CREATE TABLE IF NOT EXISTS services (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        duration_min INTEGER NOT NULL,
        price INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS masters (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL,
        specialization TEXT,
        FOREIGN KEY(user_id) REFERENCES users(id)
    );
    CREATE TABLE IF NOT EXISTS appointments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        client_id INTEGER NOT NULL,
        master_id INTEGER NOT NULL,
        service_id INTEGER NOT NULL,
        start_time TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'booked',
        FOREIGN KEY(client_id) REFERENCES users(id),
        FOREIGN KEY(master_id) REFERENCES masters(id),
        FOREIGN KEY(service_id) REFERENCES services(id)
    );
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        appointment_id INTEGER NOT NULL,
        amount INTEGER NOT NULL,
        method TEXT DEFAULT 'cash',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY(appointment_id) REFERENCES appointments(id)
    );
     CREATE TABLE IF NOT EXISTS master_services (
        master_id INTEGER NOT NULL,
        service_id INTEGER NOT NULL,
        PRIMARY KEY (master_id, service_id),
        FOREIGN KEY(master_id) REFERENCES masters(id),
        FOREIGN KEY(service_id) REFERENCES services(id)
    );
    """)
    # демо-данные, если пусто
    cur.execute("SELECT COUNT(*) FROM services")
    if cur.fetchone()[0] == 0:
        cur.executemany(
            "INSERT INTO services(name, duration_min, price) VALUES (?,?,?)",
            [("Стрижка", 60, 1500), ("Окрашивание", 120, 4000), ("Маникюр", 90, 2000)]
        )
        # привязка мастеров к услугам (если ещё не заполнено)
    cur.execute("SELECT COUNT(*) FROM master_services")
    if cur.fetchone()[0] == 0:
        conn.commit()
        cur.execute("SELECT id, specialization FROM masters")
        masters = cur.fetchall()
        cur.execute("SELECT id, name FROM services")
        services = cur.fetchall()
        # Анна — парикмахер: стрижка + окрашивание
        for m in masters:
            for s in services:
                if m["specialization"] == "парикмахер" and s["name"] in ("Стрижка", "Окрашивание"):
                    cur.execute("INSERT OR IGNORE INTO master_services(master_id, service_id) VALUES (?,?)",
                                (m["id"], s["id"]))
                if m["specialization"] == "маникюр" and s["name"] == "Маникюр":
                    cur.execute("INSERT OR IGNORE INTO master_services(master_id, service_id) VALUES (?,?)",
                                (m["id"], s["id"]))
    conn.commit()
    conn.close()