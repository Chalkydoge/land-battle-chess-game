# 战斗演出系统实现计划(Battle Presentation)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为吃子/爆炸/身份揭示时刻增加两级演出(普通=震屏+闪光+棋子消散,关键=全屏对决卡片)和 Web Audio 合成音效。

**Architecture:** 后端在现有 `build_battle_event`(app.py)上追加 `highlight`(关键时刻标记)和 `phase`(player/ai,前端用来把事件排进对应动画阶段)两个字段;前端(templates/index.html,单文件内联 JS/CSS)消费这些字段播放动画;音效为独立的 `SoundFX` 内联模块。不改 algorithms.py,不动录制管道。

**Tech Stack:** Flask(现有)、原生 CSS keyframes + Web Animations API(现有 ghost 机制)、Web Audio API。测试用 pytest(bench/tests 现有风格)。

**Spec:** `docs/superpowers/specs/2026-07-25-battle-presentation-design.md`

**注意:** 工作区有其他未提交改动(app.py / index.html / test_game_record.py 属于另一条 AI-vs-AI 工作线)。每次 commit 只 `git add` 本计划涉及的具体变更,不要 `git add -A`。本计划修改的行号以当前工作区文件为准(含未提交改动)。

---

### Task 1: 后端 highlight 规则(TDD)

**Files:**
- Modify: `app.py`(`build_battle_event`,约 164-184 行)
- Test: `bench/tests/test_battle_event.py`(新建)

- [ ] **Step 1: 写失败测试**

新建 `bench/tests/test_battle_event.py`:

```python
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
```

- [ ] **Step 2: 运行确认失败**

Run: `.venv/Scripts/python -m pytest bench/tests/test_battle_event.py -v`
Expected: FAIL — `build_battle_event() got an unexpected keyword argument 'mode'`

- [ ] **Step 3: 实现**

`app.py` 中替换 `build_battle_event` 全函数:

```python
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
```

- [ ] **Step 4: 运行确认通过**

Run: `.venv/Scripts/python -m pytest bench/tests/test_battle_event.py -v`
Expected: 8 passed

- [ ] **Step 5: 回归——现有测试不受影响**

Run: `.venv/Scripts/python -m pytest bench/tests/ -q`
Expected: 全部 pass(基线与执行前一致)

- [ ] **Step 6: Commit**

```bash
git add bench/tests/test_battle_event.py app.py
git commit -m "feat: battle events carry highlight flag and phase tag"
```

---

### Task 2: 调用点传入 mode/phase

**Files:**
- Modify: `app.py` — `build_battle_event` 的三处调用(`apply_recorded_move` 约 258 行、`make_move` 玩家段约 425 行、`make_move` AI 段约 483 行)

- [ ] **Step 1: 更新三处调用**

`apply_recorded_move` 内(self-play,side 为 "A"/"B"):

```python
        event = build_battle_event(
            game.board[fr][fc].piece, game.board[tr][tc].piece,
            mode=game.mode, phase=("ai" if side == "A" else "player"),
        )
```

`make_move` 玩家段(约 425 行):

```python
        event = build_battle_event(
            game.board[fr][fc].piece, game.board[tr][tc].piece,
            mode=game.mode, phase="player",
        )
```

`make_move` AI 段(约 483 行,坐标变量以现场为准,当前为 `(a, b)` → `(i, j)`):

```python
            event = build_battle_event(
                game.board[a][b].piece, game.board[i][j].piece,
                mode=game.mode, phase="ai",
            )
```

三处都必须保持在 `mark_piece_revealed(...)` 调用**之前**(现状即如此,勿调换顺序)。

- [ ] **Step 2: 语法与回归检查**

Run: `.venv/Scripts/python -c "import app; print('ok')" && .venv/Scripts/python -m pytest bench/tests/ -q`
Expected: `ok`,测试全 pass

- [ ] **Step 3: Commit**

```bash
git add app.py
git commit -m "feat: tag battle events with game mode and player/ai phase"
```

---

### Task 3: 前端风格 A——震屏、闪光、棋子消散

**Files:**
- Modify: `templates/index.html` — CSS 块(现有 `@keyframes capture-flash` 约 121 行附近)、JS 工具区(`delay` 函数约 884 行附近)

