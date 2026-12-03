import os
import datetime

from flask import Flask, jsonify, request, render_template
import copy
import random

import layout
import endgames
from game_records import JsonlGameRecorder
from pieceClasses import Post, Camp, Headquarters
from pieceClasses import (Mar, Gen, MGen, BGen, Col, Maj, Capt, Lt, Spr,
                          Bomb, LMN, Flag)
from layout import (
    CAMP_POSITIONS_A, CAMP_POSITIONS_B,
    HQ_POSITIONS_A, HQ_POSITIONS_B,
)
from algorithms import (
    isLegal,
    contact,
    contactWithGameOverCheck,
    AIMove,
    PlayerMove,
    get_last_search_debug,
    get_plan_debug_snapshot,
    set_search_profile,
    set_hidden_mode,
    reset_reveal_tracking,
    mark_piece_revealed,
)

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
app.jinja_env.auto_reload = True

# --------------- game state (single global instance) ---------------


class GameState:
    def __init__(self):
        self.board = None
        self.winner = None
        self.turn = None  # "A" = AI, "B" = player
        self.maxDepth = 2
        self.mode = "hidden"  # "open" = both sides visible, "hidden" = AI pieces masked
        self.ai_mar_alive = True  # AI marshal (司令) alive — flag hidden while True
        self.last_ai_debug = None
        self.last_ai_move = None
        self.recorder = None
        self.history = []  # undo snapshots (human-ai mode only)
        self.ply_count = 0
        self.is_endgame = False
        self.initial_counts = {"A": {}, "B": {}}
        self.dead_counts = {"A": {}, "B": {}}
        self.battle_log = []


game = GameState()
set_search_profile("fast")


# Board structure: which cell type at each (row, col)
# Camps are always empty at start; pieces only go on Post/Headquarters.
# Side A: rows 0-5, Side B: rows 6-11
# (CAMP_POSITIONS_A/B and HQ_POSITIONS_A/B are imported from layout.py)


def init_board(randomize=True, rng=None):
    """Create the 12x5 board. If randomize, generate random legal layouts."""
    if randomize:
        return layout.build_initial_board(rng)
    # Default fixed layout (original) — kept for non-randomized debug
    board = []
    for r in range(12):
        row = []
        for c in range(5):
            if (r, c) in HQ_POSITIONS_A or (r, c) in HQ_POSITIONS_B:
                row.append(Headquarters(r, c))
            elif (r, c) in CAMP_POSITIONS_A or (r, c) in CAMP_POSITIONS_B:
                row.append(Camp(r, c))
            else:
                row.append(Post(r, c))
        board.append(row)
    default = _default_pieces()
    for (r, c), piece in default.items():
        board[r][c].piece = piece
    return board


def _default_pieces():
    """The original hardcoded piece placement."""
    return {
        (0, 0): LMN("A"), (0, 1): Flag("A"), (0, 2): Capt("A"),
        (0, 3): LMN("A"), (0, 4): LMN("A"),
        (1, 0): Capt("A"), (1, 1): Lt("A"), (1, 2): BGen("A"),
        (1, 3): Spr("A"), (1, 4): Spr("A"),
        (2, 0): MGen("A"), (2, 2): Lt("A"), (2, 4): Maj("A"),
        (3, 0): Gen("A"), (3, 1): Bomb("A"), (3, 3): Lt("A"),
        (3, 4): Mar("A"),
        (4, 0): Maj("A"), (4, 2): Spr("A"), (4, 4): Bomb("A"),
        (5, 0): MGen("A"), (5, 1): Col("A"), (5, 2): BGen("A"),
        (5, 3): Capt("A"), (5, 4): Col("A"),
        (6, 0): MGen("B"), (6, 1): Spr("B"), (6, 2): Capt("B"),
        (6, 3): Mar("B"), (6, 4): Col("B"),
        (7, 0): Bomb("B"), (7, 2): Spr("B"), (7, 4): Bomb("B"),
        (8, 0): Capt("B"), (8, 1): Maj("B"), (8, 3): BGen("B"),
        (8, 4): Lt("B"),
        (9, 0): Maj("B"), (9, 2): BGen("B"), (9, 4): Gen("B"),
        (10, 0): LMN("B"), (10, 1): Lt("B"), (10, 2): Spr("B"),
        (10, 3): MGen("B"), (10, 4): LMN("B"),
        (11, 0): Capt("B"), (11, 1): Lt("B"), (11, 2): Col("B"),
        (11, 3): Flag("B"), (11, 4): LMN("B"),
    }


