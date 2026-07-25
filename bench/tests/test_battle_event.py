import pieceClasses as pc
from app import build_battle_event


def _piece(cls, side, revealed=False):
    p = cls(side)
    if revealed:
        p._revealed = True
    return p


def test_normal_capture_not_highlighted():
    evt = build_battle_event(_piece(pc.Col, "B"), _piece(pc.Maj, "A"), mode="open")
    assert evt["kind"] == "attacker_win"
    assert evt["highlight"] is False


def test_general_death_highlighted():
    # 军长(Gen, order=8)阵亡 -> 关键时刻
    evt = build_battle_event(_piece(pc.Mar, "B"), _piece(pc.Gen, "A"), mode="open")
    assert evt["kind"] == "attacker_win"
    assert evt["highlight"] is True


def test_marshal_dying_to_bomb_highlighted():
    # 炸弹参战 -> 关键时刻(且 mutual)
    evt = build_battle_event(_piece(pc.Bomb, "B"), _piece(pc.Mar, "A"), mode="open")
    assert evt["kind"] == "mutual"
    assert evt["highlight"] is True


def test_mine_hit_highlighted():
    # 撞雷(defender_win, 地雷 order=10)
    evt = build_battle_event(_piece(pc.Col, "B"), _piece(pc.LMN, "A"), mode="open")
    assert evt["kind"] == "defender_win"
    assert evt["highlight"] is True


def test_sapper_mine_highlighted():
    # 工兵挖雷
    evt = build_battle_event(_piece(pc.Spr, "B"), _piece(pc.LMN, "A"), mode="open")
    assert evt["kind"] == "sapper_mine"
    assert evt["highlight"] is True


def test_hidden_mode_first_reveal_highlighted():
    # 暗棋模式,A 方棋子首次参战(_revealed 为假)-> 关键时刻
    evt = build_battle_event(_piece(pc.Col, "B"), _piece(pc.Maj, "A"), mode="hidden")
    assert evt["highlight"] is True


def test_hidden_mode_already_revealed_not_highlighted():
    evt = build_battle_event(
        _piece(pc.Col, "B"), _piece(pc.Maj, "A", revealed=True), mode="hidden"
    )
    assert evt["highlight"] is False


def test_phase_field_passthrough():
    evt = build_battle_event(_piece(pc.Col, "B"), _piece(pc.Maj, "A"),
                             mode="open", phase="player")
    assert evt["phase"] == "player"
