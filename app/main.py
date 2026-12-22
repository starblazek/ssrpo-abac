"""FastAPI-приложение с проверкой атрибутного доступа (ABAC) и SQLite."""

from __future__ import annotations

import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .abac import (
    ACTIONS,
    DISTRICTS,
    MUTATION_ACTIONS,
    ROLES,
    STATUSES,
    WILDCARD,
    WORK_TYPES,
    evaluate,
    evaluate_all_actions,
    format_attr,
    list_policies,
)
from .db import (
    DEMO_PASSWORD,
    _utc_now,
    get_connection,
    init_db,
    log_audit,
    row_to_ticket,
    row_to_user,
    verify_password,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
SESSION_COOKIE_NAME = "session_token"


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="ABAC Заявки",
    description="Веб-приложение с системой заявок и атрибутной моделью доступа (ABAC).",
    version="1.0.0",
    lifespan=lifespan,
)

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


# --- Pydantic-схемы ---


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class CreateTicketRequest(BaseModel):
    title: str = Field(..., min_length=3, max_length=160)
    description: str = Field(default="", max_length=1000)
    work_type: str
    district: str
    created_by: str | None = Field(default=None, max_length=100)

    @field_validator("title")
    @classmethod
    def validate_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 3:
            raise ValueError("Заголовок должен содержать минимум 3 символа (не считая пробелов).")
        return cleaned


class TicketActionRequest(BaseModel):
    action: str


# --- Вспомогательные функции ---


def enrich_user(user: dict[str, Any]) -> dict[str, Any]:
    return {
        **user,
        "role_label": ROLES.get(user["role"], user["role"]),
        "work_type_label": format_attr(user["work_type"], WORK_TYPES),
        "district_label": format_attr(user["district"], DISTRICTS),
    }


def enrich_ticket(ticket: dict[str, Any], user: dict[str, Any] | None = None) -> dict[str, Any]:
    data = {
        **ticket,
        "work_type_label": WORK_TYPES.get(ticket["work_type"], ticket["work_type"]),
        "district_label": DISTRICTS.get(ticket["district"], ticket["district"]),
        "status_label": STATUSES.get(ticket["status"], ticket["status"]),
    }
    if user is not None:
        data["permissions"] = evaluate_all_actions(user, ticket)
    return data


def _extract_token(
    authorization: str | None,
    session_token: str | None,
) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip()
    if session_token:
        return session_token
    return None


def get_current_user(
    authorization: str | None = Header(default=None),
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> dict[str, Any]:
    token = _extract_token(authorization, session_token)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Требуется авторизация.",
        )

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.full_name, u.role, u.work_type, u.district
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Сессия недействительна или завершена.",
        )
    return enrich_user(row_to_user(row))


def get_optional_user(
    authorization: str | None = Header(default=None),
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> dict[str, Any] | None:
    token = _extract_token(authorization, session_token)
    if not token:
        return None
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, u.full_name, u.role, u.work_type, u.district
            FROM sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.token = ?
            """,
            (token,),
        ).fetchone()
    return enrich_user(row_to_user(row)) if row else None


# --- Маршруты UI ---


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


# --- Метаданные и авторизация ---


@app.get("/api/meta")
def get_meta() -> dict[str, Any]:
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, username, full_name, role, work_type, district
            FROM users
            ORDER BY
                CASE role WHEN 'manager' THEN 1 WHEN 'executor' THEN 2 ELSE 3 END,
                id
            """
        ).fetchall()

    return {
        "wildcard": WILDCARD,
        "demo_password": DEMO_PASSWORD,
        "roles": ROLES,
        "work_types": WORK_TYPES,
        "districts": DISTRICTS,
        "statuses": STATUSES,
        "actions": ACTIONS,
        "mutation_actions": list(MUTATION_ACTIONS),
        "users": [enrich_user(row_to_user(r)) for r in rows],
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE username = ?",
            (payload.username.strip(),),
        ).fetchone()
        if row is None or not verify_password(payload.password, row["password_hash"]):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный логин или пароль.",
            )

        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, row["id"], _utc_now()),
        )
        user = enrich_user(row_to_user(row))

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
    )
    return {"token": token, "user": user}


@app.post("/api/auth/logout")
def logout(
    response: Response,
    authorization: str | None = Header(default=None),
    session_token: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> dict[str, bool]:
    token = _extract_token(authorization, session_token)
    if token:
        with get_connection() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    response.delete_cookie(SESSION_COOKIE_NAME)
    return {"ok": True}


@app.get("/api/auth/me")
def get_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user}


# --- Заявки ---


@app.get("/api/tickets")
def list_tickets(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Возвращает только те заявки, на просмотр которых пользователь имеет право по ABAC."""
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()

    total_count = len(rows)
    visible: list[dict[str, Any]] = []
    for row in rows:
        ticket = row_to_ticket(row)
        view_decision = evaluate(user, "view", ticket)
        if view_decision.allowed:
            visible.append(enrich_ticket(ticket, user))

    return {
        "items": visible,
        "visible_count": len(visible),
        "total_count": total_count,
        "hidden_count": total_count - len(visible),
    }


@app.get("/api/tickets/{ticket_id}")
def get_ticket(
    ticket_id: int,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Строгая проверка ABAC при прямом запросе конкретной заявки."""
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Заявка не найдена.")

        ticket = row_to_ticket(row)
        decision = evaluate(user, "view", ticket)
        log_audit(conn, user, ticket_id, "view", decision.allowed, decision.policy_id, decision.reason)

    if not decision.allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=decision.to_dict(),
        )
    return {"item": enrich_ticket(ticket, user), "decision": decision.to_dict()}


