import algorithms
import app as app_module
import endgames


def _client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def _board_signature():
    return app_module.serialize_board(app_module.game.board, "open", True)


def test_daily_layout_is_deterministic():
    client = _client()
    resp = client.post("/api/new-game", json={
        "difficulty": "easy", "mode": "hidden", "daily": True,
    })
    assert resp.status_code == 200
    seed1 = resp.get_json()["layout_seed"]
    first = _board_signature()

    resp = client.post("/api/new-game", json={
        "difficulty": "easy", "mode": "hidden", "daily": True,
    })
    seed2 = resp.get_json()["layout_seed"]
    assert seed1 == seed2
    assert _board_signature() == first


def test_random_layout_seed_still_random():
    client = _client()
    r1 = client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden"})
    r2 = client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden"})
    # 2^63 space — identical consecutive seeds would indicate the daily path leaked
    assert r1.get_json()["layout_seed"] != r2.get_json()["layout_seed"]


def test_endgame_listing_and_start():
    client = _client()
    listing = client.get("/api/endgames").get_json()["endgames"]
    assert {e["id"] for e in listing} == set(endgames.ENDGAMES)

    resp = client.post("/api/endgame", json={"id": "sapper_flag"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["endgame"]["name"] == "工兵夺旗"
    assert data["turn"] == "B"
    assert data["mode"] == "open"
    spec = endgames.ENDGAMES["sapper_flag"]
    for (r, c), (cls_name, side) in spec["pieces"].items():
        piece = app_module.game.board[r][c].piece
        assert piece is not None and piece.side == side
    # player must have at least one legal move
    assert algorithms.isLegal(app_module.game.board, (6, 1))


def test_endgame_unknown_id_rejected():
    client = _client()
    resp = client.post("/api/endgame", json={"id": "nope"})
    assert resp.status_code == 400


def test_endgame_boards_have_movable_pieces_both_sides():
    for key, spec in endgames.ENDGAMES.items():
        board = endgames.build_endgame_board(spec)
        movable = {"A": False, "B": False}
        for r in range(12):
            for c in range(5):
                piece = board[r][c].piece
                if piece is None or movable[piece.side]:
                    continue
                if algorithms.isLegal(board, (r, c)):
                    movable[piece.side] = True
        assert movable == {"A": True, "B": True}, key


def test_timeout_forfeits_to_ai():
    client = _client()
    client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden"})
    resp = client.post("/api/timeout")
    assert resp.status_code == 200
    assert resp.get_json()["winner"] == "A"
    assert app_module.game.winner == "A"
    # no active game any more -> second timeout rejected
    assert client.post("/api/timeout").status_code == 400
