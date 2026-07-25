import algorithms
import app as app_module


def _client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def _new_game(client, **overrides):
    payload = {"difficulty": "easy", "mode": "hidden", "randomize": False}
    payload.update(overrides)
    resp = client.post("/api/new-game", json=payload)
    assert resp.status_code == 200


def _first_legal_player_move(board):
    for r in range(12):
        for c in range(5):
            piece = board[r][c].piece
            if piece is None or piece.side != "B":
                continue
            moves = algorithms.isLegal(board, (r, c))
            if moves:
                tr, tc = sorted(moves)[0]
                return r, c, tr, tc
    raise AssertionError("no legal move for B")


def test_undo_restores_pre_move_state():
    client = _client()
    _new_game(client)
    before = app_module.serialize_board(app_module.game.board, "open", True)
    fr, fc, tr, tc = _first_legal_player_move(app_module.game.board)
    resp = client.post("/api/move", json={
        "from_row": fr, "from_col": fc, "to_row": tr, "to_col": tc,
    })
    assert resp.status_code == 200
    after_move = app_module.serialize_board(app_module.game.board, "open", True)
    assert after_move != before

    resp = client.post("/api/undo")
    assert resp.status_code == 200
    restored = app_module.serialize_board(app_module.game.board, "open", True)
    assert restored == before
    assert app_module.game.turn == "B"
    assert app_module.game.winner is None
    assert not app_module.game.history


def test_undo_without_history_rejected():
    client = _client()
    _new_game(client)
    resp = client.post("/api/undo")
    assert resp.status_code == 400
    assert resp.get_json()["error"] == "nothing to undo"


def test_undo_closes_open_mode_recording():
    client = _client()
    _new_game(client, mode="open")
    assert app_module.game.recorder is not None
    fr, fc, tr, tc = _first_legal_player_move(app_module.game.board)
    client.post("/api/move", json={
        "from_row": fr, "from_col": fc, "to_row": tr, "to_col": tc,
    })
    resp = client.post("/api/undo")
    assert resp.status_code == 200
    assert app_module.game.recorder is None


def test_hint_returns_legal_move_for_player():
    client = _client()
    _new_game(client)
    resp = client.post("/api/hint")
    assert resp.status_code == 200
    hint = resp.get_json()["hint"]
    src = tuple(hint["from"])
    dst = tuple(hint["to"])
    piece = app_module.game.board[src[0]][src[1]].piece
    assert piece is not None and piece.side == "B"
    assert dst in algorithms.isLegal(app_module.game.board, src)
    # hint must not mutate the live game
    assert app_module.game.turn == "B"
