import copy
import re
import subprocess
from pathlib import Path

import algorithms
import app as app_module
import endgames
import pieceClasses as pc


def _client():
    app_module.app.config["TESTING"] = True
    return app_module.app.test_client()


def _empty_board():
    board = []
    for r in range(12):
        row = []
        for c in range(5):
            if (r, c) in app_module.HQ_POSITIONS_A or (r, c) in app_module.HQ_POSITIONS_B:
                row.append(pc.Headquarters(r, c))
            elif (r, c) in app_module.CAMP_POSITIONS_A or (r, c) in app_module.CAMP_POSITIONS_B:
                row.append(pc.Camp(r, c))
            else:
                row.append(pc.Post(r, c))
        board.append(row)
    return board


def test_two_phase_player_and_ai_move():
    client = _client()
    r = client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden", "randomize": False})
    assert r.status_code == 200
    init_data = r.get_json()
    assert init_data["can_undo"] is False
    assert init_data["can_setup"] is True
    assert init_data["ply_count"] == 0

    # /api/ai-move rejected before player moves
    assert client.post("/api/ai-move").status_code == 400

    # Player moves (6, 0) MGen -> (5, 0) MGen (mutual combat in default layout)
    p_resp = client.post("/api/player-move", json={
        "from_row": 6, "from_col": 0, "to_row": 5, "to_col": 0,
    })
    assert p_resp.status_code == 200
    p_data = p_resp.get_json()
    assert p_data["turn"] == "A"
    assert p_data["ply_count"] == 1
    assert p_data["can_undo"] is True
    assert p_data["can_setup"] is False
    assert len(p_data["battle_events"]) == 1
    assert p_data["battle_events"][0]["phase"] == "player"
    assert p_data["battle_events"][0]["kind"] == "mutual"
    assert p_data["dead_counts"]["A"].get("师长") == 1
    assert p_data["dead_counts"]["B"].get("师长") == 1

    # Now AI responds via /api/ai-move
    a_resp = client.post("/api/ai-move")
    assert a_resp.status_code == 200
    a_data = a_resp.get_json()
    assert a_data["turn"] == "B"
    assert a_data["ai_move"] is not None
    assert a_data["ply_count"] == 2


def test_hidden_mode_keeps_revealed_ai_piece_visible_and_undo_rolls_back():
    client = _client()
    client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden", "randomize": False})

    # Place a weak B piece (Lt) at (6, 2) attacking strong A piece (Mar) at (5, 2)
    board = _empty_board()
    board[0][1].piece = pc.Flag("A")
    board[11][1].piece = pc.Flag("B")
    board[5][2].piece = pc.Mar("A")
    board[6][2].piece = pc.Lt("B")
    board[10][0].piece = pc.Capt("B")
    app_module.game.board = board
    app_module.game.initial_counts = app_module.compute_piece_counts(board)
    app_module.game.ai_mar_alive = True
    app_module.game.battle_log = []
    app_module.game.dead_counts = {"A": {}, "B": {}}

    # Before combat, AI Marshal at (5, 2) is hidden
    before = app_module.serialize_board(app_module.game.board, "hidden", True)
    assert before[5][2]["piece"]["name"] is None

    # Player attacks AI Marshal and loses; AI Marshal survives and MUST stay revealed on board
    resp = client.post("/api/player-move", json={
        "from_row": 6, "from_col": 2, "to_row": 5, "to_col": 2,
    })
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["board"][5][2]["piece"]["name"] == "司令"
    assert data["board"][5][2]["piece"]["revealed"] is True
    assert len(data["battle_log"]) == 1
    assert data["dead_counts"]["B"].get("排长") == 1

    # Undo rolls back board, reveal state, battle_log, and dead_counts
    u_resp = client.post("/api/undo")
    assert u_resp.status_code == 200
    u_data = u_resp.get_json()
    assert u_data["board"][5][2]["piece"]["name"] is None
    assert u_data["battle_log"] == []
    assert u_data["dead_counts"] == {"A": {}, "B": {}}
    assert u_data["can_undo"] is False


def test_ai_marshal_death_on_ai_turn_reveals_flag():
    client = _client()
    client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden", "randomize": False})

    # Setup: AI Marshal's ONLY legal move is attacking player's Bomb -> AI Marshal dies on AI turn
    board = _empty_board()
    board[0][1].piece = pc.Flag("A")
    board[11][3].piece = pc.Flag("B")
    board[0][0].piece = pc.Mar("A")  # Surrounded by Flag(0,1) and Bomb(1,0)
    board[1][0].piece = pc.Bomb("B")
    board[10][0].piece = pc.Capt("B")
    app_module.game.board = board
    app_module.game.turn = "A"
    app_module.game.winner = None
    app_module.game.ai_mar_alive = True
    app_module.game.mode = "hidden"

    resp = client.post("/api/ai-move")
    assert resp.status_code == 200
    data = resp.get_json()
    assert app_module.game.ai_mar_alive is False
    # AI Flag at (0, 1) is now revealed even in hidden mode!
    assert data["board"][0][1]["piece"]["name"] == "军旗"


