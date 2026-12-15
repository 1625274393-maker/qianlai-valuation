#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
refresh.py —— 抓蛋卷 16 个指数的估值（PE/PB/股息率 + 近 10 年滚动分位），
写出 data/valuation.json，供「钱来·个人资产管理工作台」作为云端备用数据源读取。

只依赖 Python 标准库。GitHub Actions 每天北京时间 19:10（UTC 11:10）自动运行；
也可在仓库 Actions 页点 "Run workflow" 手动触发。

设计要点（来自本机 tools/refresh_valuation.py 的实测结论）：
- 蛋卷接口没有 CORS 头、不支持 JSONP，浏览器直连必被拦 → 所以由云端 Action 抓，写成公开 JSON 让页面读。
- 不用接口返回的 eva_type（口径不是 PE 分位），按自算分位五档 20/40/60/80。
- bond_yeild 恒为 0.05，不是国债收益率，不引用。
- 接口 date 只给 "MM-DD"，按当年补年份；若跨年（1 月初抓到上一年 12-31）回退一年。
- 输出恒带 updated_at（北京时间），保证每天有提交、仓库不会因 60 天无活动被停掉定时任务。
- 若本次抓到的数据日期比仓库里已有 JSON 更旧（接口缓存/异常），拒绝回退，保持原文件并正常退出。

本文件不含任何个人数据：只有公开指数估值。
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta, timezone

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

API = "https://danjuanfunds.com/djapi/index_eva/detail/{}"

# (指数代码, 显示名称, 主指标, [关联基金/ETF代码], 说明)
# 与 workbuddy 页面、本机 tools/refresh_valuation.py 保持一致；新增持仓指数时三处同步补。
INDICES = [
    ("SH000300",   "沪深300",        "PE", ["110020", "000961", "510300"], ""),
    ("SH000905",   "中证500",        "PE", ["160119", "001052", "510500"], ""),
    ("SH000852",   "中证1000",       "PE", ["512100"], ""),
    ("SH000016",   "上证50",         "PE", ["510050"], ""),
    ("SZ399006",   "创业板指",       "PE", ["110026", "159915"], ""),
    ("SH000688",   "科创50",         "PB", ["588000", "011609"], "成分股盈利薄，PB 更稳"),
    ("SH000922",   "中证红利",       "PE", ["515080", "090010"], "股息率一并展示"),
    ("SH000015",   "上证红利",       "PE", ["510880"], ""),
    ("SZ399997",   "中证白酒（代理）", "PE", ["512690", "161725"], "蛋卷无中证酒(399987)，用中证白酒代理"),
    ("SH000932",   "主要消费",       "PE", ["159928"], ""),
    ("SZ399975",   "证券公司",       "PB", ["512880"], "券商盈利周期强，用 PB"),
    ("SZ399986",   "中证银行",       "PB", ["512800"], "银行用 PB"),
    ("HKHSI",      "恒生指数",       "PE", [], ""),
    ("HKHSCEI",    "国企指数",       "PE", [], ""),
    ("CSIH30533",  "中概互联50",     "PE", ["006327", "164906"], "QDII：溢价+汇率因素，参考性弱"),
    ("CSIH11136",  "中国互联",       "PE", [], "QDII，参考性弱"),
]

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "data", "valuation.json")
BEIJING = timezone(timedelta(hours=8))

# 少于该条数视为接口异常，不覆盖已有 JSON（避免把 16 条刷成残缺几条）
MIN_ROWS = 12


def band(pct):
    if pct < 0.20:
        return "低估"
    if pct < 0.40:
        return "偏低"
    if pct < 0.60:
        return "合理"
    if pct < 0.80:
        return "偏高"
    return "高估"


def fetch(code, retries=2):
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(API.format(code), headers={
                "User-Agent": UA,
                "Accept": "application/json",
                "Referer": "https://danjuanfunds.com/",
            })
            with urllib.request.urlopen(req, timeout=20) as r:
                d = json.loads(r.read().decode("utf-8"))
            return (d or {}).get("data")
        except Exception as e:  # noqa: BLE001
            last = e
            if i < retries:
                time.sleep(2 * (i + 1))
    raise last


