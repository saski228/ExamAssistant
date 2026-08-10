import os
import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel, Field, validator
from sqlalchemy import Column, DateTime, Integer, String, Text, create_engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.config import settings
from app.services.ai_service import ask_ai
from app.services.email_service import send_verification_email


# ============================================================
# CONFIG
# ============================================================

load_dotenv()

JWT_SECRET = os.getenv("JWT_SECRET", settings.jwt_secret or "CHANGE_ME")
JWT_ALGORITHM = "HS256"
TOKEN_EXPIRE_DAYS = int(os.getenv("TOKEN_EXPIRE_DAYS", "30"))

DATABASE_URL = os.getenv("DATABASE_URL", settings.database_url or "sqlite:///./examassistant.db")

PASSWORD_MAX_LENGTH = 64

VERIFICATION_CODE_EXPIRE_MINUTES = 10
VERIFICATION_MAX_ATTEMPTS = 5
VERIFICATION_RESEND_DELAY_SECONDS = 60


# ============================================================
# TARIFFS
# ============================================================

PLANS = {
    "free": {
        "name": "Free",
        "price": 0,
        "monthly_limit": 30,
        "description": "Для знакомства с приложением",
    },
    "start": {
        "name": "Start",
        "price": 199,
        "monthly_limit": 150,
        "description": "Для регулярных коротких запросов",
    },
    "student": {
        "name": "Student",
        "price": 399,
        "monthly_limit": 500,
        "description": "Для учёбы и активной подготовки",
    },
    "pro": {
        "name": "Pro",
        "price": 699,
        "monthly_limit": 1500,
        "description": "Для интенсивной работы",
    },
}


# ============================================================
# DATABASE
# ============================================================

connect_args = {"check_same_thread": False} if "sqlite" in DATABASE_URL else {}

engine = create_engine(
    DATABASE_URL,
    connect_args=connect_args,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)

Base = declarative_base()


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)

    plan = Column(String(30), default="free", nullable=False)
    plan_expires_at = Column(DateTime, nullable=True)

    requests_used = Column(Integer, default=0, nullable=False)
    usage_month = Column(String(7), nullable=True)

    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime, nullable=True)

    email_verified = Column(Integer, default=0, nullable=False)
    verification_code = Column(String(64), nullable=True)
    verification_expires_at = Column(DateTime, nullable=True)
    verification_attempts = Column(Integer, default=0, nullable=False)
    verification_last_sent_at = Column(DateTime, nullable=True)


class HistoryItem(Base):
    __tablename__ = "history"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, index=True, nullable=False)
    question = Column(Text, nullable=False)
    answer = Column(Text, nullable=False)
    mode = Column(String(30), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class ActivationCode(Base):
    __tablename__ = "activation_codes"

    id = Column(Integer, primary_key=True, index=True)
    code = Column(String(100), unique=True, index=True, nullable=False)
    plan_key = Column(String(30), nullable=False)
    duration_days = Column(Integer, nullable=False)
    is_used = Column(Integer, default=0, nullable=False)
    used_by_user_id = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    used_at = Column(DateTime, nullable=True)


Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ============================================================
# AUTH
# ============================================================

security = HTTPBearer()


def hash_password(password: str) -> str:
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError("Пароль не должен быть длиннее 64 символов")

    salt = secrets.token_bytes(16)
    password_hash = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=64,
    )
    return (
        base64.b64encode(salt).decode("utf-8")
        + "$"
        + base64.b64encode(password_hash).decode("utf-8")
    )


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        if len(password) > PASSWORD_MAX_LENGTH:
            return False

        salt_text, hash_text = stored_hash.split("$", 1)
        salt = base64.b64decode(salt_text.encode("utf-8"))
        expected_hash = base64.b64decode(hash_text.encode("utf-8"))

        actual_hash = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=2**14,
            r=8,
            p=1,
            dklen=64,
        )
        return hmac.compare_digest(actual_hash, expected_hash)
    except Exception:
        return False


def create_access_token(user_id: int) -> str:
    expires = datetime.utcnow() + timedelta(days=TOKEN_EXPIRE_DAYS)
    payload = {
        "sub": str(user_id),
        "exp": expires,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Неверный токен авторизации",
            )
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Срок действия сессии истёк. Войдите снова.",
        )

    user = db.query(User).filter(User.id == int(user_id)).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Пользователь не найден",
        )
    return user


# ============================================================
# SCHEMAS
# ============================================================

class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(min_length=6, max_length=64)

    @validator("email")
    def validate_email(cls, v):
        if "@" not in v or "." not in v:
            raise ValueError("Некорректный email адрес")
        return v.lower().strip()


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(min_length=6, max_length=64)

    @validator("email")
    def validate_email(cls, v):
        if "@" not in v or "." not in v:
            raise ValueError("Некорректный email адрес")
        return v.lower().strip()


