"""내 컴퓨터에서만 쓰는 AI 추천 테스트 서버.

하는 일
  1. taste.html 등 화면 파일을 보여 준다 (정해 둔 파일만).
  2. POST /api/recommend 요청을 받으면, prompts/system-prompt.md의
     PROMPT:START ~ PROMPT:END 사이를 시스템 지시로 붙여 '일감' 파일을 dev/queue/inbox/ 에 만든다.
  3. 누군가(테스트에서는 하위 에이전트)가 dev/queue/outbox/<id>.json 에 답을 써 놓으면,
     그 내용을 화면으로 돌려준다.

주의: 127.0.0.1(내 컴퓨터)에서만 열린다. API 키는 쓰지 않는다.
실행: python -I dev/test-server.py   (포트 바꾸기: 환경 변수 PORT)
"""
import json
import os
import re
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "dev", "queue")
PORT = int(os.environ.get("PORT", "8777"))
WAIT_SECONDS = int(os.environ.get("WAIT_SECONDS", "170"))
MAX_BODY = 300_000
STATIC = {"index.html", "taste.html", "data.html", "config.js", "config.local.js"}

for sub in ("inbox", "processing", "outbox", "done"):
    os.makedirs(os.path.join(QUEUE, sub), exist_ok=True)
# 지난 실행에서 남은 일감과 답은 지운다.
for sub in ("inbox", "outbox", "processing"):
    for f in os.listdir(os.path.join(QUEUE, sub)):
        os.remove(os.path.join(QUEUE, sub, f))
stop = os.path.join(QUEUE, "STOP")
if os.path.exists(stop):
    os.remove(stop)


def log(msg):
    line = time.strftime("%H:%M:%S ") + msg
    print(line, flush=True)
    with open(os.path.join(QUEUE, "server.log"), "a", encoding="utf-8") as fh:
        fh.write(line + "\n")


def load_system_prompt():
    text = open(os.path.join(ROOT, "prompts", "system-prompt.md"), encoding="utf-8").read()
    m = re.search(r"<!-- PROMPT:START -->(.*?)<!-- PROMPT:END -->", text, re.S)
    if not m:
        raise RuntimeError("system-prompt.md에 PROMPT:START / PROMPT:END 표시가 없다")
    return m.group(1).strip()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self._cors()
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        name = self.path.split("?")[0].lstrip("/") or "index.html"
        if name == "health":
            return self._send(200, json.dumps({"ok": True}))
        is_img = re.fullmatch(r"images/[a-z0-9-]+\.png", name) is not None   # 그림 파일만 연다(하위 폴더·.. 불가)
        if name not in STATIC and not is_img:
            return self._send(404, "not found", "text/plain; charset=utf-8")
        path = os.path.join(ROOT, name)
        if not os.path.isfile(path):
            return self._send(404, "not found", "text/plain; charset=utf-8")
        if is_img:
            ctype = "image/png"
        else:
            ctype = "text/html; charset=utf-8" if name.endswith(".html") else "application/javascript; charset=utf-8"
        self._send(200, open(path, "rb").read(), ctype)

    def do_POST(self):
        if self.path.split("?")[0] != "/api/recommend":
            return self._send(404, json.dumps({"error": "not found"}))
        size = int(self.headers.get("Content-Length") or 0)
        if size <= 0 or size > MAX_BODY:
            return self._send(400, json.dumps({"error": "bad size"}))
        try:
            body = json.loads(self.rfile.read(size))
            assert body["version"] == 1 and isinstance(body["preferences"], dict) and isinstance(body["oreums"], list)
        except Exception:
            return self._send(400, json.dumps({"error": "bad request"}))

        job_id = uuid.uuid4().hex[:12]
        job = {"id": job_id, "system": load_system_prompt(), "user": body}
        tmp = os.path.join(QUEUE, "inbox", job_id + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(job, fh, ensure_ascii=False, indent=1)
        os.replace(tmp, os.path.join(QUEUE, "inbox", job_id + ".json"))
        log(f"요청 {job_id} 접수 (취향 {body['preferences'].get('who')}/{body['preferences'].get('walk')}/{body['preferences'].get('time')}/{body['preferences'].get('view')})")

        out = os.path.join(QUEUE, "outbox", job_id + ".json")
        started = time.time()
        while time.time() - started < WAIT_SECONDS:
            if os.path.exists(out):
                time.sleep(0.2)
                answer = open(out, encoding="utf-8").read()
                log(f"요청 {job_id} 답 도착 ({time.time() - started:.1f}초)")
                return self._send(200, answer)
            time.sleep(0.3)
        inbox = os.path.join(QUEUE, "inbox", job_id + ".json")
        if os.path.exists(inbox):
            os.remove(inbox)
        log(f"요청 {job_id} 시간 초과")
        self._send(504, json.dumps({"error": "AI 역할이 제때 답하지 못했다"}))


if __name__ == "__main__":
    log(f"테스트 서버 시작: http://127.0.0.1:{PORT}/index.html")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