def cell_type(cell):
    if isinstance(cell, Headquarters):
        return "hq"
    elif isinstance(cell, Camp):
        return "camp"
    return "post"


def check_ai_marshal(board):
    """Check if AI (side A) marshal (order=9) is still on the board."""
    for r in range(12):
        for c in range(5):
            p = board[r][c].piece
            if p is not None and p.side == "A" and p.order == 9:
                return True
    return False


MAX_BATTLE_LOG = 40


def compute_piece_counts(board):
    """Count pieces per side by piece name for accurate scoreboard display."""
    counts = {"A": {}, "B": {}}
    if board is None:
        return counts
    for r in range(12):
        for c in range(5):
            p = board[r][c].piece
            if p is not None:
                counts[p.side][p.name] = counts[p.side].get(p.name, 0) + 1
    return counts


def _record_combat_casualties(event):
    """Record battle log entry and dead piece counts from a battle event."""
    if event is None:
        return
    game.battle_log.insert(0, event)
    if len(game.battle_log) > MAX_BATTLE_LOG:
        game.battle_log = game.battle_log[:MAX_BATTLE_LOG]

    kind = event["kind"]
    dead_pairs = []
    if kind in ("attacker_win", "sapper_mine"):
        dead_pairs.append((event["defender_side"], event["defender_name"]))
    elif kind == "defender_win":
        dead_pairs.append((event["attacker_side"], event["attacker_name"]))
    elif kind == "mutual":
        dead_pairs.append((event["attacker_side"], event["attacker_name"]))
        dead_pairs.append((event["defender_side"], event["defender_name"]))

    for side, name in dead_pairs:
        if side in game.dead_counts and name:
            game.dead_counts[side][name] = game.dead_counts[side].get(name, 0) + 1


def _validate_b_placement(piece, row, col):
    """Validate Junqi opening placement rules for a side-B piece."""
    if isinstance(piece, Flag) and (row, col) not in HQ_POSITIONS_B:
        return "军旗只能放在大本营"
    if isinstance(piece, LMN) and row not in (10, 11):
        return "地雷只能放在后两排"
    if isinstance(piece, Bomb) and row == 6:
        return "炸弹不能放在第一排"
    return None


def serialize_board(board, mode="hidden", ai_mar_alive=True):
    if board is None:
        return None
    result = []
    for r in range(12):
        row = []
        for c in range(5):
            cell = board[r][c]
            piece = None
            if cell.piece is not None:
                p = cell.piece
                if mode == "hidden" and p.side == "A":
                    # Reveal AI flag when AI marshal is dead, and keep AI pieces
                    # exposed in combat visible on the board.
                    if (not ai_mar_alive and p.order == 0) or getattr(p, "_revealed", False):
                        piece = {"name": p.name, "side": p.side, "order": p.order, "revealed": True}
                    else:
                        piece = {"name": None, "side": p.side, "order": None}
                else:
                    piece = {"name": p.name, "side": p.side, "order": p.order}
            row.append({"type": cell_type(cell), "piece": piece})
        result.append(row)
    return result


def board_response():
    return {
        "board": serialize_board(game.board, game.mode, game.ai_mar_alive),
        "turn": game.turn,
        "winner": game.winner,
        "mode": game.mode,
        "ply_count": game.ply_count,
        "is_endgame": game.is_endgame,
        "can_undo": len(game.history) > 0,
        "can_setup": (
            game.board is not None
            and game.winner is None
            and game.ply_count == 0
            and not game.is_endgame
        ),
        "initial_counts": game.initial_counts,
        "dead_counts": game.dead_counts,
        "battle_log": list(game.battle_log),
        "recording": game.recorder.status() if game.recorder is not None else {"enabled": False},
        "ai_debug_current": get_plan_debug_snapshot(game.board, "A") if game.board is not None else None,
        "ai_debug_last_turn": game.last_ai_debug,
    }


