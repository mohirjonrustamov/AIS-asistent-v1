"""Ishga tushirish: python -m app.run  (Windows: start.bat)."""
import os
import webbrowser
import threading

import uvicorn

HOST = os.environ.get("AIS_HOST", "127.0.0.1")
PORT = int(os.environ.get("AIS_PORT", "8000"))

if __name__ == "__main__":
    url = f"http://{'localhost' if HOST in ('0.0.0.0', '127.0.0.1') else HOST}:{PORT}"
    print(f"\n  AIS asistent ishga tushdi: {url}\n  To'xtatish: shu oynani yoping yoki Ctrl+C\n")
    if not os.environ.get("AIS_NO_BROWSER"):
        threading.Timer(2.0, lambda: webbrowser.open(url)).start()
    base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if os.environ.get("AIS_PROD") == "1":
        # internetga ochiq rejim: avto-qayta yuklash o'chiq, proksi (Cloudflare) sarlavhalariga ishoniladi
        uvicorn.run("app.main:app", host=HOST, port=PORT, log_level="warning", proxy_headers=True,
                    forwarded_allow_ips="127.0.0.1")
    else:
        uvicorn.run("app.main:app", host=HOST, port=PORT, log_level="warning",
                    reload=True, reload_dirs=[os.path.join(base, "app"), os.path.join(base, "gtd")])
