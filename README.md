# qianlai-valuation

「钱来 · 个人资产管理工作台」的**公开指数估值数据源**。本仓库只存放公开指数（沪深300、中证500、中证1000 等 16 个）的 PE / PB / 股息率与近 10 年滚动分位，**不含任何个人持仓、交易或账户信息**。

- `refresh.py`：抓取蛋卷指数估值接口，生成 `data/valuation.json`（仅用 Python 标准库）。
- `.github/workflows/refresh.yml`：每天北京时间 19:10（UTC 11:10）自动运行并提交 JSON；可在 Actions 页点 **Run workflow** 手动触发。
- `data/valuation.json`：页面读取的公开数据文件。

页面读取地址：

```
https://raw.githubusercontent.com/1625274393-maker/qianlai-valuation/main/data/valuation.json
```

说明：蛋卷接口没有 CORS 头，浏览器里的页面无法直连；由 GitHub Actions 在云端抓取并写成这份静态 JSON，因此即使家机不开机也能更新。数据仅供个人参考，不构成投资建议。