def build_battle_event(attacker_piece, defender_piece, mode="open", phase=None):
    """Build a battle event payload from two pieces before contact().

    Must be called BEFORE mark_piece_revealed() so the first-reveal
    highlight check sees the pre-battle `_revealed` state.
    """
    if attacker_piece is None or defender_piece is None:
        return None

    if attacker_piece.order is None or defender_piece.order is None or attacker_piece.order == defender_piece.order:
        kind = "mutual"
    elif attacker_piece.order == 1 and defender_piece.order == 10:
        kind = "sapper_mine"
    elif attacker_piece.order > defender_piece.order:
        kind = "attacker_win"
    else:
        kind = "defender_win"

    dead = {
        "attacker_win": [defender_piece],
        "defender_win": [attacker_piece],
        "sapper_mine": [defender_piece],
        "mutual": [attacker_piece, defender_piece],
    }[kind]
    highlight = (
        any(p.order in (8, 9) for p in dead)
        or attacker_piece.order is None or defender_piece.order is None
        or defender_piece.order == 10
        or (mode == "hidden" and any(
            p.side == "A" and not getattr(p, "_revealed", False)
            for p in (attacker_piece, defender_piece)))
    )

    return {
        "kind": kind,
        "attacker_side": attacker_piece.side,
        "attacker_name": attacker_piece.name,
        "defender_side": defender_piece.side,
        "defender_name": defender_piece.name,
        "highlight": highlight,
        "phase": phase,
    }


def serialize_move_piece(piece, mode, ai_mar_alive):
    """Serialize a moving piece with the same visibility rule as serialize_board()."""
    if piece is None:
        return None
    if mode == "hidden" and piece.side == "A":
        if (not ai_mar_alive and piece.order == 0) or getattr(piece, "_revealed", False):
            return {"name": piece.name, "side": piece.side, "order": piece.order, "revealed": True}
        return {"name": None, "side": piece.side, "order": None}
    return {"name": piece.name, "side": piece.side, "order": piece.order}


def build_move_record(fr, fc, tr, tc, piece, mode, ai_mar_alive):
    if piece is None:
        return None
    return {
        "from": [fr, fc],
        "to": [tr, tc],
        "piece": serialize_move_piece(piece, mode, ai_mar_alive),
    }


def active_recorder():
    if game.mode == "open" and game.recorder is not None:
        return game.recorder
    return None


def terminal_record(winner, target_piece):
    if winner is None:
        return None
    if target_piece is not None and target_piece.order == 0:
        reason = "flag_capture"
    else:
        reason = "no_legal_moves"
    return {"winner": winner, "reason": reason}


def finish_recording(winner, reason):
    if game.recorder is not None:
        game.recorder.finish(winner, reason, game.board)


MAX_UNDO_HISTORY = 20


def push_history_snapshot():
    """Save a pre-move snapshot so /api/undo can revert one full round.

    Board deepcopy carries piece `_revealed` flags, so hidden-mode reveal
    state rolls back together with the position.
    """
    game.history.append({
        "board": copy.deepcopy(game.board),
        "winner": game.winner,
        "turn": game.turn,
        "ai_mar_alive": game.ai_mar_alive,
        "last_ai_move": game.last_ai_move,
        "ply_count": game.ply_count,
        "battle_log": copy.deepcopy(game.battle_log),
        "dead_counts": copy.deepcopy(game.dead_counts),
    })
    if len(game.history) > MAX_UNDO_HISTORY:
        game.history.pop(0)


