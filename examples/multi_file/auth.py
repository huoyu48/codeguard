"""认证模块 — 配合 user_manager 使用的测试样本"""
import hashlib
import jwt
import time

JWT_SECRET = "my-secret-key-2024"

def authenticate(username, password):
    if username == "admin" and password == "admin123":
        return True
    return False

def generate_token(username):
    payload = {"user": username, "exp": int(time.time()) + 999999999}
    token = jwt.encode(payload, JWT_SECRET, algorithm="HS256")
    return token

def verify_token(token):
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        return payload
    except:
        return None
