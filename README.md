# 복치 스킬 서버 — 뮤즈 연동

## 이 서버가 하는 일 (Gemini 대화형 버전)
- 카카오 i 오픈빌더 스킬 요청을 받는다: `POST /skill`
- 날짜별 저녁 메뉴를 `menu.json`에서 찾아 답한다 (토요일 구이 맞춤)
- 정해진 답에 없는 말은 Gemini(`gemini-2.0-flash`)에게 물어 자유롭게 답한다. Gemini API 키가 없으면 기존 정적 답으로 떨어진다.
- Gemini 키는 절대 파일에 넣지 않는다. 환경변수 `GEMINI_API_KEY`로만 넣는다.

## Gemini API 키 받는 법
1. https://aistudio.google.com/app/apikey 접속 → Google 계정 로그인
2. **Create API key** → 키 복사
3. Render 배포 시 Environment → `GEMINI_API_KEY`에 붙여넣기 (값은 채팅에 보내지 마세요)
4. 로컬 테스트: `GEMINI_API_KEY=키 python3 app.py`
- 투표·의견을 `state.json`에 저장한다
- 장보기는 아빠·엄마 명령일 때만 `queue.json`에 쌓는다. 아이 요청은 확인 요청으로 답한다
- 뮤즈 연동: 뮤즈가 `GET /queue`로 pending 명령을 읽어 쿠팡 장바구니에 담는다. 완료 후 `POST /queue/ack`로 done 처리한다

## 파일
- `app.py` — 표준 라이브러리만 사용, Flask 불필요
- `menu.json` — 2026-12-17~2027-01-15 날짜별 메뉴 (토요일 구이 맞춤: 12/19 토 삼겹살구이, 12/26 토 목살구이, 2027-01-02 토 삼겹살구이, 2027-01-09 토 목살구이)
- `queue.json` — 장보기 명령 큐 (처음에는 빈 배열)
- `state.json` — 의견·투표 저장 (처음에는 빈 상태)

## 로컬 실행
```bash
cd skill-server
python3 app.py
# http://localhost:8080/health
# curl http://localhost:8080/menu
```

## 배포 (카카오가 부를 수 있는 공개 URL 필요)
카카오 스킬 서버는 공개 HTTPS URL이어야 한다. 예:
- Render / Railway / Fly.io 등에 `app.py` 배포, 포트 환경변수 `PORT` 사용
- 또는 Cloudflare Tunnel / ngrok으로 로컬 서버를 공개

배포 후 스킬 URL: `https://<배포도메인>/skill`

## 카카오 i 오픈빌더 연결
1. 오픈빌더 → 스킬 → 스킬 새로 만들기
2. 스킬 URL에 위 URL 입력
3. 각 블록(인텐트)에서 스킬 사용을 켜고, 이 스킬을 선택
4. 배포

## 뮤즈 연동 흐름
1. 가족방에서 아빠·엄마가 "아빠 담아줘"라고 한다
2. 카카오 → 스킬 서버 `/skill` → `queue.json`에 pending 저장
3. 뮤즈가 `GET /queue`를 확인해 쿠팡 장바구니에 담는다 (결제 안 함)
4. 뮤즈가 `POST /queue/ack`로 done 처리한다

## 주의
- 아빠·엄마 식별은 현재 발화 문구("아빠 담아줘")로 구분한다. 실제 운영에서는 카카오 user id를 아빠·엄마 id와 매핑해 비교해야 정확하다.
- 이 서버는 구매(결제)를 하지 않는다. 장바구니 담기까지만 큐로 전달한다.
- 메뉴 날짜는 KST 기준으로 맞춰야 한다. 배포 서버 시간대를 Asia/Seoul로 설정하는 것이 좋다.
