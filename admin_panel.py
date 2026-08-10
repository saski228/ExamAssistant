import os
import secrets
from datetime import datetime

from app.config import settings
from main import ActivationCode, PLANS, SessionLocal, User


def clear_screen():
    os.system("cls")


def pause():
    input("\nНажмите Enter, чтобы продолжить...")


def format_date(value):
    if not value:
        return "—"
    return value.strftime("%d.%m.%Y %H:%M")


def check_pin() -> bool:
    expected = (settings.admin_pin or "").strip()
    if not expected:
        print("ADMIN_PIN не задан в .env — вход без PIN (небезопасно).")
        return True

    print("=" * 60)
    print("EXAMASSISTANT — ВХОД В АДМИНКУ")
    print("=" * 60)
    print()

    for attempt in range(1, 4):
        pin = input(f"Введите PIN ({attempt}/3): ").strip()
        if pin == expected:
            return True
        print("Неверный PIN.\n")

    print("Доступ запрещён.")
    return False


def generate_code(plan_key: str, duration_days: int) -> str:
    random_part = secrets.token_hex(4).upper()
    return f"EXAM-{plan_key.upper()}-{duration_days}D-{random_part}"


def get_plan_choice():
    paid_plans = [key for key in PLANS if key != "free"]

    print("Доступные тарифы:\n")
    for index, plan_key in enumerate(paid_plans, start=1):
        plan = PLANS[plan_key]
        print(
            f"{index}. {plan['name']} "
            f"— {plan['price']} ₽ / месяц "
            f"— {plan['monthly_limit']} запросов"
        )

    print("\n0. Отмена\n")
    choice = input("Выберите тариф: ").strip()
    if choice == "0":
        return None

    try:
        index = int(choice) - 1
        return paid_plans[index]
    except (ValueError, IndexError):
        print("\nОшибка: выберите номер тарифа из списка.")
        pause()
        return None


def create_activation_code():
    clear_screen()
    print("=" * 60)
    print("СОЗДАНИЕ КОДА АКТИВАЦИИ")
    print("=" * 60)
    print()

    plan_key = get_plan_choice()
    if not plan_key:
        return

    duration_text = input(
        "\nВведите срок действия тарифа в днях (например: 30, 90, 365): "
    ).strip()

    try:
        duration_days = int(duration_text)
        if duration_days < 1 or duration_days > 3650:
            raise ValueError
    except ValueError:
        print("\nОшибка: срок должен быть числом от 1 до 3650.")
        pause()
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

        plan = PLANS[plan_key]
        clear_screen()
        print("=" * 60)
        print("КОД УСПЕШНО СОЗДАН")
        print("=" * 60)
        print()
        print(f"Код:        {code_text}")
        print(f"Тариф:      {plan['name']}")
        print(f"Стоимость:  {plan['price']} ₽")
        print(f"Запросов:   {plan['monthly_limit']} в месяц")
        print(f"Срок:       {duration_days} дней")
        print()
        print("Отправь этот код пользователю после оплаты.")
        print("=" * 60)
    except Exception as error:
        print(f"\nОшибка при создании кода: {error}")
    finally:
        db.close()

    pause()


def show_all_codes():
    clear_screen()
    print("=" * 105)
    print("ВСЕ КОДЫ АКТИВАЦИИ")
    print("=" * 105)
    print()

    db = SessionLocal()
    try:
        codes = (
            db.query(ActivationCode)
            .order_by(ActivationCode.created_at.desc())
            .all()
        )
        if not codes:
            print("Коды пока не созданы.")
            pause()
            return

        print(
            f"{'КОД':<32} "
            f"{'ТАРИФ':<10} "
            f"{'ДНЕЙ':<7} "
            f"{'СТАТУС':<14} "
            f"{'СОЗДАН':<18} "
            f"{'ИСПОЛЬЗОВАН':<18}"
        )
        print("-" * 105)

        for item in codes:
            plan_name = PLANS.get(item.plan_key, {"name": item.plan_key})["name"]
            status = "Использован" if item.is_used else "Свободен"
            print(
                f"{item.code:<32} "
                f"{plan_name:<10} "
                f"{item.duration_days:<7} "
                f"{status:<14} "
                f"{format_date(item.created_at):<18} "
                f"{format_date(item.used_at):<18}"
            )

        print()
        print(f"Всего кодов: {len(codes)}")
    except Exception as error:
        print(f"\nОшибка: {error}")
    finally:
        db.close()

    pause()


