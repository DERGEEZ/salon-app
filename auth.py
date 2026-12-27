from passlib.context import CryptContext
from itsdangerous import URLSafeTimedSerializer

pwd_ctx = CryptContext(schemes=["bcrypt"], deprecated="auto")
SECRET_KEY = "change-me-in-real-project"
serializer = URLSafeTimedSerializer(SECRET_KEY)

def hash_password(p: str) -> str:
    return pwd_ctx.hash(p)

def verify_password(p: str, h: str) -> bool:
    return pwd_ctx.verify(p, h)

def make_token(user_id: int, role: str) -> str:
    return serializer.dumps({"uid": user_id, "role": role})

def read_token(token: str):
    try:
        return serializer.loads(token, max_age=60 * 60 * 24 * 7)
    except Exception:
        return None