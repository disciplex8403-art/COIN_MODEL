"""HTTP 헬퍼. 같은 항목에서 3회 연속 실패하면 포기하고 다음으로 넘어간다."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

UA = {"User-Agent": "Mozilla/5.0 (coin-signal)", "Accept": "application/json"}
LOG = []          # 실패 기록 (README/signals.json 에 노출)


def get_json(url, params=None, headers=None, retries=3, timeout=15):
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={**UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = f"HTTP {e.code}"
            if e.code == 429:
                time.sleep(1.5 * (i + 1))
            elif e.code in (403, 404, 451):
                break               # 재시도해도 소용없음 (지역 차단 등)
        except Exception as e:      # noqa
            last = type(e).__name__
        time.sleep(0.4 * (i + 1))
    LOG.append(f"{url.split('?')[0]} 실패: {last}")
    return None


def post_json(url, payload, headers=None, timeout=15):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers={**UA, "Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status
    except Exception as e:  # noqa
        LOG.append(f"POST {url.split('?')[0]} 실패: {type(e).__name__}")
        return None
