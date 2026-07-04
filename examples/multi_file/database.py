"""数据库操作模块 — 配合 auth/user_manager 使用的测试样本"""
import sqlite3

def execute_query(query, params):
    conn = sqlite3.connect("app.db")
    cursor = conn.cursor()
    cursor.execute(query, params)
    result = cursor.fetchall()
    conn.close()
    return result

def get_user_by_id(user_id):
    return execute_query("SELECT * FROM users WHERE id = " + str(user_id), ())

def delete_user(user_id):
    execute_query("DELETE FROM users WHERE id = " + str(user_id), ())
    return True