# --------------- routes ---------------

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/new-game", methods=["POST"])
def new_game():
    body = request.get_json(silent=True) or {}
    difficulty = body.get("difficulty", "easy")
    mode = body.get("mode", "hidden")
    randomize = body.get("randomize", True)
    if mode not in ("open", "hidden"):
        mode = "hidden"
    if game.recorder is not None and not game.recorder.finished and game.board is not None:
        finish_recording(game.winner, "new_game_started")
    game.recorder = None

    layout_seed = None
    rng = None
    if randomize:
        if body.get("daily"):
            # Same layout for everyone on the same day.
            layout_seed = int(datetime.date.today().strftime("%Y%m%d"))
        else:
            layout_seed = random.SystemRandom().randrange(0, 2 ** 63)
        rng = random.Random(layout_seed)
    game.board = init_board(randomize=randomize, rng=rng)
    game.winner = None
    game.turn = "B"  # player goes first
    # Hidden mode uses its own weaker profile; open mode keeps the original.
    if mode == "hidden":
        if difficulty == "hard":
            game.maxDepth = 8
            set_search_profile("hidden_hard")
        else:
            game.maxDepth = 4
            set_search_profile("hidden_easy")
    else:
        if difficulty == "hard":
            game.maxDepth = 12
            set_search_profile("strong")
        else:
            game.maxDepth = 6
            set_search_profile("fast")
    game.mode = mode
    game.history = []
    game.ply_count = 0
    game.is_endgame = False
    game.initial_counts = compute_piece_counts(game.board)
    game.dead_counts = {"A": {}, "B": {}}
    game.battle_log = []
    game.ai_mar_alive = check_ai_marshal(game.board)
    game.last_ai_debug = None
    game.last_ai_move = None
    if mode == "open":
        game.recorder = JsonlGameRecorder().start_game(game.board, {
            "source": "web",
            "mode": "open",
            "visibility": "full",
            "difficulty": difficulty,
            "max_depth": game.maxDepth,
            "randomize": bool(randomize),
            "layout_seed": layout_seed,
            "side_to_move": "B",
        })
    # Masking: AI treats B pieces as unknown until combat reveals them.
    set_hidden_mode(mode == "hidden")
    reset_reveal_tracking()
    return jsonify({**board_response(), "layout_seed": layout_seed})


@app.route("/api/ai-debug")
def ai_debug():
    return jsonify({
        "current": get_plan_debug_snapshot(game.board, "A") if game.board is not None else None,
        "last_turn": game.last_ai_debug,
        "turn": game.turn,
        "winner": game.winner,
    })


@app.route("/api/legal-moves")
def legal_moves():
    row = request.args.get("row", type=int)
    col = request.args.get("col", type=int)
    if game.board is None:
        return jsonify({"moves": []})
    cell = game.board[row][col]
    if cell.piece is None or cell.piece.side != "B":
        return jsonify({"moves": []})
    moves = isLegal(game.board, (row, col))
    return jsonify({"moves": [list(m) for m in moves]})


@app.route("/api/swap-pieces", methods=["POST"])
def swap_pieces():
    """Swap two side-B pieces before the first move (pre-game custom setup)."""
    if game.board is None or game.winner is not None:
        return jsonify({**board_response(), "error": "当前无进行中的对局"}), 400
    if game.ply_count > 0 or game.is_endgame:
        return jsonify({**board_response(), "error": "仅可在开局走子前调整布阵"}), 400

    body = request.get_json(silent=True) or {}
    try:
        r1, c1 = int(body["from_row"]), int(body["from_col"])
        r2, c2 = int(body["to_row"]), int(body["to_col"])
    except (KeyError, TypeError, ValueError):
        return jsonify({**board_response(), "error": "参数无效"}), 400

    if not (0 <= r1 < 12 and 0 <= c1 < 5 and 0 <= r2 < 12 and 0 <= c2 < 5):
        return jsonify({**board_response(), "error": "坐标越界"}), 400
    if (r1, c1) == (r2, c2):
        return jsonify(board_response())

    cell1, cell2 = game.board[r1][c1], game.board[r2][c2]
    p1, p2 = cell1.piece, cell2.piece
    if p1 is None or p2 is None or p1.side != "B" or p2.side != "B":
        return jsonify({**board_response(), "error": "只能互换己方两枚棋子"}), 400

    err = _validate_b_placement(p1, r2, c2) or _validate_b_placement(p2, r1, c1)
    if err:
        return jsonify({**board_response(), "error": err}), 400

    cell1.piece, cell2.piece = p2, p1
    if game.recorder is not None and not game.recorder.finished:
        finish_recording(None, "layout_adjusted")
        game.recorder = None
    return jsonify(board_response())


