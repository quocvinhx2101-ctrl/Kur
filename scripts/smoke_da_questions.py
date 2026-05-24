import json
import os

import requests


BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")
USERNAME = os.getenv("SMOKE_USERNAME", "user")
PASSWORD = os.getenv("SMOKE_PASSWORD", "user123")


def login():
    response = requests.post(
        f"{BASE_URL}/api/auth/login",
        json={"username": USERNAME, "password": PASSWORD},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["access_token"]


def main():
    token = login()
    headers = {"Authorization": f"Bearer {token}"}

    ask = requests.post(
        f"{BASE_URL}/api/chat/ask",
        json={"question": "Liệt kê các bảng hiện có"},
        headers=headers,
        timeout=30,
    )
    ask.raise_for_status()
    print(json.dumps(ask.json(), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