@app.post("/api/tickets", status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: CreateTicketRequest,
    user: dict[str, Any] | None = Depends(get_optional_user),
) -> dict[str, Any]:
    """Подача новой заявки в систему (начальный статус: «создана»)."""
    if payload.work_type not in WORK_TYPES:
        raise HTTPException(status_code=400, detail="Неизвестный вид работ.")
    if payload.district not in DISTRICTS:
        raise HTTPException(status_code=400, detail="Неизвестный район города.")

    now = _utc_now()
    author = (
        payload.created_by.strip()
        if payload.created_by and payload.created_by.strip()
        else (user["full_name"] if user else "Житель города")
    )

    with get_connection() as conn:
        cursor = conn.execute(
            """
            INSERT INTO tickets (title, description, work_type, district, status, created_by, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'created', ?, ?, ?)
            """,
            (
                payload.title.strip(),
                payload.description.strip(),
                payload.work_type,
                payload.district,
                author,
                now,
                now,
            ),
        )
        new_id = int(cursor.lastrowid)
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (new_id,)).fetchone()
        log_audit(
            conn,
            user or {"id": None, "username": author, "role": "citizen"},
            new_id,
            "create",
            True,
            "PUBLIC_INTAKE",
            "Подача новой заявки в систему со статусом «создана».",
        )

    ticket = row_to_ticket(row)
    return {"item": enrich_ticket(ticket, user)}


@app.post("/api/tickets/{ticket_id}/action")
def perform_ticket_action(
    ticket_id: int,
    payload: TicketActionRequest,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Выполнить действие над заявкой (строгая проверка ABAC на бэкенде)."""
    action = payload.action.strip()
    if action not in MUTATION_ACTIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Недопустимое действие «{action}».",
        )

    conflict = False
    denied_decision = None

    with get_connection() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Заявка не найдена.")

        ticket = row_to_ticket(row)
        decision = evaluate(user, action, ticket)

        if not decision.allowed:
            log_audit(
                conn,
                user,
                ticket_id,
                action,
                False,
                decision.policy_id,
                decision.reason,
            )
            denied_decision = decision
        else:
            target_status = ACTIONS[action]["target_status"]
            old_status = ticket["status"]
            now = _utc_now()
            cursor = conn.execute(
                "UPDATE tickets SET status = ?, updated_at = ? WHERE id = ? AND status = ?",
                (target_status, now, ticket_id, old_status),
            )
            if cursor.rowcount == 0:
                conflict = True
                log_audit(
                    conn,
                    user,
                    ticket_id,
                    action,
                    False,
                    decision.policy_id,
                    "Конфликт: статус заявки был изменён другим запросом. Обновите страницу и повторите попытку.",
                )
            else:
                log_audit(
                    conn,
                    user,
                    ticket_id,
                    action,
                    True,
                    decision.policy_id,
                    decision.reason,
                )
                updated_row = conn.execute("SELECT * FROM tickets WHERE id = ?", (ticket_id,)).fetchone()

    # Исключения выбрасываются после выхода из транзакции, чтобы запись в audit_log гарантированно сохранилась.
    if denied_decision is not None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=denied_decision.to_dict(),
        )

    if conflict:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "reason": "Конфликт: статус заявки был изменён другим запросом. Обновите страницу и повторите попытку.",
                "action": action,
                "policy_id": decision.policy_id,
            },
        )

    updated_ticket = row_to_ticket(updated_row)
    still_visible = evaluate(user, "view", updated_ticket).allowed
    return {
        "item": enrich_ticket(updated_ticket, user),
        "old_status": old_status,
        "new_status": target_status,
        "still_visible": still_visible,
        "decision": decision.to_dict(),
    }


# --- Отладчик ABAC, политики и журнал доступа ---


@app.get("/api/debug/access-matrix")
def get_access_matrix(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Матрица решений ABAC по всем заявкам в системе (без описаний скрытых заявок)."""
    with get_connection() as conn:
        rows = conn.execute("SELECT * FROM tickets ORDER BY id DESC").fetchall()

    matrix = []
    for row in rows:
        ticket = row_to_ticket(row)
        permissions = evaluate_all_actions(user, ticket)
        matrix.append(
            {
                "id": ticket["id"],
                "title": ticket["title"] if permissions["view"]["allowed"] else f"Скрытая заявка #{ticket['id']}",
                "work_type": ticket["work_type"],
                "work_type_label": WORK_TYPES.get(ticket["work_type"], ticket["work_type"]),
                "district": ticket["district"],
                "district_label": DISTRICTS.get(ticket["district"], ticket["district"]),
                "status": ticket["status"],
                "status_label": STATUSES.get(ticket["status"], ticket["status"]),
                "permissions": permissions,
            }
        )

    return {"user": user, "items": matrix}


@app.get("/api/policies")
def get_policies() -> dict[str, Any]:
    return {"items": list_policies()}


@app.get("/api/audit")
def get_audit(limit: int = 80, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    safe_limit = max(1, min(limit, 200))
    with get_connection() as conn:
        rows = conn.execute(
            """
            SELECT id, created_at, user_id, username, role, ticket_id, action, allowed, policy_id, reason
            FROM audit_log
            ORDER BY id DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()

    items = []
    for row in rows:
        action = row["action"]
        items.append(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "username": row["username"],
                "role": row["role"],
                "role_label": ROLES.get(row["role"], "Подача заявки" if row["role"] == "citizen" else row["role"]),
                "ticket_id": row["ticket_id"],
                "action": action,
                "action_label": "Создание заявки" if action == "create" else ACTIONS.get(action, {}).get("label", action),
                "allowed": bool(row["allowed"]),
                "policy_id": row["policy_id"],
                "reason": row["reason"],
            }
        )
    return {"items": items}