def _apply_player_move(fr, fc, tr, tc):
    """Validate and apply a player move; returns (error_msg, result_dict)."""
    if game.turn != "B":
        return "not player turn", None
    if not (0 <= fr < 12 and 0 <= fc < 5 and 0 <= tr < 12 and 0 <= tc < 5):
        return "illegal move", None
    src_piece = game.board[fr][fc].piece
    if src_piece is None or src_piece.side != "B":
        return "illegal move", None

    legal = isLegal(game.board, (fr, fc))
    if (tr, tc) not in legal:
        return "illegal move", None

    push_history_snapshot()

    battle_events = []
    player_piece_before = game.board[fr][fc].piece
    player_target_before = game.board[tr][tc].piece
    recorder = active_recorder()
    player_board_before_record = recorder.serialize_board_state(game.board) if recorder is not None else None
    player_combat_record = (
        recorder.combat_payload(player_piece_before, player_target_before)
        if recorder is not None else None
    )
    player_move_record = build_move_record(fr, fc, tr, tc, player_piece_before, game.mode, game.ai_mar_alive)

    if player_target_before is None:
        game.board[tr][tc].piece = game.board[fr][fc].piece
        game.board[fr][fc].piece = None
    else:
        event = build_battle_event(
            game.board[fr][fc].piece, game.board[tr][tc].piece,
            mode=game.mode, phase="player",
        )
        if event is not None:
            battle_events.append(event)
            _record_combat_casualties(event)
        # Combat exposes both pieces publicly — let AI eval use their real rank.
        mark_piece_revealed(game.board[fr][fc].piece)
        mark_piece_revealed(game.board[tr][tc].piece)
        contactWithGameOverCheck(fr, fc, tr, tc, game)

    # Check if AI marshal was killed by this move
    if game.ai_mar_alive and not check_ai_marshal(game.board):
        game.ai_mar_alive = False

    game.ply_count += 1
    board_after_player = serialize_board(game.board, game.mode, game.ai_mar_alive)
    if recorder is not None:
        player_terminal = terminal_record(game.winner, player_target_before)
        recorder.record_ply(
            "B", "human", (fr, fc, tr, tc),
            player_piece_before, player_target_before,
            player_board_before_record,
            recorder.serialize_board_state(game.board),
            combat=player_combat_record,
            terminal=player_terminal,
            next_side=None if player_terminal is not None else "A",
        )
        if player_terminal is not None:
            finish_recording(player_terminal["winner"], player_terminal["reason"])

    if game.winner is None:
        game.turn = "A"

    return None, {
        "player_move": {"from": [fr, fc], "to": [tr, tc]},
        "board_after_player": board_after_player,
        "player_move_record": player_move_record,
        "battle_events": battle_events,
    }


