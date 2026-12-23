import asyncio
import random
import socket
import time
import uuid
from pathlib import Path

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

app = FastAPI()
STATIC_DIR = Path(__file__).resolve().parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def server_now_ms() -> float:
    return time.monotonic() * 1000.0


def get_local_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"


class BuzzerEngine:
    def __init__(self, join_url: str):
        self.join_url = join_url
        self.players: dict[str, dict] = {}
        self.hosts: set[WebSocket] = set()
        self.control_player_id: str | None = None
        self.state = "LOCKED"  # LOCKED | OPEN | JUDGING | FINAL_WAGER | FINAL_CLUE | FINAL_REVEAL
        self.final_category = ""
        self.final_question = ""
        self.unlock_at_ms = 0.0
        self.pending_buzzes: list[dict] = []
        self.results: list[dict] = []
        self.locked_out_players: set[str] = set()
        self.score_history: list[dict] = []
        self.resolve_task: asyncio.Task | None = None
        self.active_clue: dict | None = None

    def _ensure_valid_control(self):
        if self.control_player_id and self.control_player_id in self.players:
            return
        self.control_player_id = next(iter(self.players), None)

    def find_existing_player_id(
        self, requested_id: str | None, name: str
    ) -> str | None:
        if requested_id and requested_id in self.players:
            return requested_id
        target_name = name.strip().lower()
        for pid, p in self.players.items():
            if p["name"].strip().lower() == target_name:
                return pid
        return None

    def player_list(self) -> list[dict]:
        self._ensure_valid_control()
        return [
            {
                "id": pid,
                "name": p["name"],
                "score": p["score"],
                "connected": p["ws"] is not None,
                "hasControl": pid == self.control_player_id,
                "lockedOut": pid in self.locked_out_players,
                "finalWager": p["finalWager"],
                "finalAnswer": p["finalAnswer"],
                "finalRevealStep": p["finalRevealStep"],
                "finalGraded": p["finalGraded"],
            }
            for pid, p in self.players.items()
        ]

    def build_state_payload(self) -> dict:
        return {
            "type": "STATE_UPDATE",
            "state": self.state,
            "unlockAt": self.unlock_at_ms,
            "joinUrl": self.join_url,
            "controlPlayerId": self.control_player_id,
            "finalCategory": self.final_category,
            "finalQuestion": self.final_question,
            "players": self.player_list(),
            "results": self.results,
            "activeClue": self.active_clue,
        }

    async def broadcast_all(self, payload: dict):
        for pid, p in list(self.players.items()):
            if p["ws"] is None:
                continue
            try:
                await p["ws"].send_json(payload)
            except Exception:
                p["ws"] = None

        dead_hosts = []
        for ws in list(self.hosts):
            try:
                await ws.send_json(payload)
            except Exception:
                dead_hosts.append(ws)
        for ws in dead_hosts:
            self.hosts.discard(ws)

    async def broadcast_state(self):
        await self.broadcast_all(self.build_state_payload())

    async def open_buzzers(self):
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()

        self.pending_buzzes.clear()
        self.results.clear()
        # Random 0 to 2 second delay before enabling buzzers
        delay_ms = random.uniform(0.0, 2000.0)
        self.unlock_at_ms = server_now_ms() + delay_ms
        self.state = "OPEN"

        await self.broadcast_all(
            {
                "type": "BUZZER_UNLOCK_AT",
                "unlockAt": self.unlock_at_ms,
                "lockedOutIds": list(self.locked_out_players),
            }
        )
        await self.broadcast_state()

    async def lock_buzzers(self, reset_lockouts: bool = True):
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()

        self.pending_buzzes.clear()
        self.results.clear()
        if reset_lockouts:
            self.locked_out_players.clear()
        self.unlock_at_ms = 0.0
        self.state = "LOCKED"
        await self.broadcast_state()

    async def set_lowest_score_control(self):
        if not self.players:
            return
        lowest_pid = min(
            self.players.keys(), key=lambda pid: self.players[pid]["score"]
        )
        self.control_player_id = lowest_pid
        await self.broadcast_state()

    async def set_exact_score(self, player_id: str, new_score: int):
        if player_id not in self.players:
            return
        old_score = self.players[player_id]["score"]
        delta = new_score - old_score
        if delta == 0:
            return
        self.players[player_id]["score"] = new_score
        self.score_history.append(
            {
                "playerId": player_id,
                "delta": delta,
                "prevControlId": self.control_player_id,
            }
        )
        await self.broadcast_state()

    async def adjust_score(
        self, player_id: str, delta: int, reopen_on_wrong: bool = False
    ):
        if player_id not in self.players or delta == 0:
            return
        prev_control = self.control_player_id
        self.players[player_id]["score"] += delta

        self.score_history.append(
            {
                "playerId": player_id,
                "delta": delta,
                "prevControlId": prev_control,
            }
        )

        if delta > 0:
            self.control_player_id = player_id
            self.pending_buzzes.clear()
            self.results.clear()
            self.locked_out_players.clear()
            if self.state == "JUDGING":
                self.state = "LOCKED"
            await self.broadcast_state()
        else:
            self.locked_out_players.add(player_id)
            if reopen_on_wrong:
                await self.open_buzzers()
            else:
                self.pending_buzzes.clear()
                self.results.clear()
                self.locked_out_players.clear()
                self.state = "LOCKED"
                await self.broadcast_state()

    async def undo_last_score(self):
        while self.score_history:
            entry = self.score_history.pop()
            pid = entry["playerId"]
            if pid in self.players:
                self.players[pid]["score"] -= entry["delta"]
                self.locked_out_players.discard(pid)
                if entry["prevControlId"] in self.players:
                    self.control_player_id = entry["prevControlId"]
                await self.broadcast_state()
                return

    # --- Final Jeopardy State Transitions ---
    async def start_final(self, category: str, question: str):
        if self.resolve_task and not self.resolve_task.done():
            self.resolve_task.cancel()
        self.pending_buzzes.clear()
        self.results.clear()
        self.locked_out_players.clear()
        self.final_category = category
        self.final_question = question
        self.state = "FINAL_WAGER"
        for p in self.players.values():
            p["finalWager"] = None
            p["finalAnswer"] = None
            p["finalRevealStep"] = 0
            p["finalGraded"] = None
        await self.broadcast_state()

    async def set_final_stage(self, stage: str):
        if stage in ("FINAL_WAGER", "FINAL_CLUE", "FINAL_REVEAL"):
            self.state = stage
            await self.broadcast_state()

    async def submit_final_wager(self, player_id: str, wager: int):
        if self.state != "FINAL_WAGER" or player_id not in self.players:
            return
        max_wager = max(self.players[player_id]["score"], 1000)
        wager = max(0, min(wager, max_wager))
        clamped = max(0, min(int(wager), max_wager))
        self.players[player_id]["finalWager"] = clamped
        await self.broadcast_state()

    async def submit_final_answer(self, player_id: str, answer: str):
        if self.state != "FINAL_CLUE" or player_id not in self.players:
            return
        self.players[player_id]["finalAnswer"] = (answer or "").strip()[:140]
        await self.broadcast_state()

    async def reveal_final_player(self, player_id: str, step: int):
        if player_id in self.players:
            self.players[player_id]["finalRevealStep"] = step
            await self.broadcast_state()

    async def grade_final_player(self, player_id: str, is_correct: bool):
        if player_id not in self.players:
            return
        p = self.players[player_id]
        if p["finalGraded"] is not None:
            return
        wager = p["finalWager"] or 0
        delta = wager if is_correct else -wager
        p["score"] += delta
        p["finalGraded"] = "correct" if is_correct else "wrong"
        p["finalRevealStep"] = 2
        self.score_history.append(
            {
                "playerId": player_id,
                "delta": delta,
                "prevControlId": self.control_player_id,
            }
        )
        await self.broadcast_state()

    # --- Buzzer Race Handling ---
    async def handle_buzz(self, player_id: str, reaction_ms: float):
        if self.state != "OPEN" or player_id not in self.players:
            return
        if player_id in self.locked_out_players:
            return
        if any(b["playerId"] == player_id for b in self.pending_buzzes):
            return

        max_possible_rx = max(0.0, server_now_ms() - self.unlock_at_ms + 150.0)
        if reaction_ms < 0 or reaction_ms > max_possible_rx:
            return

        self.pending_buzzes.append(
            {
                "playerId": player_id,
                "name": self.players[player_id]["name"],
                "reactionMs": round(reaction_ms, 1),
            }
        )

        if len(self.pending_buzzes) == 1:
            self.resolve_task = asyncio.create_task(self._finalize_round())

    async def _finalize_round(self):
        await asyncio.sleep(0.15)
        if self.state != "OPEN" or not self.pending_buzzes:
            return

        self.state = "JUDGING"
        self.pending_buzzes.sort(key=lambda b: b["reactionMs"])
        fastest = self.pending_buzzes[0]["reactionMs"]

        self.results = [
            {
                "rank": idx + 1,
                "playerId": b["playerId"],
                "name": b["name"],
                "reactionMs": b["reactionMs"],
                "deltaMs": round(b["reactionMs"] - fastest, 1),
            }
            for idx, b in enumerate(self.pending_buzzes)
        ]

        await self.broadcast_state()


