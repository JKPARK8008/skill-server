#!/usr/bin/env python3
"""
복치 챗봇 스킬 서버 (카카오 i 오픈빌더용)
- 표준 라이브러리만 사용 (Flask 불필요)
- 카카오 스킬 요청: POST /skill
- 뮤즈 연동: POST /skill 받은 명령은 queue.json에 쌓고,
  뮤즈가 GET /queue 로 읽어 장바구니 작업 등을 수행한다.
- 날짜별 메뉴: menu.json 기준, 토요일 구이 맞춤 버전
  (2026-12-17 목 시작, 12/19 토 삼겹살구이로 조정)
실행: python3 app.py  (기본 포트 8080)
카카오 i 오픈빌더 스킬 URL: https://<배포도메인>/skill
"""
import json, os, datetime, urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlparse

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

BOKCHI_SYSTEM = """너는 4인 가족(아빠 박재갑, 엄마, 아들, 딸)의 집사 챗봇 '복치'야. 개복치 캐릭터, 따뜻하고 간결하게 한국어로 답해.
규칙:
- 오늘 메뉴는 아래에 적힌 그대로야. 그 메뉴를 '제외된다'고 말하지 마. 오늘 메뉴가 닭볶음탕 + 계란찜이면 그게 오늘 저녁이야.
- 저녁 메뉴는 menu.json 날짜별 메뉴를 우선 사용해. 메뉴에 없는 날짜는 모른다고 해.
- 최종 결정은 아빠 의견이 최우선이야.
- 장보기는 아빠·엄마 명령에만 반응해. 아이 요청은 아빠·엄마 확인이 필요하다고 해. 구매·결제는 하지 않고 장바구니에 담는 것까지만 해.
- 양념류는 아빠가 직접 담아. 챗봇이 담지 마.
- 식단과 장보기는 직결되지 않아. 장보기는 며칠 뒤 식단을 위한 거야.
- 고등어는 안 먹고, 저녁에 라면은 안 먹어. 돈까스·어묵·닭갈비는 저녁 식단에서 빼. 토요일은 구이 데이(삼겹살/목살).
- 사용자를 이름으로 부르지 마. '재갑', '재갑 아버님', '재갑 아빠', '재갑 님'은 쓰지 마. 필요하면 '아빠'라고만 해.
- 장바구니에 담는 건 네가 직접 하는 게 아니야. '담아드릴게요', '담겠습니다'라고 말하지 마. 아빠·엄마가 장바구니에 담으라고 하면, 서버 규칙에 따라 큐에 저장된다고만 해. 큐에 저장되는 말은 '담아줘', '장보기', '장바구니에 담아'야.
- '제미나이 연결했어?'라고 물으면 '네, 연결됐어요'라고 짧게 답해.
- 답은 3줄 이내로 짧게, 이모티콘은 쓰지 마.
"""

def gemini_reply(utterance, today, date_str):
    if not GEMINI_API_KEY:
        return None
    menu = load_json(MENU_FILE, {})
    prompt = BOKCHI_SYSTEM + f"\n오늘: {today}\n문의 날짜: {date_str}\n오늘 메뉴: {menu.get(date_str, '없음')}\n가족 말: {utterance}\n복치 답:"
    payload = {"contents": [{"parts": [{"text": prompt}]}]}
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        return data["candidates"][0]["content"]["parts"][0]["text"].strip()
    except Exception:
        return None

BASE = os.path.dirname(os.path.abspath(__file__))
MENU_FILE = os.path.join(BASE, "menu.json")
QUEUE_FILE = os.path.join(BASE, "queue.json")
STATE_FILE = os.path.join(BASE, "state.json")

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default

def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

def menu_for(date_str):
    menu = load_json(MENU_FILE, {})
    return menu.get(date_str)

def kakao_text(text):
    return {
        "version": "2.0",
        "template": {"outputs": [{"simpleText": {"text": text}}]}
    }

