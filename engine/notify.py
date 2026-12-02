"""알림 전송: ntfy(폰 푸시, 앱 설치 후 토픽 구독) 와 텔레그램(선택). 환경변수/시크릿으로 설정."""
import os
from . import net


def build_message(coin_label, sigs):
    lines = []
    for s in sigs:
        icon = "🟢 매수 신호" if s.side == "BUY" else "🔴 매도 신호"
        tag = {"live": "장중·미확정", "close": "마감 확정", "price": "현재가"}.get(s.stage, "")
        lines.append(f"{icon} ({tag}) [규칙{s.rule_id} {s.rule}]\n{s.text}")
    return "\n\n".join(lines)


def send(title, message, priority=3):
    sent = []
    topic = os.environ.get("NTFY_TOPIC")
    if topic:
        server = os.environ.get("NTFY_SERVER", "https://ntfy.sh")
        if net.post_json(server, dict(topic=topic, title=title, message=message, priority=priority, tags=["chart_with_upwards_trend"])):
            sent.append("ntfy")
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if tok and chat:
        if net.post_json(f"https://api.telegram.org/bot{tok}/sendMessage", dict(chat_id=chat, text=f"{title}\n\n{message}")):
            sent.append("telegram")
    return sent