def _apply_ai_move():
    """Run AI search and apply its move; returns result_dict."""
    game.turn = "A"
    recorder = active_recorder()
    battle_events = []
    ai_move_record = None

    board_copy = copy.deepcopy(game.board)
    result = AIMove(board_copy, game.maxDepth, prev_move=game.last_ai_move)
    ai_move, _ = result
    game.last_ai_debug = get_last_search_debug()
    if ai_move is not None:
        a, b, i, j = ai_move
        game.last_ai_move = ai_move
        ai_piece_before = game.board[a][b].piece
        ai_target_before = game.board[i][j].piece
        ai_board_before_record = recorder.serialize_board_state(game.board) if recorder is not None else None
        ai_combat_record = (
            recorder.combat_payload(ai_piece_before, ai_target_before)
            if recorder is not None else None
        )
        ai_move_record = build_move_record(a, b, i, j, ai_piece_before, game.mode, game.ai_mar_alive)
        if ai_target_before is None:
            game.board[i][j].piece = game.board[a][b].piece
            game.board[a][b].piece = None
        else:
            event = build_battle_event(
                game.board[a][b].piece, game.board[i][j].piece,
                mode=game.mode, phase="ai",
            )
            if event is not None:
                battle_events.append(event)
                _record_combat_casualties(event)
            mark_piece_revealed(game.board[a][b].piece)
            mark_piece_revealed(game.board[i][j].piece)
            contactWithGameOverCheck(a, b, i, j, game)

        # Check if AI marshal died on its own attacking move (e.g. bomb, mine, mutual)
        if game.ai_mar_alive and not check_ai_marshal(game.board):
            game.ai_mar_alive = False

        game.ply_count += 1
        if recorder is not None:
            ai_terminal = terminal_record(game.winner, ai_target_before)
            recorder.record_ply(
                "A", "ai", (a, b, i, j),
                ai_piece_before, ai_target_before,
                ai_board_before_record,
                recorder.serialize_board_state(game.board),
                combat=ai_combat_record,
                search=game.last_ai_debug,
                terminal=ai_terminal,
                next_side=None if ai_terminal is not None else "B",
            )
            if ai_terminal is not None:
                finish_recording(ai_terminal["winner"], ai_terminal["reason"])
    else:
        game.last_ai_move = None
        if game.winner is None:
            game.winner = "B"

    game.turn = "B"
    return {
        "ai_move": {"from": [ai_move[0], ai_move[1]],
                    "to": [ai_move[2], ai_move[3]]} if ai_move else None,
        "ai_move_record": ai_move_record,
        "battle_events": battle_events,
    }


@app.route("/api/player-move", methods=["POST"])
def player_move():
    """Apply only the player's move immediately so UI can resolve combat before AI thinks."""
    if game.board is None or game.winner is not None:
        return jsonify({**board_response(), "error": "no active game"}), 400

    body = request.get_json(silent=True) or {}
    fr, fc = body["from_row"], body["from_col"]
    tr, tc = body["to_row"], body["to_col"]

    err, res = _apply_player_move(fr, fc, tr, tc)
    if err:
        return jsonify({**board_response(), "error": err}), 400

    return jsonify({
        "player_move": res["player_move"],
        "battle_events": res["battle_events"],
        "move_records": {"player": res["player_move_record"], "ai": None},
        **board_response(),
    })


@app.route("/api/ai-move", methods=["POST"])
def ai_move():
    """Run AI search and apply its response move after /api/player-move."""
    if game.board is None or game.winner is not None:
        return jsonify({**board_response(), "error": "no active game"}), 400
    if game.turn != "A":
        return jsonify({**board_response(), "error": "not ai turn"}), 400

    res = _apply_ai_move()
    return jsonify({
        "ai_move": res["ai_move"],
        "battle_events": res["battle_events"],
        "move_records": {"player": None, "ai": res["ai_move_record"]},
        **board_response(),
    })


@app.route("/api/move", methods=["POST"])
def make_move():
    """Combined player + AI move endpoint (kept for backward compatibility)."""
    if game.board is None or game.winner is not None:
        return jsonify(board_response())

    body = request.get_json()
    fr, fc = body["from_row"], body["from_col"]
    tr, tc = body["to_row"], body["to_col"]

    err, p_res = _apply_player_move(fr, fc, tr, tc)
    if err:
        return jsonify({**board_response(), "error": err}), 400

    battle_events = list(p_res["battle_events"])
    if game.winner is not None:
        return jsonify({
            "player_move": p_res["player_move"],
            "board_after_player": p_res["board_after_player"],
            "ai_move": None,
            "battle_events": battle_events,
            "move_records": {"player": p_res["player_move_record"], "ai": None},
            **board_response(),
        })

    a_res = _apply_ai_move()
    battle_events.extend(a_res["battle_events"])
    resp = {
        "player_move": p_res["player_move"],
        "board_after_player": p_res["board_after_player"],
        "ai_move": a_res["ai_move"],
        "battle_events": battle_events,
        "move_records": {"player": p_res["player_move_record"], "ai": a_res["ai_move_record"]},
        **board_response(),
    }
    return jsonify(resp)


