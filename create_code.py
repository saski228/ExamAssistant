import secrets
import sys
from datetime import datetime

from main import ActivationCode, PLANS, SessionLocal


def generate_code(plan_key: str, duration_days: int) -> str:
    random_part = secrets.token_hex(4).upper()

    return (
        f"EXAM-{plan_key.upper()}-"
        f"{duration_days}D-{random_part}"
    )


def create_code(plan_key: str, duration_days: int):
    plan_key = plan_key.lower().strip()

    if plan_key not in PLANS:
        available = ", ".join(PLANS.keys())

        print(f"Ошибка: неизвестный тариф '{plan_key}'.")
        print(f"Доступные тарифы: {available}")
        return

    if plan_key == "free":
        print("Ошибка: для тарифа Free коды не создаются.")
        return

    if duration_days < 1 or duration_days > 3650:
        print("Ошибка: срок должен быть от 1 до 3650 дней.")
        return

    db = SessionLocal()

    try:
        code_text = generate_code(plan_key, duration_days)

        while (
            db.query(ActivationCode)
            .filter(ActivationCode.code == code_text)
            .first()
        ):
            code_text = generate_code(plan_key, duration_days)

        activation_code = ActivationCode(
            code=code_text,
            plan_key=plan_key,
            duration_days=duration_days,
            is_used=0,
            created_at=datetime.utcnow(),
        )

        db.add(activation_code)
        db.commit()

        print()
        print("=" * 55)
        print("КОД УСПЕШНО СОЗДАН")
        print("=" * 55)
        print(f"Код:    {code_text}")
        print(f"Тариф:  {PLANS[plan_key]['name']}")
        print(f"Срок:   {duration_days} дней")
        print("=" * 55)
        print()

    finally:
        db.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print()
        print("Использование:")
        print("py -3.12 create_code.py ТАРИФ ДНЕЙ")
        print()
        print("Примеры:")
        print("py -3.12 create_code.py start 30")
        print("py -3.12 create_code.py student 30")
        print("py -3.12 create_code.py pro 90")
        print()
        sys.exit(1)

    plan = sys.argv[1]

    try:
        days = int(sys.argv[2])
    except ValueError:
        print("Ошибка: количество дней должно быть числом.")
        sys.exit(1)

    create_code(plan, days)