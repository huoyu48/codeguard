"""用户管理模块 — 包含多种典型问题，用于验证 CodeGuard 审查能力"""
import os
import sqlite3
import pickle
import hashlib

SECRET_KEY = "super-secret-key-123"
DB_PASSWORD = "admin123"


def connect_db():
    conn = sqlite3.connect("users.db")
    return conn


def login(username, password):
    conn = connect_db()
    cursor = conn.cursor()
    query = "SELECT * FROM users WHERE name='" + username + "' AND password='" + password + "'"
    cursor.execute(query)
    user = cursor.fetchone()
    if user:
        return True
    return False


def hash_password(password):
    return hashlib.md5(password.encode()).hexdigest()


def search_files(pattern):
    result = os.popen("find / -name '" + pattern + "' 2>/dev/null").read()
    return result


def load_config(filepath):
    data = pickle.load(open(filepath, "rb"))
    return data


def process_data(items, mode, flag, option, level):
    total = 0
    count = 0
    for item in items:
        if mode == 1:
            if flag:
                if option:
                    total += item * 2
                    count += 1
                else:
                    if level > 5:
                        total += item * 3
                        count += 1
                    else:
                        total += item
                        count += 1
            else:
                if option:
                    total += item - 1
                    count += 1
                else:
                    total += item
                    count += 1
        elif mode == 2:
            if flag:
                total += item * 10
                count += 1
            else:
                total += item
                count += 1
        else:
            if level > 10:
                total += item * 100
                count += 1
            else:
                total += item
                count += 1
    if count == 0:
        return 0
    return total / count


def save_user(name, email, age, role, status, score):
    conn = connect_db()
    cursor = conn.cursor()
    cursor.execute("INSERT INTO users VALUES ('" + name + "','" + email + "','" + str(age) + "','" + role + "','" + status + "','" + str(score) + "')")
    conn.commit()


def get_users(type):
    conn = connect_db()
    cursor = conn.cursor()
    if type == 1:
        cursor.execute("SELECT * FROM users WHERE role='admin'")
    elif type == 2:
        cursor.execute("SELECT * FROM users WHERE role='user'")
    elif type == 3:
        cursor.execute("SELECT * FROM users WHERE status='active'")
    elif type == 4:
        cursor.execute("SELECT * FROM users WHERE score>100")
    elif type == 5:
        cursor.execute("SELECT * FROM users WHERE age>18")
    elif type == 6:
        cursor.execute("SELECT * FROM users WHERE status='inactive'")
    elif type == 7:
        cursor.execute("SELECT * FROM users WHERE role='guest'")
    elif type == 8:
        cursor.execute("SELECT * FROM users WHERE score<50")
    else:
        cursor.execute("SELECT * FROM users")
    return cursor.fetchall()


def parse_int(s):
    try:
        return int(s)
    except:
        return None


class DataStore:
    def __init__(self):
        self.data = {}
    def add(self, k, v):
        self.data[k] = v
    def get(self, k):
        return self.data[k]
    def delete(self, k):
        del self.data[k]
    def update(self, k, v):
        self.data[k] = v
    def clear(self):
        self.data = {}
    def size(self):
        return len(self.data)
    def keys(self):
        return list(self.data.keys())
    def values(self):
        return list(self.data.values())
    def items(self):
        return list(self.data.items())