class AuthResponse(BaseModel):
    access_token: str
    token_type: str
    user: dict


class QuestionRequest(BaseModel):
    text: str = Field(min_length=3, max_length=12000)
    mode: str = Field(default="study", max_length=30)
    verbosity: str = Field(default="short", max_length=20)


class QuestionResponse(BaseModel):
    answer: str
    requests_used: int
    requests_limit: int
    requests_left: int


class ActivateCodeRequest(BaseModel):
    code: str = Field(..., min_length=5, max_length=100)


class VerifyEmailRequest(BaseModel):
    code: str = Field(..., min_length=6, max_length=6)


class AdminCreateCodeRequest(BaseModel):
    plan_key: str = Field(..., min_length=3, max_length=30)
    duration_days: int = Field(..., ge=1, le=3650)


class AdminCreateCodeResponse(BaseModel):
    code: str
    plan_key: str
    plan_name: str
    duration_days: int
    monthly_limit: int
    price: int


# ============================================================
# HELPERS
# ============================================================

def create_verification_code() -> str:
    return str(secrets.randbelow(900000) + 100000)


def setup_verification_code(user: User) -> str:
    code = create_verification_code()
    user.verification_code = code
    user.verification_expires_at = datetime.utcnow() + timedelta(
        minutes=VERIFICATION_CODE_EXPIRE_MINUTES
    )
    user.verification_attempts = 0
    user.verification_last_sent_at = datetime.utcnow()
    return code


def is_email_verified(user: User):
    if not user.email_verified:
        raise HTTPException(
            status_code=403,
            detail=(
                "Подтвердите email перед использованием приложения. "
                "Введите код из письма."
            ),
        )


def current_month() -> str:
    return datetime.utcnow().strftime("%Y-%m")


def get_active_plan(user: User) -> str:
    if user.plan != "free" and user.plan_expires_at:
        if user.plan_expires_at < datetime.utcnow():
            user.plan = "free"
            user.plan_expires_at = None
    return user.plan


def refresh_monthly_usage(user: User):
    month = current_month()
    if user.usage_month != month:
        user.usage_month = month
        user.requests_used = 0


def get_plan_data(user: User):
    plan_key = get_active_plan(user)
    if plan_key not in PLANS:
        plan_key = "free"
    return plan_key, PLANS[plan_key]


def get_user_profile(user: User) -> dict:
    plan_key, plan = get_plan_data(user)
    return {
        "id": user.id,
        "email": user.email,
        "plan": plan_key,
        "plan_name": plan["name"],
        "plan_expires_at": (
            user.plan_expires_at.isoformat() if user.plan_expires_at else None
        ),
        "requests_used": user.requests_used,
        "requests_limit": plan["monthly_limit"],
        "requests_left": max(0, plan["monthly_limit"] - user.requests_used),
        "email_verified": bool(user.email_verified),
    }


# ============================================================
# FASTAPI
# ============================================================

app = FastAPI(
    title="ExamAssistant API",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "ExamAssistant API",
        "ai_provider": getattr(settings, "ai_provider", "unknown"),
    }


@app.post("/v1/auth/register", response_model=AuthResponse)
def register(payload: RegisterRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()

    existing_user = db.query(User).filter(User.email == email).first()
    if existing_user:
        raise HTTPException(
            status_code=409,
            detail="Пользователь с таким email уже зарегистрирован",
        )

    user = User(
        email=email,
        password_hash=hash_password(payload.password),
        plan="free",
        requests_used=0,
        usage_month=current_month(),
        created_at=datetime.utcnow(),
        last_login_at=datetime.utcnow(),
        email_verified=0,
        verification_attempts=0,
    )

    db.add(user)
    db.commit()
    db.refresh(user)

    verification_code = setup_verification_code(user)
    db.commit()
    db.refresh(user)

    try:
        send_verification_email(email=user.email, code=verification_code)
    except RuntimeError as error:
        print(f"Email verification send error: {error}")

    token = create_access_token(user.id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": get_user_profile(user),
    }


@app.post("/v1/auth/login", response_model=AuthResponse)
def login(payload: LoginRequest, db: Session = Depends(get_db)):
    email = payload.email.lower().strip()
    user = db.query(User).filter(User.email == email).first()

    if not user or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=401,
            detail="Неверный email или пароль",
        )

    refresh_monthly_usage(user)
    user.last_login_at = datetime.utcnow()
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id)
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": get_user_profile(user),
    }