- [ ] **Step 1: 加 CSS**

在现有 `td.capture-effect` 规则之后追加:

```css
/* ---- battle presentation (style A) ---- */
@keyframes board-shake {
  0%, 100% { transform: translate(0, 0); }
  20% { transform: translate(-4px, 2px); }
  40% { transform: translate(4px, -2px); }
  60% { transform: translate(-3px, -1px); }
  80% { transform: translate(3px, 1px); }
}
#board.battle-shake { animation: board-shake 0.3s ease-out; }

.battle-flash {
  position: absolute; pointer-events: none; border-radius: 50%;
  background: radial-gradient(circle, rgba(255,255,255,0.95), rgba(255,210,74,0.5) 50%, transparent 75%);
  animation: battle-flash-anim 0.45s ease-out forwards;
}
@keyframes battle-flash-anim {
  0% { opacity: 0; transform: scale(0.3); }
  30% { opacity: 1; transform: scale(1.1); }
  100% { opacity: 0; transform: scale(1.6); }
}

.vanish-ghost {
  position: absolute; pointer-events: none; display: flex;
  align-items: center; justify-content: center;
  border-radius: 6px; color: #fff; font-weight: bold;
  animation: vanish-anim 0.5s ease-in forwards;
}
.vanish-ghost.side-A { background: #e07b39; }
.vanish-ghost.side-B { background: #3a6ea5; }
@keyframes vanish-anim {
  0% { opacity: 1; transform: scale(1) rotate(0deg); }
  100% { opacity: 0; transform: scale(0.4) rotate(25deg); }
}
```

(若现有棋子配色 class 名不同,以现有 CSS 为准,让 ghost 颜色与棋盘上 A/B 棋子颜色一致。)

- [ ] **Step 2: 加 JS 函数**

在 `delay(ms)` 函数附近追加:

```javascript
// ---- battle presentation (style A) ----
function boardShake() {
  const b = document.getElementById('board');
  if (!b) return;
  b.classList.remove('battle-shake');
  void b.offsetWidth; // restart animation
  b.classList.add('battle-shake');
}

function spawnBattleFlash(r, c) {
  const rect = getCellRect(r, c);
  if (!rect) return;
  const el = document.createElement('div');
  el.className = 'battle-flash';
  const size = Math.max(rect.width, rect.height) * 1.8;
  el.style.left = (rect.left + window.scrollX + rect.width / 2 - size / 2) + 'px';
  el.style.top = (rect.top + window.scrollY + rect.height / 2 - size / 2) + 'px';
  el.style.width = size + 'px';
  el.style.height = size + 'px';
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 500);
}

function spawnVanishGhost(r, c, name, side) {
  const rect = getCellRect(r, c);
  if (!rect) return;
  const el = document.createElement('div');
  el.className = 'vanish-ghost side-' + (side === 'A' ? 'A' : 'B');
  el.textContent = name || '?';
  el.style.left = (rect.left + window.scrollX) + 'px';
  el.style.top = (rect.top + window.scrollY) + 'px';
  el.style.width = rect.width + 'px';
  el.style.height = rect.height + 'px';
  document.body.appendChild(el);
  setTimeout(() => el.remove(), 550);
}

// 播放一次战斗的棋盘级演出。evt 为后端 battle_event,(tr,tc) 为战斗格。
// losers: 根据 kind 推出阵亡方,消散 ghost 用其名字与颜色。
async function playBoardBattle(evt, tr, tc) {
  boardShake();
  spawnBattleFlash(tr, tc);
  const losers = {
    attacker_win: [[evt.defender_name, evt.defender_side]],
    defender_win: [[evt.attacker_name, evt.attacker_side]],
    sapper_mine:  [[evt.defender_name, evt.defender_side]],
    mutual: [
      [evt.attacker_name, evt.attacker_side],
      [evt.defender_name, evt.defender_side],
    ],
  }[evt.kind] || [];
  for (const [name, side] of losers) spawnVanishGhost(tr, tc, name, side);
  SoundFX.play(evt.kind === 'mutual' || evt.kind === 'sapper_mine' ? 'boom' : 'clash');
  await delay(450);
}
```

