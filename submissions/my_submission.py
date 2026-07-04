"""演示用代码：包含几个典型问题，用于验证 CodeGuard 审查能力"""
import os
import pickle

API_KEY = "sk-1234567890abcdef"

def load_data(filename):
    data = pickle.load(open(filename, "rb"))
    return data

def search_users(keyword):
    import subprocess
    result = os.popen(f"grep {keyword} /etc/passwd").read()
    return result

def calculate_average(numbers):
    total = sum(numbers)
    return total / len(numbers)

class UserStore:
    def __init__(self):
        self.users = []
    def add(self, user):
        self.users.append(user)
    def get(self, index):
        return self.users[index]
