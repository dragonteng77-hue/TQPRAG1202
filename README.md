# TQP 考古題模擬考 + AI 老師（Streamlit）

上傳考古題 PDF → 自動拆題（含附圖）→ 模擬考 20 題 → 交卷批改 → AI 逐題講解；另有 AI 上課 / 問答分頁；講解與老師回覆旁有「🔊 朗讀」（edge-tts，需連網）。

## 本機執行
```
pip install -r requirements.txt
streamlit run app.py
```

## 部署到 Streamlit Community Cloud
1. 把本資料夾所有檔案放進 GitHub repo（`app.py`、`tqp_core.py`、`tqp_parser.py`、`requirements.txt`、`.streamlit/config.toml`）。
2. 到 share.streamlit.io → New app → 選這個 repo，Main file path 填 `app.py`。
3. Advanced settings → Secrets 貼上：
   ```
   GROQ_API_KEY = "gsk_你的金鑰"
   ```
4. Deploy。打開網址後，在左側上傳考古題 PDF 即可。

## 注意
- 金鑰只放在 Secrets，不要寫進程式碼；PDF 不要上傳到 GitHub。
- 題庫與成績只存在目前的瀏覽器工作階段，重新整理或閒置後會消失，每次使用請重新上傳 PDF。