注:`SoundFX` 在 Task 5 定义;本 task 结束时它尚不存在,先加一行占位在 JS 顶部(Task 5 会替换):

```javascript
const SoundFX = { play() {}, toggleMute() {}, muted: false };
```

- [ ] **Step 3: 手动验证**

Run: `./run-local.bat`,明棋模式走一步吃子。
Expected: 棋盘震动、目标格闪光、被吃棋子旋转缩小消失;控制台无 JS 报错。

- [ ] **Step 4: Commit**

```bash
git add templates/index.html
git commit -m "feat: board shake, flash and vanish-ghost battle effects"
```

---

### Task 4: 前端风格 B——对决卡片

**Files:**
- Modify: `templates/index.html` — CSS 块、`<body>` 末尾 DOM、JS 工具区

- [ ] **Step 1: 加 DOM**

在 `</body>` 前(现有脚本标签之前)加:

```html
<div id="duel-overlay" style="display:none">
  <div class="duel-stage">
    <div class="duel-piece side-B" id="duel-left"></div>
    <div class="duel-vs">VS</div>
    <div class="duel-piece side-A" id="duel-right"></div>
  </div>
  <div class="duel-result" id="duel-result"></div>
</div>
```

- [ ] **Step 2: 加 CSS**

```css
/* ---- duel card (style B) ---- */
#duel-overlay {
  position: fixed; inset: 0; z-index: 200; cursor: pointer;
  background: rgba(15, 18, 30, 0.88);
  display: flex; flex-direction: column;
  align-items: center; justify-content: center; gap: 18px;
}
.duel-stage { display: flex; align-items: center; gap: 24px; }
.duel-piece {
  width: 110px; height: 72px; border-radius: 10px;
  display: flex; align-items: center; justify-content: center;
  color: #fff; font-size: 24px; font-weight: 900;
  box-shadow: 0 0 24px rgba(255, 210, 74, 0.55);
}
.duel-piece.side-A { background: #e07b39; }
.duel-piece.side-B { background: #3a6ea5; }
#duel-overlay .duel-piece:first-child { animation: duel-in-left 0.35s ease-out; }
#duel-overlay .duel-piece:last-child { animation: duel-in-right 0.35s ease-out; }
.duel-vs { color: #ffd24a; font-size: 34px; font-weight: 900; font-style: italic; }
.duel-result { color: #fff; font-size: 20px; min-height: 28px; }
@keyframes duel-in-left  { from { transform: translateX(-140px); opacity: 0; } to { transform: none; opacity: 1; } }
@keyframes duel-in-right { from { transform: translateX(140px);  opacity: 0; } to { transform: none; opacity: 1; } }
```

- [ ] **Step 3: 加 JS**

```javascript
// ---- duel card (style B) ----
// 展示 highlight 战斗的全屏对决卡片。点击立即结束;否则 ~1.4s 自动结束。
function duelResultText(evt) {
  const an = formatPieceName(evt.attacker_name);
  const dn = formatPieceName(evt.defender_name);
  switch (evt.kind) {
    case 'attacker_win': return `${an} 击败 ${dn}!`;
    case 'defender_win': return `${dn} 守住了!${an} 阵亡`;
    case 'sapper_mine':  return `${an} 排掉了地雷!`;
    default:             return `${an} 与 ${dn} 同归于尽!`;
  }
}

function showDuelCard(evt) {
  return new Promise(resolve => {
    const overlay = document.getElementById('duel-overlay');
    const left = document.getElementById('duel-left');
    const right = document.getElementById('duel-right');
    const result = document.getElementById('duel-result');
    // 左侧固定显示进攻方
    left.textContent = formatPieceName(evt.attacker_name) || '?';
    left.className = 'duel-piece side-' + evt.attacker_side;
    right.textContent = formatPieceName(evt.defender_name) || '?';
    right.className = 'duel-piece side-' + evt.defender_side;
    result.textContent = '';
    overlay.style.display = 'flex';
    SoundFX.play('duel');

    let done = false;
    const finish = () => {
      if (done) return;
      done = true;
      overlay.style.display = 'none';
      overlay.removeEventListener('click', finish);
      resolve();
    };
    overlay.addEventListener('click', finish);
    setTimeout(() => { result.textContent = duelResultText(evt); }, 600);
    setTimeout(finish, 1500);
  });
}

// 统一入口:关键战斗先弹卡片,再播棋盘演出
async function playBattleSequence(events, tr, tc) {
  for (const evt of (events || [])) {
    if (evt.highlight) await showDuelCard(evt);
    await playBoardBattle(evt, tr, tc);
  }
}
```

