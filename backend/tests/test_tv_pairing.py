"""電視掃碼配對（#7）：手機核准後電視才拿得到 player 憑證。"""
import uuid

import pytest
from fastapi.testclient import TestClient

from main import app
from ktv_pipeline import pairing, security
from ktv_pipeline.auth import decode_access_token, hash_password
from ktv_pipeline.database import get_db_session
from ktv_pipeline.models import Room
from ktv_pipeline.pairing import PairingStore


@pytest.fixture()
def rooms():
    tag = uuid.uuid4().hex[:8]
    a, b = "pa-" + tag, "pb-" + tag
    with get_db_session() as s:
        s.add_all([Room(id=a, name="A", password_hash=hash_password("room-password")),
                   Room(id=b, name="B", password_hash=hash_password("room-password"))])
    security._windows.clear()
    c = TestClient(app)

    def guest(room):
        j = c.post("/api/guests/join", json={"room_id": room, "nickname": f"P{tag}{room[:2]}",
                                              "password": "room-password"}).json()
        c.cookies.clear()
        return {"Authorization": "Bearer " + j["access_token"]}

    return c, a, b, guest(a), guest(b)


def _start(c, room):
    r = c.post(f"/api/rooms/{room}/pairings")
    assert r.status_code == 200
    d = r.json()
    assert len(d["code"]) == 6 and d["code"].isdigit() and d["expires_in"] > 0
    return d["code"], d["secret"]


def test_full_flow_issues_player_token_once(rooms):
    c, a, b, ha, hb = rooms
    code, secret = _start(c, a)
    claim = lambda: c.post(f"/api/rooms/{a}/pairings/{code}/claim", json={"secret": secret})
    assert claim().json() == {"status": "pending"}
    assert c.post(f"/api/rooms/{a}/pairings/{code}/approve", headers=ha).status_code == 200
    r = claim().json()
    assert r["status"] == "approved"
    p = decode_access_token(r["access_token"])
    assert p["scope"] == "player" and p["room_id"] == a
    assert claim().status_code == 404  # single use


def test_only_tv_secret_can_claim(rooms):
    c, a, b, ha, hb = rooms
    code, secret = _start(c, a)
    c.post(f"/api/rooms/{a}/pairings/{code}/approve", headers=ha)
    assert c.post(f"/api/rooms/{a}/pairings/{code}/claim", json={"secret": "guess"}).status_code == 403
    assert c.post(f"/api/rooms/{a}/pairings/{code}/claim", json={"secret": secret}).json()["status"] == "approved"


def test_approval_requires_member_of_that_room(rooms):
    c, a, b, ha, hb = rooms
    code, _ = _start(c, a)
    assert c.post(f"/api/rooms/{a}/pairings/{code}/approve").status_code == 401
    assert c.post(f"/api/rooms/{a}/pairings/{code}/approve", headers=hb).status_code == 403
    # a code from room A cannot be approved through room B either
    assert c.post(f"/api/rooms/{b}/pairings/{code}/approve", headers=hb).status_code == 404


def test_player_token_cannot_approve(rooms):
    c, a, b, ha, hb = rooms
    tok = c.post(f"/api/rooms/{a}/player-session", json={"password": "room-password"}).json()["access_token"]
    code, _ = _start(c, a)
    r = c.post(f"/api/rooms/{a}/pairings/{code}/approve", headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 403


def test_unknown_room_and_bad_codes(rooms):
    c, a, b, ha, hb = rooms
    assert c.post("/api/rooms/no-such-room/pairings").status_code == 404
    for bad in ("12345", "abcdef", "000000"):
        assert c.post(f"/api/rooms/{a}/pairings/{bad}/approve", headers=ha).status_code == 404


def test_approve_guessing_is_rate_limited(rooms):
    c, a, b, ha, hb = rooms
    statuses = [c.post(f"/api/rooms/{a}/pairings/{n:06d}/approve", headers=ha).status_code
                for n in range(25)]
    assert 429 in statuses
    code, _ = _start(c, a)  # even a valid code waits out the lockout
    assert c.post(f"/api/rooms/{a}/pairings/{code}/approve", headers=ha).status_code == 429


def test_pairing_expires():
    now = [0.0]
    s = PairingStore(clock=lambda: now[0], ttl=300)
    code, secret, _ = s.create("r")
    assert s.claim("r", code, secret) == "pending"
    now[0] = 301
    assert s.approve("r", code) is False
    assert s.claim("r", code, secret) is None
    assert pairing.MAX_ACTIVE > 0