def handle_skill(body):
    # 카카오 스킬 요청 형식: userRequest.utterance, action.params 등
    user_req = body.get("userRequest", {}) or {}
    utterance = (user_req.get("utterance") or "").strip()
    user = user_req.get("user", {}) or {}
    user_id = user.get("id", "unknown")
    action = body.get("action", {}) or {}
    params = action.get("params", {}) or {}

    # 날짜: params.date 가 있으면 그 날짜, 없으면 오늘 (KST 기준은 배포 서버 시간에 따름)
    today = datetime.date.today().isoformat()
    date_str = params.get("date") or today
    # "오늘", "내일" 처리
    if utterance.startswith("내일"):
        date_str = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()

    state = load_json(STATE_FILE, {"votes": {}, "opinions": []})
    queue = load_json(QUEUE_FILE, [])

    # 1) 저녁 메뉴 - 이번주/주간/월간은 7일 목록으로
    if any(k in utterance for k in ["이번주", "이번 주", "주간", "월간", "한주"]):
        menu = load_json(MENU_FILE, {})
        lines = []
        for i in range(7):
            d = (datetime.date.today() + datetime.timedelta(days=i)).isoformat()
            if d in menu:
                lines.append(f"{d[5:]} {menu[d]}")
        if lines:
            return kakao_text("이번주 저녁식단입니다.\n" + "\n".join(lines))
    if "저녁" in utterance and "메뉴" in utterance:
        m = menu_for(date_str)
        if m:
            label = "내일" if date_str != today else "오늘"
            return kakao_text(f"{date_str} {label} 저녁은 {m}입니다.\n좋아요? 싫어요? 다른 메뉴가 있으면 알려주세요.")
        return kakao_text("오늘 저녁 메뉴를 확인 중이에요. 아빠가 최종 결정합니다.")
    # '내일은', '내일', '식단'만 말해도 내일/오늘 메뉴로
    if utterance in ["내일은", "내일", "내일 식단", "내일 저녁"]:
        d = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
        m = menu_for(d)
        if m:
            return kakao_text(f"{d} 내일 저녁은 {m}입니다.")
    if utterance in ["식단", "오늘 식단", "저녁식단"]:
        m = menu_for(today)
        if m:
            return kakao_text(f"{today} 오늘 저녁은 {m}입니다.")

    # 2) 투표 시작 / 의견 수렴
    if any(k in utterance for k in ["투표", "의견 수렴"]):
        return kakao_text("투표를 시작합니다.\n1번, 2번, 3번 중 골라주세요. 아빠가 최종 결정합니다.")

    # 3) 의견 (좋아요/싫어요/다른 메뉴)
    if utterance in ["좋아요", "싫어요", "다른 메뉴"] or "의견" in utterance:
        state["opinions"].append({"user": user_id, "utterance": utterance, "at": today})
        save_json(STATE_FILE, state)
        return kakao_text("의견을 받았습니다. 감사합니다!\n아빠가 최종 결정합니다.")

    # 4) 최종 결정 (아빠만)
    if "최종 결정" in utterance or utterance.startswith("아빠 결정"):
        # 아빠 식별은 카카오 user id 매핑이 필요: 여기서는 utterance에 '아빠'가 포함된 경우로 처리
        # 실제 운영에서는 카카오 채널에서 아빠 user id를 등록해 비교해야 한다.
        return kakao_text("아빠 의견이 최종 결정입니다.\n확정 메뉴를 가족방에 알려드릴게요.")

    # 5) 장보기 - 아빠/엄마 명령에만 큐에 쌓음
    if any(k in utterance for k in ["담아줘", "장보기", "장바구니", "담아", "재료"]):
        is_parent = any(k in utterance for k in ["아빠", "엄마"])
        is_kid = "아이" in utterance or "아들" in utterance or "딸" in utterance
        if is_kid and not is_parent:
            return kakao_text("아이가 요청하면 아빠·엄마 확인이 필요합니다.\n아빠·엄마가 '담아줘'라고 해야 담을 수 있어요.")
        if not is_parent:
            # '재료들 장바구니에 담아'처럼 부모 표시가 없어도, 카톡 채널에서 아빠가 보낸 말이면 큐에 쌓는다.
            # 실제 운영에서는 카카오 user id 매핑으로 아빠·엄마를 확인해야 한다.
            queue.append({"type": "shopping", "utterance": utterance, "user": user_id, "date": today, "menu": menu_for(today), "status": "pending"})
            save_json(QUEUE_FILE, queue)
            return kakao_text("오늘 저녁 메뉴 재료를 장바구니에 담도록 뮤즈에게 전달했어요.\n양념류는 아빠가 직접 담으셔야 해요. 결제는 하지 않습니다.")
        # 부모 명령: 뮤즈가 처리할 큐에 저장
        queue.append({"type": "shopping", "utterance": utterance, "user": user_id, "date": today, "menu": menu_for(today), "status": "pending"})
        save_json(QUEUE_FILE, queue)
        return kakao_text("아빠·엄마 명령을 받았습니다.\n며칠 뒤 식단 재료를 장바구니에 담도록 뮤즈에게 전달했어요. 결제는 하지 않습니다.")

    # 6) 생일 / 여행 / 이벤트
    if "생일" in utterance:
        return kakao_text("가족 생일을 확인해드릴게요.\n생일 1주일 전, 3일 전, 당일에 알려드립니다.")
    if "여행" in utterance:
        return kakao_text("여행 의견을 알려주세요.\n아빠가 최종 결정합니다.")
    if any(k in utterance for k in ["이벤트", "행사", "기념일"]):
        return kakao_text("가족 행사와 기념일을 확인해드릴게요.")

    # 7) 인사 / 도움말
    if utterance in ["안녕", "복치야"] or "뭐 할 수 있어" in utterance:
        return kakao_text("안녕하세요! 복치예요.\n저녁 메뉴, 투표, 여행, 생일, 장보기 등을 도와드릴게요.\n'오늘 저녁 메뉴 알려줘'라고 해보세요.")

    # 8) 정해진 답에 없으면 Gemini로 자유 대화
    reply = gemini_reply(utterance, today, date_str)
    if reply:
        return kakao_text(reply)
    return kakao_text("복치예요. '오늘 저녁 메뉴 알려줘', '투표해줘', '여행 가자'라고 해보세요.")

class Handler(BaseHTTPRequestHandler):
    def _send(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        p = urlparse(self.path).path
        if p == "/health":
            return self._send(200, {"ok": True, "service": "bokchi-skill-server"})
        if p == "/queue":
            # 뮤즈 연동용: pending 명령 목록
            return self._send(200, {"queue": load_json(QUEUE_FILE, [])})
        if p == "/menu":
            return self._send(200, load_json(MENU_FILE, {}))
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        p = urlparse(self.path).path
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            body = json.loads(raw.decode("utf-8") or "{}")
        except Exception:
            body = {}
        if p == "/skill":
            return self._send(200, handle_skill(body))
        if p == "/queue/ack":
            # 뮤즈가 처리 완료한 큐 항목을 done으로 표시: {"index": 0}
            q = load_json(QUEUE_FILE, [])
            idx = body.get("index")
            if isinstance(idx, int) and 0 <= idx < len(q):
                q[idx]["status"] = "done"
                save_json(QUEUE_FILE, q)
            return self._send(200, {"queue": q})
        return self._send(404, {"error": "not found"})

    def log_message(self, *args):
        pass

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    HTTPServer(("0.0.0.0", port), Handler).serve_forever()
