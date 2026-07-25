"""Curated endgame challenges for the web UI.

Each scenario: side B (player) to move, open visibility, hand-placed pieces.
Board cell types (Post/Camp/Headquarters) follow the standard layout grid.
"""
from layout import (
    CAMP_POSITIONS_A, CAMP_POSITIONS_B,
    HQ_POSITIONS_A, HQ_POSITIONS_B,
)
from pieceClasses import (Post, Camp, Headquarters,
                          Mar, Gen, MGen, BGen, Col, Maj, Capt, Lt, Spr,
                          Bomb, LMN, Flag)

_PIECES = {
    "Mar": Mar, "Gen": Gen, "MGen": MGen, "BGen": BGen, "Col": Col,
    "Maj": Maj, "Capt": Capt, "Lt": Lt, "Spr": Spr,
    "Bomb": Bomb, "LMN": LMN, "Flag": Flag,
}

# Side A = AI (rows 0-5), side B = player (rows 6-11).
ENDGAMES = {
    "sapper_flag": {
        "name": "工兵夺旗",
        "description": "护送工兵穿过雷区挖掉地雷、夺取军旗。小心 AI 的连长和排长偷袭。",
        "pieces": {
            (0, 1): ("Flag", "A"),
            (1, 1): ("LMN", "A"),
            (0, 0): ("LMN", "A"),
            (3, 3): ("Capt", "A"),
            (2, 0): ("Lt", "A"),
            (6, 1): ("Spr", "B"),
            (6, 3): ("Gen", "B"),
            (10, 1): ("LMN", "B"),
            (11, 1): ("Flag", "B"),
        },
    },
    "bomb_gambit": {
        "name": "炸弹抉择",
        "description": "你只有一颗炸弹,AI 的司令虎视眈眈。用炸弹换掉谁,决定这盘棋的胜负。",
        "pieces": {
            (0, 3): ("Flag", "A"),
            (1, 3): ("LMN", "A"),
            (3, 3): ("Mar", "A"),
            (2, 2): ("Gen", "A"),
            (4, 0): ("Maj", "A"),
            (6, 3): ("Bomb", "B"),
            (6, 1): ("MGen", "B"),
            (8, 0): ("Col", "B"),
            (9, 4): ("Spr", "B"),
            (10, 3): ("Lt", "B"),
            (11, 3): ("Flag", "B"),
        },
    },
    "outnumbered": {
        "name": "以少胜多",
        "description": "只剩司令和一个工兵,对面还有四个子。利用司令的绝对武力逐个击破。",
        "pieces": {
            (0, 1): ("Flag", "A"),
            (0, 0): ("LMN", "A"),
            (1, 1): ("LMN", "A"),
            (1, 2): ("Gen", "A"),
            (3, 0): ("MGen", "A"),
            (4, 2): ("BGen", "A"),
            (5, 4): ("Capt", "A"),
            (6, 2): ("Mar", "B"),
            (8, 4): ("Spr", "B"),
            (10, 4): ("Lt", "B"),
            (11, 3): ("Flag", "B"),
        },
    },
}


def list_endgames():
    return [
        {"id": key, "name": spec["name"], "description": spec["description"]}
        for key, spec in ENDGAMES.items()
    ]


def build_endgame_board(spec):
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
    for (r, c), (cls_name, side) in spec["pieces"].items():
        board[r][c].piece = _PIECES[cls_name](side)
    return board
