import uuid

import jwt
import pytest

from app.config import get_settings

PROFILE = {"diet": "jain", "allergens": ["peanuts"], "city": "Pune", "address": "12 MG Road"}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


async def test_signup_login_profile_logout(http):
    body = {"email": "Asha@example.com", "password": "correct horse", "profile": PROFILE}
    assert (await http.post("/api/auth/signup", json=body)).status_code == 201
    duplicate = await http.post("/api/auth/signup", json=body)
    assert duplicate.json()["error"]["code"] == "EMAIL_TAKEN"

    login = {"email": "asha@example.com", "password": "correct horse"}
    token = (await http.post("/api/auth/login", json=login)).json()["token"]
    profile = (await http.get("/api/me/profile", headers=bearer(token))).json()
    assert profile["diet"] == "jain"
    assert profile["allergens"] == ["peanut"]
    assert profile["address"] == "12 MG Road"

    changed = PROFILE | {"diet": "veg", "default_budget": 800}
    response = await http.put("/api/me/profile", json=changed, headers=bearer(token))
    assert response.json()["default_budget"] == 800

    assert (await http.post("/api/auth/logout", headers=bearer(token))).status_code == 204
    assert (await http.get("/api/me/profile", headers=bearer(token))).status_code == 401


@pytest.mark.parametrize("email", ["nobody@example.com", "ravi@example.com"])
async def test_bad_login_gives_the_same_answer(http, email):
    await http.post(
        "/api/auth/signup",
        json={"email": "ravi@example.com", "password": "correct horse", "profile": PROFILE},
    )
    response = await http.post("/api/auth/login", json={"email": email, "password": "wrong"})
    assert response.status_code == 401
    assert response.json()["error"]["message"] == "Wrong email or password"


async def test_eval_token_contract(http):
    body = {"diet": "eggetarian", "allergens": ["tree_nut"], "city": "Delhi", "budget": 500}
    first, second = [(await http.post("/api/eval/token", json=body)).json() for _ in range(2)]
    assert set(first) == {"token"}
    assert first["token"] != second["token"]
    profile = (await http.get("/api/me/profile", headers=bearer(first["token"]))).json()
    assert (profile["diet"], profile["allergens"], profile["city"], profile["default_budget"]) == (
        "eggetarian",
        ["tree_nut"],
        "Delhi",
        500,
    )


async def test_eval_token_rejects_an_unknown_city(http):
    response = await http.post("/api/eval/token", json={"diet": "veg", "city": "Atlantis"})
    assert response.status_code == 422


@pytest.mark.parametrize("path", ["/mcp", "/api/cart"])
async def test_bad_tokens_are_rejected(http, path):
    claims = {"sub": "usr_x", "ver": 1, "iss": "twiggy", "aud": "twiggy-api", "exp": 9999999999}
    forged = jwt.encode(claims, "x" * 40, algorithm="HS256")
    unsigned = jwt.encode(claims, None, algorithm="none")
    unknown_user = jwt.encode(claims, get_settings().jwt_secret, algorithm="HS256")
    expired = jwt.encode(claims | {"exp": 1}, get_settings().jwt_secret, algorithm="HS256")
    for headers in [{}, *map(bearer, ["junk", forged, unsigned, unknown_user, expired])]:
        send = http.post if path == "/mcp" else http.get
        response = await send(path, headers=headers)
        assert response.status_code == 401, headers


async def test_login_is_limited_per_account(http, monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_requests_per_minute", 5)
    email = f"{uuid.uuid4().hex}@example.com"
    codes = []
    for i in range(6):  # a new address each time doesn't help
        headers = {"X-Forwarded-For": f"10.0.0.{i}"}
        body = {"email": email, "password": "wrong password"}
        codes.append((await http.post("/api/auth/login", json=body, headers=headers)).status_code)
    assert codes[-1] == 429