注:`formatPieceName` 已存在(约 942 行),name 为 null 时应返回空串/‘?’ — 若其对 null 抛错,包一层 `evt.attacker_name ? formatPieceName(...) : '?'`。

- [ ] **Step 4: 手动验证**

Run: `./run-local.bat`,明棋模式用大子换掉对方军长,或撞雷。
Expected: 弹出全屏 VS 卡片,0.6s 后出结果文字,1.5s 自动关闭(点击可提前关),然后播震屏演出。

- [ ] **Step 5: Commit**

```bash
git add templates/index.html
git commit -m "feat: fullscreen duel card for highlight battles"
```

---

### Task 5: 演出接入 makeMove / stepSelfPlay

**Files:**
- Modify: `templates/index.html` — `makeMove`(约 1406-1545 行)、`stepSelfPlay`(约 1311-1385 行)

- [ ] **Step 1: makeMove 玩家阶段接入**

Phase 3 中现有:

```javascript
    const data = await apiPromise;
    appendBattleRecords(data.battle_events);
```

改为:

```javascript
    const data = await apiPromise;
    appendBattleRecords(data.battle_events);
    const playerBattles = (data.battle_events || []).filter(e => e.phase !== 'ai');
    const aiBattles = (data.battle_events || []).filter(e => e.phase === 'ai');
```

紧接着的 `board = data.board_after_player; ... render();` 之后、Phase 4 之前插入:

```javascript
    if (playerBattles.length) {
      await playBattleSequence(playerBattles, tr, tc);
    }
```

同时删掉 Phase 2 里旧的 `capture-effect` 三行(约 1472-1475 行的 `if (targetHadPiece) {...}`)—— 由新演出替代。

- [ ] **Step 2: makeMove AI 阶段接入**

Phase 5 中,`render(); updatePanel();` 之后,把旧的:

```javascript
      if (aiTargetHad) {
        const dstTd = document.querySelector(`#board td[data-row="${aiTo[0]}"][data-col="${aiTo[1]}"]`);
        if (dstTd) dstTd.classList.add('capture-effect');
      }
```

替换为:

```javascript
      if (aiBattles.length) {
        await playBattleSequence(aiBattles, aiTo[0], aiTo[1]);
      }
```

- [ ] **Step 3: stepSelfPlay 接入**

`stepSelfPlay` 中现有 `appendBattleRecords(data.battle_events);`(约 1328 行)之后,在其应用棋盘/`capture-effect` 的位置(约 1377 行)做同样替换:目标格坐标用该函数内的落点变量(现场确认变量名),事件不按 phase 过滤(自对弈每步只有一场战斗):

```javascript
    if (data.battle_events && data.battle_events.length) {
      await playBattleSequence(data.battle_events, to[0], to[1]);
    }