LOCAL_IP = get_local_ip()
JOIN_URL = f"http://{LOCAL_IP}:8000"
engine = BuzzerEngine(join_url=JOIN_URL)


@app.get("/")
async def root_redirect():
    return RedirectResponse(url="/buzzer")


@app.get("/buzzer")
async def get_buzzer():
    return FileResponse(STATIC_DIR / "buzzer.html")


@app.get("/host")
async def get_host():
    return FileResponse(STATIC_DIR / "host.html")


@app.get("/answer")
async def get_answer():
    return FileResponse(STATIC_DIR / "answer.html")


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    role = None
    player_id = None

    try:
        while True:
            msg = await ws.receive_json()
            msg_type = msg.get("type")

            if msg_type == "SYNC_REQ":
                await ws.send_json(
                    {
                        "type": "SYNC_RES",
                        "t0": msg.get("t0"),
                        "serverNow": server_now_ms(),
                    }
                )

            elif msg_type == "REQ_STATE":
                await ws.send_json(engine.build_state_payload())

            elif msg_type == "JOIN_PLAYER":
                role = "player"
                name = (msg.get("name") or "Player").strip()[:24] or "Player"
                matched_id = engine.find_existing_player_id(msg.get("playerId"), name)
                player_id = matched_id or msg.get("playerId") or str(uuid.uuid4())

                prev = engine.players.get(player_id, {})
                old_ws = prev.get("ws")
                if old_ws is not None and old_ws is not ws:
                    try:
                        await old_ws.close()
                    except Exception:
                        pass

                engine.players[player_id] = {
                    "name": name,
                    "score": prev.get("score", 0),
                    "ws": ws,
                    "finalWager": prev.get("finalWager"),
                    "finalAnswer": prev.get("finalAnswer"),
                    "finalRevealStep": prev.get("finalRevealStep", 0),
                    "finalGraded": prev.get("finalGraded"),
                }
                if not engine.control_player_id:
                    engine.control_player_id = player_id

                await ws.send_json(
                    {"type": "JOINED", "playerId": player_id, "name": name}
                )
                await engine.broadcast_state()

            elif msg_type == "JOIN_HOST":
                role = "host"
                engine.hosts.add(ws)
                await engine.broadcast_state()

            elif msg_type == "JOIN_ANSWER":
                role = "answer"
                engine.hosts.add(ws)
                await ws.send_json(engine.build_state_payload())

            elif msg_type == "HOST_OPEN" and role == "host":
                await engine.open_buzzers()

            elif msg_type == "HOST_LOCK" and role == "host":
                await engine.lock_buzzers(
                    reset_lockouts=bool(msg.get("resetLockouts", True))
                )

            elif msg_type == "HOST_SET_CLUE" and role == "host":
                engine.active_clue = msg.get("clue")
                await engine.broadcast_state()

            elif msg_type == "HOST_SET_LOWEST_CONTROL" and role == "host":
                await engine.set_lowest_score_control()

            elif msg_type == "HOST_SET_SCORE" and role == "host":
                await engine.set_exact_score(
                    msg.get("playerId"), int(msg.get("score", 0))
                )

            elif msg_type == "HOST_SCORE" and role == "host":
                await engine.adjust_score(
                    msg.get("playerId"),
                    int(msg.get("delta", 0)),
                    reopen_on_wrong=bool(msg.get("reopenOnWrong", False)),
                )

            elif msg_type == "HOST_UNDO_SCORE" and role == "host":
                await engine.undo_last_score()

            elif msg_type == "HOST_START_FINAL" and role == "host":
                await engine.start_final(
                    msg.get("category", "FINAL GOOSEOPARDY"), msg.get("question", "")
                )

            elif msg_type == "HOST_FINAL_STAGE" and role == "host":
                await engine.set_final_stage(msg.get("stage", ""))

            elif msg_type == "HOST_FINAL_REVEAL" and role == "host":
                await engine.reveal_final_player(
                    msg.get("playerId"), int(msg.get("step", 1))
                )

            elif msg_type == "HOST_FINAL_GRADE" and role == "host":
                await engine.grade_final_player(
                    msg.get("playerId"), bool(msg.get("isCorrect"))
                )

            elif msg_type == "FINAL_WAGER" and role == "player" and player_id:
                await engine.submit_final_wager(player_id, int(msg.get("wager", 0)))

            elif msg_type == "FINAL_ANSWER" and role == "player" and player_id:
                await engine.submit_final_answer(player_id, msg.get("answer", ""))

            elif msg_type == "BUZZ" and role == "player" and player_id:
                await engine.handle_buzz(player_id, float(msg.get("reactionMs", -1)))

    except WebSocketDisconnect:
        pass
    finally:
        if role == "player" and player_id and player_id in engine.players:
            if engine.players[player_id]["ws"] is ws:
                engine.players[player_id]["ws"] = None
                await engine.broadcast_state()
        elif role in ("host", "answer"):
            engine.hosts.discard(ws)


if __name__ == "__main__":
    print("\n=== GOOSEOPARDY SERVER ===")
    print(
        f"Host Board:    http://{LOCAL_IP}:8000/host  (or http://localhost:8000/host)"
    )
    print(f"Phone Buzzers: {JOIN_URL}\n")
    uvicorn.run(app, host="0.0.0.0", port=8000)