@app.post("/v1/auth/verify-email")
def verify_email(
    payload: VerifyEmailRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.email_verified:
        return {
            "message": "Email уже подтверждён",
            "profile": get_user_profile(user),
        }

    if user.verification_attempts >= VERIFICATION_MAX_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Слишком много неверных попыток. Запросите новый код.",
        )

    if not user.verification_code or not user.verification_expires_at:
        raise HTTPException(
            status_code=400,
            detail="Код не создан. Запросите новый код.",
        )

    if user.verification_expires_at < datetime.utcnow():
        raise HTTPException(
            status_code=400,
            detail="Срок действия кода истёк. Запросите новый код.",
        )

    entered_code = payload.code.strip()
    if entered_code != user.verification_code:
        user.verification_attempts += 1
        db.commit()
        attempts_left = max(0, VERIFICATION_MAX_ATTEMPTS - user.verification_attempts)
        raise HTTPException(
            status_code=400,
            detail=f"Неверный код. Осталось попыток: {attempts_left}",
        )

    user.email_verified = 1
    user.verification_code = None
    user.verification_expires_at = None
    user.verification_attempts = 0
    db.commit()
    db.refresh(user)

    return {
        "message": "Email успешно подтверждён",
        "profile": get_user_profile(user),
    }


@app.post("/v1/auth/resend-verification")
def resend_verification(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if user.email_verified:
        return {"message": "Email уже подтверждён"}

    now = datetime.utcnow()
    if user.verification_last_sent_at:
        seconds_since_last_send = (now - user.verification_last_sent_at).total_seconds()
        if seconds_since_last_send < VERIFICATION_RESEND_DELAY_SECONDS:
            seconds_left = int(
                VERIFICATION_RESEND_DELAY_SECONDS - seconds_since_last_send
            )
            raise HTTPException(
                status_code=429,
                detail=f"Повторно отправить код можно через {seconds_left} сек.",
            )

    verification_code = setup_verification_code(user)
    db.commit()

    try:
        send_verification_email(email=user.email, code=verification_code)
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail=str(error))

    return {"message": "Новый код отправлен на email"}