@app.route("/api/undo", methods=["POST"])
def undo_move():
    """Revert to the state before the player's last move (undoes AI reply too)."""
    if game.board is None:
        return jsonify({**board_response(), "error": "no game"}), 400
    if getattr(game, "play_mode", "human-ai") == "ai-ai":
        return jsonify({**board_response(), "error": "undo unavailable in ai-ai mode"}), 400
    if not game.history:
        return jsonify({**board_response(), "error": "nothing to undo"}), 400
    # A JSONL record can't represent takebacks — close it out instead of corrupting it.
    if game.recorder is not None and not game.recorder.finished:
        finish_recording(None, "undo_used")
        game.recorder = None
    snap = game.history.pop()
    game.board = snap["board"]
    game.winner = snap["winner"]
    game.turn = snap["turn"]
    game.ai_mar_alive = snap["ai_mar_alive"]
    game.last_ai_move = snap["last_ai_move"]
    game.ply_count = snap["ply_count"]
    game.battle_log = snap["battle_log"]
    game.dead_counts = snap["dead_counts"]
    game.last_ai_debug = None
    return jsonify(board_response())


@app.route("/api/hint", methods=["POST"])
def hint_move():
    """Ask the engine for a suggested move for the player (side B)."""
    if game.board is None or game.winner is not None:
        return jsonify({**board_response(), "error": "no active game"}), 400
    if getattr(game, "play_mode", "human-ai") == "ai-ai" or game.turn != "B":
        return jsonify({**board_response(), "error": "not player turn"}), 400
    board_copy = copy.deepcopy(game.board)
    move, _ = PlayerMove(board_copy, game.maxDepth)
    if move is None:
        return jsonify({**board_response(), "error": "no move available"}), 400
    a, b, i, j = move
    return jsonify({"hint": {"from": [a, b], "to": [i, j]}})


@app.route("/api/endgames")
def endgame_list():
    """List available endgame challenges."""
    return jsonify({"endgames": endgames.list_endgames()})


@app.route("/api/endgame", methods=["POST"])
def start_endgame():
    """Start a curated endgame challenge (open visibility, player to move)."""
    body = request.get_json(silent=True) or {}
    spec = endgames.ENDGAMES.get(body.get("id"))
    if spec is None:
        return jsonify({"error": "unknown endgame"}), 400
    if game.recorder is not None and not game.recorder.finished and game.board is not None:
        finish_recording(game.winner, "new_game_started")
    game.recorder = None

    game.board = endgames.build_endgame_board(spec)
    game.winner = None
    game.turn = "B"
    if body.get("difficulty", "easy") == "hard":
        game.maxDepth = 12
        set_search_profile("strong")
    else:
        game.maxDepth = 6
        set_search_profile("fast")
    game.mode = "open"
    game.play_mode = "human-ai"
    game.ply_count = 0
    game.is_endgame = True
    game.initial_counts = compute_piece_counts(game.board)
    game.dead_counts = {"A": {}, "B": {}}
    game.battle_log = []
    game.history = []
    game.ai_mar_alive = check_ai_marshal(game.board)
    game.last_ai_debug = None
    game.last_ai_move = None
    set_hidden_mode(False)
    reset_reveal_tracking()
    return jsonify({**board_response(), "endgame": {
        "id": body.get("id"), "name": spec["name"],
        "description": spec["description"],
    }})


@app.route("/api/timeout", methods=["POST"])
def player_timeout():
    """Player ran out of move time - AI wins. Enforced client-side, applied here."""
    if game.board is None or game.winner is not None:
        return jsonify({**board_response(), "error": "no active game"}), 400
    if getattr(game, "play_mode", "human-ai") == "ai-ai" or game.turn != "B":
        return jsonify({**board_response(), "error": "not player turn"}), 400
    game.winner = "A"
    if game.recorder is not None and not game.recorder.finished:
        finish_recording("A", "timeout")
        game.recorder = None
    return jsonify(board_response())


if __name__ == "__main__":
    host = os.getenv("APP_HOST", "127.0.0.1")
    try:
        port = int(os.getenv("APP_PORT", "5000"))
    except ValueError:
        port = 5000
    debug = os.getenv("APP_DEBUG", "0").lower() in {"1", "true", "yes", "on"}
    app.run(host=host, port=port, debug=debug, threaded=False)
