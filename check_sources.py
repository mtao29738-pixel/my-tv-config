#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每天检测 looklook-harmony.json 里的影视源：
  - 逐个请求 ?ac=list，判断能不能拿到片单
  - 连续 3 天失败才从配置里移除（避免偶发超时/地域限制误删）
  - 输出 report.md（当天体检表）和 history.md（变更记录）
  - 存活源少于 5 个时直接报错退出，不覆盖原配置
"""
import json, os, socket, ssl, sys, urllib.request
from concurrent.futures import ThreadPoolExecutor

CONFIG   = "looklook-harmony-v2.json"
STATE    = "source-state.json"
REPORT   = "report.md"
HISTORY  = "history.md"
UA       = "Mozilla/5.0 (Linux; Android 12) AppleWebKit/537.36 Chrome/120 Safari/537.36"
TIMEOUT  = 15
MAX_FAIL = 3      # 连续失败次数达到这个值才移除
MIN_KEEP = 5      # 存活少于这个数就不写回，避免把配置清空

# 某些 runner 的 IPv6 不通，强制走 IPv4
_orig_gai = socket.getaddrinfo
socket.getaddrinfo = lambda h, p, f=0, t=0, pr=0, fl=0: _orig_gai(h, p, socket.AF_INET, t, pr, fl)

ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE


def probe(site):
    """返回 (是否可用, 说明)"""
    api = site.get("api", "")
    url = api + ("&" if "?" in api else "?") + "ac=list"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
            body = resp.read(60000).decode("utf-8", "ignore")
        try:
            data = json.loads(body)
            n = len(data.get("list") or [])
            total = data.get("total") or data.get("recordcount") or 0
            if n > 0:
                return True, f"{n} 条 / 共 {total}"
            return False, "返回了 JSON 但没有片单"
        except Exception:
            if '"list"' in body:
                return True, "返回含 list 字段"
            return False, "返回的不是 JSON：" + body[:40].replace("\n", " ")
    except Exception as e:
        return False, f"{type(e).__name__}: {str(e)[:60]}"


def main():
    with open(CONFIG, encoding="utf-8") as f:
        cfg = json.load(f)
    sites = cfg.get("sites", [])
    if not sites:
        print("配置里没有 sites，退出")
        return 1

    state = {}
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            state = json.load(f)

    with ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(probe, sites))

    alive, removed, rows = [], [], []
    for site, (ok, msg) in zip(sites, results):
        key = site.get("key", site.get("name", "?"))
        st = state.setdefault(key, {"fails": 0})
        if ok:
            st["fails"] = 0
            alive.append(site)
        else:
            st["fails"] = int(st.get("fails", 0)) + 1
            if st["fails"] >= MAX_FAIL:
                removed.append(site)
            else:
                alive.append(site)      # 还没到阈值，先保留
        rows.append((site.get("name", key), "正常" if ok else "异常", msg, st["fails"]))

    print(f"检测 {len(sites)} 个：正常 {sum(1 for _, ok in results if ok)}，"
          f"本次移除 {len(removed)}，保留 {len(alive)}")

    # 写回配置
    if len(alive) < MIN_KEEP:
        print(f"存活源只有 {len(alive)} 个（< {MIN_KEEP}），不写回，请人工检查")
        return 1
    cfg["sites"] = alive
    with open(CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)

    # 写报告
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)
    lines = ["# 影视源体检报告", "", f"更新时间：{now:%Y-%m-%d %H:%M}（北京时间）", "",
             f"- 配置内源数量：{len(sites)}", f"- 正常：{sum(1 for _, ok in results if ok)}",
             f"- 本次移除：{len(removed)}", "", "| 源 | 状态 | 说明 | 连续失败 |", "|---|---|---|---|"]
    for name, status, msg, fails in rows:
        lines.append(f"| {name} | {status} | {msg} | {fails} |")
    with open(REPORT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

    if removed:
        with open(HISTORY, "a", encoding="utf-8") as f:
            f.write(f"\n## {now:%Y-%m-%d}\n")
            for s in removed:
                f.write(f"- 移除 `{s.get('name')}` → {s.get('api')}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