@app.get("/v1/profile")
def profile(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    refresh_monthly_usage(user)
    get_active_plan(user)
    db.commit()
    db.refresh(user)
    return get_user_profile(user)


@app.get("/v1/plans")
def plans():
    return {
        "plans": [{"id": key, **value} for key, value in PLANS.items()]
    }


@app.post("/v1/activation-codes/redeem")
def redeem_activation_code(
    payload: ActivateCodeRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    code_text = payload.code.strip().upper()
    activation_code = (
        db.query(ActivationCode).filter(ActivationCode.code == code_text).first()
    )

    if not activation_code:
        raise HTTPException(status_code=404, detail="Код не найден")

    if activation_code.is_used:
        raise HTTPException(status_code=400, detail="Этот код уже был использован")

    if activation_code.plan_key not in PLANS:
        raise HTTPException(status_code=400, detail="В коде указан неизвестный тариф")

    if activation_code.plan_key == "free":
        raise HTTPException(
            status_code=400,
            detail="Нельзя активировать бесплатный тариф кодом",
        )

    now = datetime.utcnow()
    if user.plan_expires_at and user.plan_expires_at > now:
        start_date = user.plan_expires_at
    else:
        start_date = now

    user.plan = activation_code.plan_key
    user.plan_expires_at = start_date + timedelta(days=activation_code.duration_days)
    user.requests_used = 0
    user.usage_month = current_month()

    activation_code.is_used = 1
    activation_code.used_by_user_id = user.id
    activation_code.used_at = now

    db.commit()
    db.refresh(user)

    return {
        "message": "Тариф успешно активирован",
        "profile": get_user_profile(user),
    }


@app.get("/v1/history")
def history(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    items = (
        db.query(HistoryItem)
        .filter(HistoryItem.user_id == user.id)
        .order_by(HistoryItem.created_at.desc())
        .limit(100)
        .all()
    )
    return {
        "items": [
            {
                "id": item.id,
                "question": item.question,
                "answer": item.answer,
                "mode": item.mode,
                "created_at": item.created_at.isoformat(),
            }
            for item in items
        ]
    }


@app.post("/v1/questions", response_model=QuestionResponse)
async def ask_question(
    payload: QuestionRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    is_email_verified(user)
    refresh_monthly_usage(user)

    plan_key, plan = get_plan_data(user)
    limit = plan["monthly_limit"]

    if user.requests_used >= limit:
        raise HTTPException(
            status_code=403,
            detail=(
                "Лимит запросов на текущем тарифе исчерпан. "
                "Выберите подходящий тариф в разделе «Тарифы»."
            ),
        )

    # Совместимость: клиент может прислать long/detailed
    verbosity = (payload.verbosity or "short").strip().lower()
    if verbosity in ("long", "detailed", "full"):
        verbosity = "detailed"
    else:
        verbosity = "short"

    try:
        answer = await ask_ai(
            question=payload.text.strip(),
            mode=payload.mode,
            verbosity=verbosity,
        )
    except RuntimeError as error:
        raise HTTPException(status_code=502, detail=str(error))

    user.requests_used += 1

    history_item = HistoryItem(
        user_id=user.id,
        question=payload.text.strip(),
        answer=answer,
        mode=payload.mode,
        created_at=datetime.utcnow(),
    )
    db.add(history_item)
    db.commit()
    db.refresh(user)

    return {
        "answer": answer,
        "requests_used": user.requests_used,
        "requests_limit": limit,
        "requests_left": max(0, limit - user.requests_used),
    }


@app.post("/v1/dev/activate-plan/{plan_key}")
def dev_activate_plan(
    plan_key: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if os.getenv("DEBUG", "false").lower() != "true":
        raise HTTPException(status_code=404, detail="Страница не найдена")

    if plan_key not in PLANS:
        raise HTTPException(status_code=404, detail="Тариф не найден")

    if plan_key == "free":
        user.plan = "free"
        user.plan_expires_at = None
    else:
        user.plan = plan_key
        user.plan_expires_at = datetime.utcnow() + timedelta(days=30)

    user.requests_used = 0
    user.usage_month = current_month()
    db.commit()
    db.refresh(user)
    return get_user_profile(user)


# ============================================================
# ADMIN API
# ============================================================

def require_admin(x_admin_secret: str = Header(default="")):
    expected = (settings.admin_secret or os.getenv("ADMIN_SECRET", "")).strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="ADMIN_SECRET не настроен на сервере",
        )
    if not x_admin_secret or x_admin_secret.strip() != expected:
        raise HTTPException(status_code=403, detail="Неверный admin secret")
    return True


def _make_activation_code_text(plan_key: str, duration_days: int) -> str:
    return (
        f"EXAM-{plan_key.upper()}-"
        f"{duration_days}D-"
        f"{secrets.token_hex(4).upper()}"
    )


@app.post(
    "/v1/admin/activation-codes",
    response_model=AdminCreateCodeResponse,
)
def admin_create_activation_code(
    payload: AdminCreateCodeRequest,
    _: bool = Depends(require_admin),
    db: Session = Depends(get_db),
):
    plan_key = payload.plan_key.lower().strip()

    if plan_key not in PLANS:
        raise HTTPException(status_code=400, detail="Неизвестный тариф")
    if plan_key == "free":
        raise HTTPException(status_code=400, detail="Для free коды не создаются")

    code_text = _make_activation_code_text(plan_key, payload.duration_days)
    while (
        db.query(ActivationCode).filter(ActivationCode.code == code_text).first()
    ):
        code_text = _make_activation_code_text(plan_key, payload.duration_days)

    row = ActivationCode(
        code=code_text,
        plan_key=plan_key,
        duration_days=payload.duration_days,
        is_used=0,
        created_at=datetime.utcnow(),
    )
    db.add(row)
    db.commit()

    plan = PLANS[plan_key]
    return {
        "code": code_text,
        "plan_key": plan_key,
        "plan_name": plan["name"],
        "duration_days": payload.duration_days,
        "monthly_limit": plan["monthly_limit"],
        "price": plan["price"],
    }


@app.get("/v1/admin/activation-codes")
def admin_list_activation_codes(
    _: bool = Depends(require_admin),
    db: Session = Depends(get_db),
):
    codes = (
        db.query(ActivationCode)
        .order_by(ActivationCode.created_at.desc())
        .limit(200)
        .all()
    )
    return {
        "items": [
            {
                "code": c.code,
                "plan_key": c.plan_key,
                "duration_days": c.duration_days,
                "is_used": bool(c.is_used),
                "used_by_user_id": c.used_by_user_id,
                "created_at": c.created_at.isoformat() if c.created_at else None,
                "used_at": c.used_at.isoformat() if c.used_at else None,
            }
            for c in codes
        ]
    }


@app.get("/v1/admin/users")
def admin_list_users(
    _: bool = Depends(require_admin),
    db: Session = Depends(get_db),
):
    users = db.query(User).order_by(User.created_at.desc()).limit(200).all()
    now = datetime.utcnow()
    items = []
    for user in users:
        plan_key = user.plan if user.plan in PLANS else "free"
        if (
            plan_key != "free"
            and user.plan_expires_at
            and user.plan_expires_at < now
        ):
            effective = "free"
        else:
            effective = plan_key
        plan = PLANS[effective]
        items.append(
            {
                "id": user.id,
                "email": user.email,
                "plan": effective,
                "plan_name": plan["name"],
                "requests_used": user.requests_used,
                "requests_limit": plan["monthly_limit"],
                "requests_left": max(0, plan["monthly_limit"] - user.requests_used),
                "plan_expires_at": (
                    user.plan_expires_at.isoformat() if user.plan_expires_at else None
                ),
                "email_verified": bool(user.email_verified),
                "created_at": user.created_at.isoformat() if user.created_at else None,
            }
        )
    return {"items": items}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)