def data_date(raw, today=None):
    """接口只给 'MM-DD'，补年份；跨年（1 月初抓到上一年 12-31）时回退一年。"""
    raw = str(raw or "").strip()
    today = today or datetime.now(BEIJING).date()
    m = raw
    try:
        parts = raw.split("-")
        m, dd = int(parts[0]), int(parts[1])
        d = date(today.year, m, dd)
    except Exception:
        return today.isoformat()
    if (d - today).days > 1:
        d = date(today.year - 1, d.month, d.day)
    return d.isoformat()


def ms_to_date(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, tz=BEIJING).date().isoformat()
    except Exception:
        return ""


def load_existing():
    try:
        with open(OUT, "r", encoding="utf-8") as f:
            d = json.load(f) or {}
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def main():
    now = datetime.now(BEIJING)
    print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] refresh valuation (GitHub Actions)")

    maybe_today = now.date()
    rows, failed, begin_at = [], [], ""
    for code, name, metric, rel, note in INDICES:
        try:
            x = fetch(code)
        except Exception as e:  # noqa: BLE001
            failed.append((code, str(e)[:80]))
            continue
        if not x:
            failed.append((code, "no data"))
            continue

        try:
            pe = round(float(x.get("pe") or 0), 4)
            pb = round(float(x.get("pb") or 0), 4)
            pe_pct = round(float(x.get("pe_percentile") or 0), 4)
            pb_pct = round(float(x.get("pb_percentile") or 0), 4)
            yld = round(float(x.get("yeild") or 0), 4)
        except Exception as e:  # noqa: BLE001
            failed.append((code, f"bad fields: {e}"))
            continue

        if not begin_at and x.get("begin_at"):
            begin_at = ms_to_date(x.get("begin_at"))

        pct = pe_pct if metric == "PE" else pb_pct
        dcount = data_date(x.get("date"), maybe_today)
        rows.append({
            "指数代码": code,
            "指数名称": name,
            "主指标": metric,
            "关联代码": ",".join(rel),
            "数据日期": dcount,
            "PE": pe,
            "PE分位": pe_pct,
            "PB": pb,
            "PB分位": pb_pct,
            "股息率": yld,
            "估值状态": band(pct),
        })
        print(f"  {code:<11} {name:<14} {metric} pct={pct*100:5.1f}% -> {band(pct)} "
              f"PE={pe:.2f} PB={pb:.2f} date={dcount}")

    print(f"ok={len(rows)} failed={len(failed)}")
    for c, e in failed:
        print(f"  x {c}: {e}")

    if len(rows) < MIN_ROWS:
        print(f"ERROR: only {len(rows)} rows (< {MIN_ROWS}); refuse to overwrite {OUT}")
        return 1

    new_date = max(r["数据日期"] for r in rows)
    old = load_existing()
    old_date = str(old.get("data_date") or "")
    if old_date and new_date < old_date:
        print(f"NOTE: fetched data_date {new_date} < existing {old_date}; keep existing file")
        return 0

    # 失败的那几只沿用旧 JSON 里同代码的记录（若有），避免整行消失
    if failed and old.get("items"):
        have = {r["指数代码"] for r in rows}
        for o in old["items"]:
            if o.get("指数代码") in have:
                continue
            for code, _ in failed:
                if o.get("指数代码") == code:
                    rows.append(o)
                    print(f"  keep previous row for failed {code}")
                    break

    rows.sort(key=lambda r: [c for c, *_ in INDICES].index(r["指数代码"])
              if r["指数代码"] in [c for c, *_ in INDICES] else 999)

    out = {
        "updated_at": now.isoformat(timespec="seconds"),
        "data_date": new_date if not failed else max(r["数据日期"] for r in rows),
        "window_begin": begin_at,
        "source": "danjuan index_eva detail",
        "count": len(rows),
        "items": rows,
    }
    # 完整成功时 data_date = 本次最新；有失败沿用旧行时也可能等于新日期，无影响

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, OUT)
    print(f"wrote {OUT} count={len(rows)} data_date={out['data_date']} updated_at={out['updated_at']}")
    if begin_at:
        print(f"percentile window begins {begin_at}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