```

并删除该处旧的 `capture-effect` 分支。

- [ ] **Step 4: 手动验证**

Run: `./run-local.bat`
- 明棋:玩家吃子 → 玩家演出;AI 吃子 → AI 落子动画后演出。
- 暗棋:AI 未揭示棋子首战 → 弹卡片。
- 自对弈(play_mode=ai-ai)也有演出。
Expected: 顺序正确,无 JS 报错,连续快速点击不叠加卡片。

- [ ] **Step 5: Commit**

```bash
git add templates/index.html
git commit -m "feat: wire battle presentation into player/AI/self-play flows"
```

---

### Task 6: SoundFX 合成音效 + 静音按钮

**Files:**
- Modify: `templates/index.html` — 替换 Task 3 的 SoundFX 占位;页面头部控制区加静音按钮

- [ ] **Step 1: 实现 SoundFX 模块**

替换占位 `const SoundFX = {...}`:

```javascript
// ---- SoundFX: Web Audio 合成音效 ----
const SoundFX = (() => {
  let ctx = null;
  let muted = localStorage.getItem('sfxMuted') === '1';

  function ac() {
    if (!ctx) ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (ctx.state === 'suspended') ctx.resume();
    return ctx;
  }

  function tone(freq, dur, type, gainVal, when = 0, slideTo = null) {
    const a = ac();
    const t0 = a.currentTime + when;
    const osc = a.createOscillator();
    const g = a.createGain();
    osc.type = type;
    osc.frequency.setValueAtTime(freq, t0);
    if (slideTo !== null) osc.frequency.exponentialRampToValueAtTime(slideTo, t0 + dur);
    g.gain.setValueAtTime(gainVal, t0);
    g.gain.exponentialRampToValueAtTime(0.001, t0 + dur);
    osc.connect(g).connect(a.destination);
    osc.start(t0);
    osc.stop(t0 + dur);
  }

  function noise(dur, gainVal) {
    const a = ac();
    const len = Math.floor(a.sampleRate * dur);
    const buf = a.createBuffer(1, len, a.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / len);
    const src = a.createBufferSource();
    const g = a.createGain();
    src.buffer = buf;
    g.gain.value = gainVal;
    src.connect(g).connect(a.destination);
    src.start();
  }

  const fx = {
    clash() { noise(0.15, 0.25); tone(220, 0.12, 'square', 0.15); },
    boom()  { tone(120, 0.5, 'sine', 0.5, 0, 40); noise(0.4, 0.3); },
    duel()  { tone(392, 0.12, 'triangle', 0.25); tone(523, 0.25, 'triangle', 0.25, 0.12); },
    win()   { [523, 659, 784].forEach((f, i) => tone(f, 0.18, 'triangle', 0.22, i * 0.15)); },
    lose()  { [392, 330, 262].forEach((f, i) => tone(f, 0.22, 'sine', 0.22, i * 0.18)); },
  };

  return {
    get muted() { return muted; },
    play(name) {
      if (muted || !fx[name]) return;
      try { fx[name](); } catch (e) { /* audio unavailable — ignore */ }
    },
    toggleMute() {
      muted = !muted;
      localStorage.setItem('sfxMuted', muted ? '1' : '0');
      return muted;
    },
  };
})();
```

- [ ] **Step 2: 静音按钮**

在页面顶部控制区(与现有难度/模式按钮同一容器,现场确认容器 id)加:

```html
<button id="sfx-toggle" class="opt-btn" title="战斗音效开关">🔊</button>
```

JS 初始化(与其它按钮初始化同处,如 `initOptionButtons` 附近):

```javascript
const sfxBtn = document.getElementById('sfx-toggle');
if (sfxBtn) {
  sfxBtn.textContent = SoundFX.muted ? '🔇' : '🔊';
  sfxBtn.addEventListener('click', () => {
    sfxBtn.textContent = SoundFX.toggleMute() ? '🔇' : '🔊';
  });
}
```

(`class="opt-btn"` 以现有按钮的实际 class 为准。)

- [ ] **Step 3: 终局音效**

在 `makeMove` 中设置 `winner` 后(Phase 5 末尾)加:

```javascript
      if (data.winner) SoundFX.play(data.winner === 'B' ? 'win' : 'lose');
```

- [ ] **Step 4: 手动验证**

Run: `./run-local.bat`
Expected: 吃子有碰撞声、炸弹/地雷低频爆炸、卡片有登场音、终局有胜/败音;🔇 后全部静音且刷新页面保持;静音状态存 localStorage。

- [ ] **Step 5: 回归 + Commit**

Run: `.venv/Scripts/python -m pytest bench/tests/ -q` — Expected: 全 pass

```bash
git add templates/index.html
git commit -m "feat: synthesized battle sound effects with mute toggle"
```

---

## 完成标准

- `bench/tests/test_battle_event.py` 8 个用例通过,其余 bench/tests 无回归。
- 手动对局:普通吃子=震屏+闪光+消散;司令/军长阵亡、炸弹、地雷、暗棋首次揭示=先对决卡片再棋盘演出;音效可静音。
- 未触碰 algorithms.py、game_records 管道、server.py。