def test_ai_winning_move_returns_ai_move_and_battle_event():
    client = _client()
    client.post("/api/new-game", json={"difficulty": "easy", "mode": "open", "randomize": False})

    # AI Gen at (10, 1) right above player's Flag at (11, 1)
    board = _empty_board()
    board[0][1].piece = pc.Flag("A")
    board[11][1].piece = pc.Flag("B")
    board[10][1].piece = pc.Gen("A")
    board[9][4].piece = pc.Lt("B")
    app_module.game.board = board
    app_module.game.turn = "A"
    app_module.game.winner = None

    resp = client.post("/api/ai-move")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["winner"] == "A"
    assert data["ai_move"] == {"from": [10, 1], "to": [11, 1]}
    assert len(data["battle_events"]) == 1
    assert data["battle_events"][0]["defender_name"] == "军旗"


def test_endgame_initial_counts_and_can_setup_false():
    client = _client()
    resp = client.post("/api/endgame", json={"id": "sapper_flag"})
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["can_setup"] is False
    assert data["is_endgame"] is True
    assert sum(data["initial_counts"]["B"].values()) == 4
    assert sum(data["initial_counts"]["A"].values()) == 5
    assert data["endgame"]["description"] == endgames.ENDGAMES["sapper_flag"]["description"]


def test_pregame_swap_pieces_rules():
    client = _client()
    client.post("/api/new-game", json={"difficulty": "easy", "mode": "hidden", "randomize": False})
    # Default layout side B:
    # (6, 0)=MGen, (6, 1)=Spr, (7, 0)=Bomb, (10, 0)=LMN, (11, 1)=Lt(HQ), (11, 3)=Flag(HQ)

    # Valid swap: Flag(11,3) <-> Lt(11,1) (both are HQ positions)
    r_ok = client.post("/api/swap-pieces", json={
        "from_row": 11, "from_col": 3, "to_row": 11, "to_col": 1,
    })
    assert r_ok.status_code == 200
    assert app_module.game.board[11][1].piece.name == "军旗"
    assert app_module.game.board[11][3].piece.name == "排长"

    # Invalid: Flag outside HQ
    r_flag = client.post("/api/swap-pieces", json={
        "from_row": 11, "from_col": 1, "to_row": 10, "to_col": 1,
    })
    assert r_flag.status_code == 400
    assert "军旗" in r_flag.get_json()["error"]

    # Invalid: LMN outside back two rows
    r_lmn = client.post("/api/swap-pieces", json={
        "from_row": 10, "from_col": 0, "to_row": 6, "to_col": 0,
    })
    assert r_lmn.status_code == 400
    assert "地雷" in r_lmn.get_json()["error"]

    # Invalid: Bomb on front row (row 6)
    r_bomb = client.post("/api/swap-pieces", json={
        "from_row": 7, "from_col": 0, "to_row": 6, "to_col": 0,
    })
    assert r_bomb.status_code == 400
    assert "炸弹" in r_bomb.get_json()["error"]

    # Invalid: swapping enemy piece
    r_enemy = client.post("/api/swap-pieces", json={
        "from_row": 6, "from_col": 0, "to_row": 5, "to_col": 0,
    })
    assert r_enemy.status_code == 400

    # After player makes a move, swapping is rejected
    client.post("/api/player-move", json={
        "from_row": 6, "from_col": 0, "to_row": 5, "to_col": 0,
    })
    r_after = client.post("/api/swap-pieces", json={
        "from_row": 6, "from_col": 1, "to_row": 6, "to_col": 2,
    })
    assert r_after.status_code == 400


def test_frontend_script_syntax_and_regression_guards():
    html = Path("templates/index.html").read_text(encoding="utf-8")
    m = re.search(r"<script>([\s\S]*?)</script>", html)
    assert m is not None
    script = m.group(1)

    # Check JS syntax with node
    proc = subprocess.run(
        ["node", "--check"],
        input=script,
        text=True,
        capture_output=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr

    # Guard against past bugs
    assert "function setOptionValue(" in script
    assert "/api/player-move" in script
    assert "/api/ai-move" in script
    assert "if (data.ai_move && !data.winner)" not in script
    assert "if (aData.ai_move && !aData.winner)" not in script
