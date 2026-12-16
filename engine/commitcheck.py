"""커밋할 가치가 있는 변경인지 판단 (10분마다 실행 → 커밋 수 줄이기).

docs/data 의 바뀐 JSON 파일을 직전 커밋(HEAD)과 비교하되, 실행할 때마다 바뀌는 값
(갱신 시각, 현재가 등)은 무시한다. 의미 있는 변경(새 신호·알림 기록·특이 코인·모의 거래 등)이 있으면 0, 없으면 1을 돌려준다.
단, 마지막 커밋이 MAX_GAP 보다 오래됐으면 화면의 '마지막 분석' 시각이 너무 낡지 않도록 커밋한다.
"""
from __future__ import annotations
import json
import subprocess
import sys
import time

# 현재가가 들어간 설명 문구(text·note)도 매번 바뀌므로 무시. 새 신호는 key·rule·side 등 다른 필드로 드러난다.
VOLATILE = {"updated_at", "last_run", "generated_at", "price", "trade_price", "signed_change_rate", "acc_trade_price_24h", "text", "note"}
MAX_GAP = 60 * 60       # 초: 변화가 없어도 1시간에 한 번은 커밋


def strip(x):
    if isinstance(x, dict):
        return {k: strip(v) for k, v in x.items() if k not in VOLATILE}
    if isinstance(x, list):
        return [strip(v) for v in x]
    if isinstance(x, float):
        return round(x, 6)
    return x


def _git(*a):
    return subprocess.run(["git", *a], capture_output=True, text=True).stdout


def meaningful(paths, head_text, new_text):
    """paths 중 하나라도 휘발성 값 외에 바뀌었으면 그 경로를 돌려준다."""
    for p in paths:
        old, new = head_text(p), new_text(p)
        if old is None or new is None or not p.endswith(".json"):
            return p
        try:
            if strip(json.loads(old)) != strip(json.loads(new)):
                return p
        except ValueError:
            return p
    return None


def main():
    paths = [p for p in _git("diff", "--name-only", "HEAD", "--", "docs/data").split() if p]
    paths += [p for p in _git("ls-files", "--others", "--exclude-standard", "docs/data").split() if p]
    if not paths:
        print("변경 없음")
        return 1

    def head_text(p):
        r = subprocess.run(["git", "show", f"HEAD:{p}"], capture_output=True, text=True)
        return r.stdout if r.returncode == 0 else None

    def new_text(p):
        try:
            with open(p, encoding="utf-8") as f:
                return f.read()
        except OSError:                                  # 지워진 파일 (삭제한 봇의 매매기록 등) = 의미 있는 변경
            return None
    hit = meaningful(paths, head_text, new_text)
    if hit:
        print("의미 있는 변경:", hit)
        return 0
    last = int(_git("log", "-1", "--format=%ct").strip() or 0)
    if time.time() - last >= MAX_GAP:
        print("1시간 동안 커밋이 없어 갱신 시각 저장")
        return 0
    print("시각·현재가만 바뀜 → 커밋 생략")
    return 1


if __name__ == "__main__":
    sys.exit(main())
