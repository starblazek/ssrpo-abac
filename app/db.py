"""Слой работы с SQLite: схема, хэширование паролей, сидирование демо-данных."""

from __future__ import annotations

import hashlib
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "abac_demo.db"
DEMO_PASSWORD = "demo"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def hash_password(password: str, salt: str | None = None) -> str:
    """Хэширование пароля с солью (PBKDF2-SHA256)."""
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return f"{salt}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    if "$" not in stored_hash:
        return False
    salt, _ = stored_hash.split("$", 1)
    expected = hash_password(password, salt)
    return secrets.compare_digest(expected, stored_hash)


def get_db_path() -> Path:
    env_path = os.getenv("ABAC_DB_PATH")
    return Path(env_path) if env_path else DEFAULT_DB_PATH


@contextmanager
def get_connection(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    path = db_path or get_db_path()
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path | None = None) -> None:
    """Создать таблицы и заполнить демонстрационными данными при первом запуске."""
    with get_connection(db_path) as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL,
                work_type TEXT NOT NULL,
                district TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tickets (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                work_type TEXT NOT NULL,
                district TEXT NOT NULL,
                status TEXT NOT NULL,
                created_by TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                user_id INTEGER,
                username TEXT NOT NULL,
                role TEXT NOT NULL,
                ticket_id INTEGER,
                action TEXT NOT NULL,
                allowed INTEGER NOT NULL,
                policy_id TEXT,
                reason TEXT NOT NULL
            );
            """
        )

        user_count = conn.execute("SELECT COUNT(*) AS cnt FROM users").fetchone()["cnt"]
        if user_count == 0:
            _seed_users(conn)

        ticket_count = conn.execute("SELECT COUNT(*) AS cnt FROM tickets").fetchone()["cnt"]
        if ticket_count == 0:
            _seed_tickets(conn)


def _seed_users(conn: sqlite3.Connection) -> None:
    pw_hash = hash_password(DEMO_PASSWORD)
    users = [
        # Руководители отделов: work_type = свой отдел, district = "*" (любой район)
        ("mgr_elec", pw_hash, "Иванов Алексей Петрович", "manager", "electricity", "*"),
        ("mgr_water", pw_hash, "Петрова Елена Сергеевна", "manager", "water", "*"),
        ("mgr_impr", pw_hash, "Соколов Дмитрий Михайлович", "manager", "improvement", "*"),
        # Исполнители отделов: work_type = свой отдел, district = свой район
        ("exec_elec_north", pw_hash, "Сидоров Кирилл Викторович", "executor", "electricity", "north"),
        ("exec_elec_center", pw_hash, "Орлова Мария Игоревна", "executor", "electricity", "center"),
        ("exec_water_north", pw_hash, "Волков Игорь Николаевич", "executor", "water", "north"),
        ("exec_impr_south", pw_hash, "Новикова Татьяна Андреевна", "executor", "improvement", "south"),
        # Проверяющие: work_type = "*" (любой вид работ), district = свой район
        ("insp_north", pw_hash, "Козлов Виктор Григорьевич", "inspector", "*", "north"),
        ("insp_center", pw_hash, "Морозова Ольга Леонидовна", "inspector", "*", "center"),
        ("insp_south", pw_hash, "Лебедев Сергей Павлович", "inspector", "*", "south"),
    ]
    conn.executemany(
        """
        INSERT INTO users (username, password_hash, full_name, role, work_type, district)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        users,
    )


def _seed_tickets(conn: sqlite3.Connection) -> None:
    now = _utc_now()
    tickets = [
        # Электрика — Северный (все 4 статуса для удобной демонстрации исполнителю)
        (
            "Не горит фонарь у дома №12 по ул. Северной",
            "Во дворе между 2 и 3 подъездом перегорел уличный светильник.",
            "electricity",
            "north",
            "created",
            "Житель дома",
            now,
            now,
        ),
        (
            "Замена автомата в щитке (пр. Мира, 45)",
            "Периодически выбивает автомат освещения на 4 этаже.",
            "electricity",
            "north",
            "in_progress",
            "Диспетчерская",
            now,
            now,
        ),
        (
            "Ремонт освещения на остановке «Северная»",
            "Восстановлено питание светодиодных панелей остановочного павильона.",
            "electricity",
            "north",
            "completed",
            "Диспетчерская",
            now,
            now,
        ),
        (
            "Замена кабеля на вводе в школу №7",
            "Кабель заменён, проверено сопротивление изоляции, акт подписан.",
            "electricity",
            "north",
            "confirmed",
            "Администрация района",
            now,
            now,
        ),
        # Электрика — Центральный и Южный
        (
            "Искрит распределительная коробка на пл. Ленина, 3",
            "Необходима срочная проверка и перетяжка клемм.",
            "electricity",
            "center",
            "created",
            "Житель дома",
            now,
            now,
        ),
        (
            "Восстановлена подсветка фасада библиотеки",
            "Заменён блок питания архитектурной подсветки.",
            "electricity",
            "center",
            "completed",
            "Культурный центр",
            now,
            now,
        ),
        (
            "Обрыв линии освещения в парке «Южный»",
            "Ведутся работы по восстановлению пролёта после ветра.",
            "electricity",
            "south",
            "in_progress",
            "Диспетчерская",
            now,
            now,
        ),
        # Водоснабжение — Северный и Центральный
        (
            "Устранена течь стояка ХВС (ул. Лесная, 8)",
            "Заменён аварийный участок трубы и запорный вентиль.",
            "water",
            "north",
            "completed",
            "Управляющая компания",
            now,
            now,
        ),
        (
            "Промывка участка водопровода на ул. Заводской",
            "Плановое снижение давления, работает бригада №2.",
            "water",
            "north",
            "in_progress",
            "Диспетчерская",
            now,
            now,
        ),
        (
            "Слабый напор воды в доме №19 (Центральный)",
            "На верхних этажах в вечерние часы падает давление.",
            "water",
            "center",
            "created",
            "Житель дома",
            now,
            now,
        ),
        # Благоустройство — Южный
        (
            "Уборка поваленных веток во дворе ул. Южной, 14",
            "Ветки распилены и вывезены, площадка очищена.",
            "improvement",
            "south",
            "completed",
            "Житель дома",
            now,
            now,
        ),
        (
            "Ремонт скамеек в сквере им. Гагарина",
            "Требуется замена трёх сломанных досок и покраска.",
            "improvement",
            "south",
            "created",
            "Администрация района",
            now,
            now,
        ),
    ]
    conn.executemany(
        """
        INSERT INTO tickets (title, description, work_type, district, status, created_by, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        tickets,
    )


def log_audit(
    conn: sqlite3.Connection,
    user: dict[str, Any],
    ticket_id: int | None,
    action: str,
    allowed: bool,
    policy_id: str | None,
    reason: str,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_log (created_at, user_id, username, role, ticket_id, action, allowed, policy_id, reason)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            _utc_now(),
            user.get("id"),
            user.get("username", "anonymous"),
            user.get("role", "anonymous"),
            ticket_id,
            action,
            1 if allowed else 0,
            policy_id,
            reason,
        ),
    )


def row_to_user(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "username": row["username"],
        "full_name": row["full_name"],
        "role": row["role"],
        "work_type": row["work_type"],
        "district": row["district"],
    }


def row_to_ticket(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "title": row["title"],
        "description": row["description"],
        "work_type": row["work_type"],
        "district": row["district"],
        "status": row["status"],
        "created_by": row["created_by"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
