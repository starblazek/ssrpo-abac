"""Декларативный движок атрибутной модели доступа (ABAC).

Субъект (пользователь) описывается атрибутами:
  - role:      роль ("manager" | "executor" | "inspector")
  - work_type: вид работ / отдел (или "*" / None — любой)
  - district:  район города (или "*" / None — любой)

Объект (заявка) описывается атрибутами:
  - work_type: вид работ
  - district:  район города
  - status:    текущий статус ("created" | "in_progress" | "completed" | "confirmed")

Специальное значение "*" (либо отсутствие атрибута / None) означает «любое значение».
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

WILDCARD = "*"

# Справочники предметной области
ROLES: dict[str, str] = {
    "manager": "Руководитель отдела",
    "executor": "Исполнитель отдела",
    "inspector": "Проверяющий",
}

WORK_TYPES: dict[str, str] = {
    "electricity": "Электрика",
    "water": "Водоснабжение",
    "improvement": "Благоустройство",
}

DISTRICTS: dict[str, str] = {
    "north": "Северный",
    "center": "Центральный",
    "south": "Южный",
}

STATUSES: dict[str, str] = {
    "created": "создана",
    "in_progress": "в работе",
    "completed": "выполнена",
    "confirmed": "подтверждена",
}

ACTIONS: dict[str, dict[str, Any]] = {
    "view": {
        "label": "Просмотр",
        "target_status": None,
        "kind": "read",
    },
    "start_work": {
        "label": "Взять в работу",
        "target_status": "in_progress",
        "kind": "forward",
    },
    "return_to_created": {
        "label": "Вернуть в «создана»",
        "target_status": "created",
        "kind": "rollback",
    },
    "complete": {
        "label": "Отметить выполненной",
        "target_status": "completed",
        "kind": "forward",
    },
    "return_to_work": {
        "label": "Вернуть в работу",
        "target_status": "in_progress",
        "kind": "rollback",
    },
    "confirm": {
        "label": "Подтвердить",
        "target_status": "confirmed",
        "kind": "confirm",
    },
}

MUTATION_ACTIONS: tuple[str, ...] = (
    "start_work",
    "return_to_created",
    "complete",
    "return_to_work",
    "confirm",
)


@dataclass(frozen=True)
class PolicyRule:
    """Одно декларативное правило политики ABAC (эффект всегда ALLOW)."""

    id: str
    title: str
    description: str
    role: str
    actions: tuple[str, ...]
    match_work_type: bool
    match_district: bool
    allowed_statuses: tuple[str, ...]  # (WILDCARD,) — любой статус

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class AccessDecision:
    """Результат проверки доступа с объяснением причины."""

    allowed: bool
    action: str
    policy_id: str | None
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "action": self.action,
            "action_label": ACTIONS.get(self.action, {}).get("label", self.action),
            "target_status": ACTIONS.get(self.action, {}).get("target_status"),
            "policy_id": self.policy_id,
            "reason": self.reason,
        }


# Декларативный реестр политик (default-deny: всё, что не разрешено правилом, запрещено).
POLICIES: tuple[PolicyRule, ...] = (
    PolicyRule(
        id="P1_MANAGER_VIEW",
        title="Руководитель: просмотр заявок отдела",
        description=(
            "Руководитель отдела может просматривать все заявки по виду работ "
            "своего отдела во всех районах (district = *) и в любом статусе."
        ),
        role="manager",
        actions=("view",),
        match_work_type=True,
        match_district=True,  # у руководителя district = "*", поэтому совпадает любой район
        allowed_statuses=(WILDCARD,),
    ),
    PolicyRule(
        id="P2_EXECUTOR_VIEW",
        title="Исполнитель: просмотр заявок отдела и района",
        description=(
            "Исполнитель отдела может просматривать все заявки по виду работ "
            "своего отдела и району, за которым он закреплён, в любом статусе."
        ),
        role="executor",
        actions=("view",),
        match_work_type=True,
        match_district=True,
        allowed_statuses=(WILDCARD,),
    ),
    PolicyRule(
        id="P3_EXECUTOR_START",
        title="Исполнитель: взять заявку в работу",
        description=(
            "Перевод заявки своего отдела и района из статуса «создана» в «в работе»."
        ),
        role="executor",
        actions=("start_work",),
        match_work_type=True,
        match_district=True,
        allowed_statuses=("created",),
    ),
    PolicyRule(
        id="P4_EXECUTOR_COMPLETE_OR_RETURN_CREATED",
        title="Исполнитель: завершить или вернуть в «создана»",
        description=(
            "Из статуса «в работе» исполнитель может перевести заявку своего отдела "
            "и района в «выполнена» либо вернуть обратно в «создана»."
        ),
        role="executor",
        actions=("complete", "return_to_created"),
        match_work_type=True,
        match_district=True,
        allowed_statuses=("in_progress",),
    ),
    PolicyRule(
        id="P5_EXECUTOR_RETURN_WORK",
        title="Исполнитель: вернуть выполненную заявку в работу",
        description=(
            "Пока заявка не подтверждена проверяющим (статус «выполнена»), "
            "исполнитель своего отдела и района может вернуть её в статус «в работе»."
        ),
        role="executor",
        actions=("return_to_work",),
        match_work_type=True,
        match_district=True,
        allowed_statuses=("completed",),
    ),
    PolicyRule(
        id="P6_INSPECTOR_VIEW",
        title="Проверяющий: просмотр выполненных заявок района",
        description=(
            "Проверяющий может просматривать только выполненные заявки любых видов "
            "работ (work_type = *) по району, за которым он закреплён."
        ),
        role="inspector",
        actions=("view",),
        match_work_type=True,  # у проверяющего work_type = "*", поэтому совпадает любой вид работ
        match_district=True,
        allowed_statuses=("completed",),
    ),
    PolicyRule(
        id="P7_INSPECTOR_CONFIRM",
        title="Проверяющий: подтверждение выполненной заявки",
        description=(
            "Проверяющий может подтверждать только выполненные заявки любых видов "
            "работ (work_type = *) по своему району: «выполнена» → «подтверждена»."
        ),
        role="inspector",
        actions=("confirm",),
        match_work_type=True,
        match_district=True,
        allowed_statuses=("completed",),
    ),
)


def is_wildcard(value: str | None) -> bool:
    """Возвращает True, если атрибут субъекта задан как «любое значение»."""
    return value is None or value == "" or value == WILDCARD


def attr_matches(subject_value: str | None, resource_value: str) -> bool:
    """Сравнение атрибута субъекта и объекта с поддержкой '*' / None."""
    if is_wildcard(subject_value):
        return True
    return subject_value == resource_value


def status_matches(allowed_statuses: tuple[str, ...], ticket_status: str) -> bool:
    if WILDCARD in allowed_statuses:
        return True
    return ticket_status in allowed_statuses


def format_attr(value: str | None, catalog: dict[str, str]) -> str:
    if is_wildcard(value):
        return "любой (*)"
    return catalog.get(value or "", str(value))


def evaluate(
    subject: dict[str, Any],
    action: str,
    resource: dict[str, Any],
) -> AccessDecision:
    """Оценить доступ субъекта к ресурсу для указанного действия.

    Возвращает AccessDecision(allowed, action, policy_id, reason).
    Принцип работы: default-deny — доступ разрешён только при полном
    совпадении хотя бы одного правила из POLICIES.
    """
    if action not in ACTIONS:
        return AccessDecision(
            allowed=False,
            action=action,
            policy_id=None,
            reason=f"Неизвестное действие «{action}».",
        )

    role = subject.get("role")
    s_work_type = subject.get("work_type")
    s_district = subject.get("district")

    r_work_type = resource.get("work_type")
    r_district = resource.get("district")
    r_status = resource.get("status")

    if not r_work_type or not r_district or not r_status:
        return AccessDecision(
            allowed=False,
            action=action,
            policy_id=None,
            reason="У объекта отсутствуют обязательные атрибуты (work_type, district, status).",
        )

    candidate_rules = [
        rule for rule in POLICIES if rule.role == role and action in rule.actions
    ]

    if not candidate_rules:
        role_label = ROLES.get(str(role), str(role))
        action_label = ACTIONS[action]["label"]
        return AccessDecision(
            allowed=False,
            action=action,
            policy_id=None,
            reason=f"Роль «{role_label}» не имеет политики для действия «{action_label}».",
        )

    # Проверяем совпадение всех правил-кандидатов
    for rule in candidate_rules:
        work_ok = (not rule.match_work_type) or attr_matches(s_work_type, r_work_type)
        district_ok = (not rule.match_district) or attr_matches(s_district, r_district)
        status_ok = status_matches(rule.allowed_statuses, r_status)
        if work_ok and district_ok and status_ok:
            return AccessDecision(
                allowed=True,
                action=action,
                policy_id=rule.id,
                reason=f"Разрешено политикой {rule.id}: {rule.title}.",
            )

    # Формируем понятную причину отказа по первому правилу-кандидату
    rule = candidate_rules[0]
    reasons: list[str] = []

    if rule.match_work_type and not attr_matches(s_work_type, r_work_type):
        reasons.append(
            f"вид работ заявки «{WORK_TYPES.get(r_work_type, r_work_type)}», "
            f"у пользователя «{format_attr(s_work_type, WORK_TYPES)}»"
        )

    if rule.match_district and not attr_matches(s_district, r_district):
        reasons.append(
            f"район заявки «{DISTRICTS.get(r_district, r_district)}», "
            f"у пользователя «{format_attr(s_district, DISTRICTS)}»"
        )

    if not status_matches(rule.allowed_statuses, r_status):
        allowed_labels = ", ".join(
            f"«{STATUSES.get(s, s)}»" for s in rule.allowed_statuses
        )
        current_label = STATUSES.get(r_status, r_status)
        if r_status == "confirmed":
            reasons.append(
                f"заявка уже имеет финальный статус «{current_label}» "
                f"(допустимо только для статуса: {allowed_labels})"
            )
        else:
            reasons.append(
                f"статус заявки «{current_label}» не подходит "
                f"(требуется: {allowed_labels})"
            )

    detail = "; ".join(reasons) if reasons else "условия политики не выполнены"
    return AccessDecision(
        allowed=False,
        action=action,
        policy_id=rule.id,
        reason=f"Отказано ({rule.id}): {detail}.",
    )


def evaluate_all_actions(
    subject: dict[str, Any],
    resource: dict[str, Any],
) -> dict[str, dict[str, Any]]:
    """Вернуть словарь решений ABAC для всех действий над заявкой."""
    return {
        action: evaluate(subject, action, resource).to_dict()
        for action in ("view", *MUTATION_ACTIONS)
    }


def list_policies() -> list[dict[str, Any]]:
    """Список всех декларативных политик для отображения в UI и API."""
    result = []
    for rule in POLICIES:
        data = rule.to_dict()
        data["role_label"] = ROLES.get(rule.role, rule.role)
        data["action_labels"] = [ACTIONS[a]["label"] for a in rule.actions]
        data["allowed_status_labels"] = [
            "любой (*)" if s == WILDCARD else STATUSES.get(s, s)
            for s in rule.allowed_statuses
        ]
        result.append(data)
    return result