def show_active_users():
    clear_screen()
    print("=" * 100)
    print("ПОЛЬЗОВАТЕЛИ И АКТИВНЫЕ ТАРИФЫ")
    print("=" * 100)
    print()

    db = SessionLocal()
    try:
        users = db.query(User).order_by(User.created_at.desc()).all()
        if not users:
            print("Пользователей пока нет.")
            pause()
            return

        print(
            f"{'EMAIL':<32} "
            f"{'ТАРИФ':<10} "
            f"{'ОСТАЛОСЬ':<11} "
            f"{'ЛИМИТ':<8} "
            f"{'ДОСТУП ДО':<16} "
            f"{'СОЗДАН':<16}"
        )
        print("-" * 100)

        now = datetime.utcnow()
        for user in users:
            plan = PLANS.get(user.plan, PLANS["free"])
            left = max(0, plan["monthly_limit"] - user.requests_used)

            if (
                user.plan != "free"
                and user.plan_expires_at
                and user.plan_expires_at < now
            ):
                access_text = "Истёк"
            elif user.plan_expires_at:
                access_text = user.plan_expires_at.strftime("%d.%m.%Y")
            else:
                access_text = "Free"

            print(
                f"{user.email[:31]:<32} "
                f"{plan['name']:<10} "
                f"{left:<11} "
                f"{plan['monthly_limit']:<8} "
                f"{access_text:<16} "
                f"{user.created_at.strftime('%d.%m.%Y'):<16}"
            )

        print()
        print(f"Всего пользователей: {len(users)}")
    except Exception as error:
        print(f"\nОшибка: {error}")
    finally:
        db.close()

    pause()


def show_used_codes_with_users():
    clear_screen()
    print("=" * 110)
    print("ИСПОЛЬЗОВАННЫЕ КОДЫ")
    print("=" * 110)
    print()

    db = SessionLocal()
    try:
        codes = (
            db.query(ActivationCode)
            .filter(ActivationCode.is_used == 1)
            .order_by(ActivationCode.used_at.desc())
            .all()
        )
        if not codes:
            print("Использованных кодов пока нет.")
            pause()
            return

        print(
            f"{'КОД':<32} "
            f"{'ТАРИФ':<10} "
            f"{'ДНЕЙ':<7} "
            f"{'ПОЛЬЗОВАТЕЛЬ':<32} "
            f"{'ИСПОЛЬЗОВАН':<18}"
        )
        print("-" * 110)

        for item in codes:
            user = (
                db.query(User)
                .filter(User.id == item.used_by_user_id)
                .first()
            )
            email = user.email if user else "Пользователь удалён"
            plan_name = PLANS.get(item.plan_key, {"name": item.plan_key})["name"]
            print(
                f"{item.code:<32} "
                f"{plan_name:<10} "
                f"{item.duration_days:<7} "
                f"{email[:31]:<32} "
                f"{format_date(item.used_at):<18}"
            )
    except Exception as error:
        print(f"\nОшибка: {error}")
    finally:
        db.close()

    pause()


def delete_unused_code():
    clear_screen()
    print("=" * 60)
    print("УДАЛЕНИЕ НЕИСПОЛЬЗОВАННОГО КОДА")
    print("=" * 60)
    print()

    code_text = input(
        "Введите код для удаления (или Enter — отмена): "
    ).strip().upper()
    if not code_text:
        return

    db = SessionLocal()
    try:
        activation_code = (
            db.query(ActivationCode)
            .filter(ActivationCode.code == code_text)
            .first()
        )
        if not activation_code:
            print("\nКод не найден.")
            pause()
            return
        if activation_code.is_used:
            print("\nНельзя удалить использованный код.")
            pause()
            return

        confirmation = input(
            f"\nУдалить код {activation_code.code}? (да/нет): "
        ).strip().lower()
        if confirmation != "да":
            print("\nУдаление отменено.")
            pause()
            return

        db.delete(activation_code)
        db.commit()
        print("\nКод успешно удалён.")
    except Exception as error:
        print(f"\nОшибка: {error}")
    finally:
        db.close()

    pause()


def main_menu():
    while True:
        clear_screen()
        print("=" * 60)
        print("EXAMASSISTANT — АДМИН-ПАНЕЛЬ")
        print("=" * 60)
        print()
        print("1. Создать код активации")
        print("2. Показать все коды")
        print("3. Показать всех пользователей и тарифы")
        print("4. Показать использованные коды")
        print("5. Удалить неиспользованный код")
        print("0. Выход")
        print()

        choice = input("Выберите действие: ").strip()

        if choice == "1":
            create_activation_code()
        elif choice == "2":
            show_all_codes()
        elif choice == "3":
            show_active_users()
        elif choice == "4":
            show_used_codes_with_users()
        elif choice == "5":
            delete_unused_code()
        elif choice == "0":
            print("\nАдмин-панель закрыта.")
            break
        else:
            print("\nНеверный выбор.")
            pause()


if __name__ == "__main__":
    # Важно: запускать из папки server
    if not check_pin():
        pause()
        raise SystemExit(1)
    main_menu()