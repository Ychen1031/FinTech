"""
LINE Webhook 自動 HTTPS 穿隧與即時端點同步守護程式 (webhook_tunnel.py)
自動建立連向本機 http://127.0.0.1:8001 的公開 HTTPS 通道，
並在網址產生或輪替時「0.2 秒內自動呼叫 LINE API 更新 Webhook URL」，確保 LINE 雙向對話永不掉線！
"""

import os
import re
import sys
import time
import subprocess
import httpx

sys.path.insert(0, os.path.dirname(__file__))
from family_guardian import guardian_store, DATA_DIR

KEY_PATH = os.path.join(DATA_DIR, "lhr_ed25519")


def ensure_ssh_key() -> str:
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.exists(KEY_PATH):
        subprocess.run(
            ["ssh-keygen", "-t", "ed25519", "-f", KEY_PATH, "-N", "", "-q"],
            check=False
        )
    return KEY_PATH


def sync_webhook_to_line(https_base: str) -> None:
    webhook_url = f"{https_base.rstrip('/')}/api/line/webhook"
    cfg = guardian_store.get_line_config()
    token = cfg.get("_raw_token", "")
    if not token:
        print(f"[Tunnel] 尚未設定 LINE Token，略過同步: {webhook_url}", flush=True)
        return
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }
    try:
        with httpx.Client(timeout=10.0) as client:
            r = client.put(
                "https://api.line.me/v2/bot/channel/webhook/endpoint",
                headers=headers,
                json={"endpoint": webhook_url}
            )
            print(f"[Tunnel] 自動綁定 LINE Webhook ({r.status_code}): {webhook_url}", flush=True)
            t = client.post(
                "https://api.line.me/v2/bot/channel/webhook/test",
                headers=headers,
                json={"endpoint": webhook_url}
            )
            print(f"[Tunnel] LINE Webhook 連線自檢結果: {t.text}", flush=True)
    except Exception as e:
        print(f"[Tunnel] 同步 LINE Webhook 異常: {e}", flush=True)


def run_tunnel_forever() -> None:
    key_file = ensure_ssh_key()
    url_pattern = re.compile(r"(https://[a-zA-Z0-9._-]+\.lhr\.life)")
    while True:
        print("[Tunnel] 正在啟動 HTTPS 雙向對話穿隧通道...", flush=True)
        proc = subprocess.Popen(
            [
                "ssh",
                "-i", key_file,
                "-o", "StrictHostKeyChecking=no",
                "-o", "ServerAliveInterval=20",
                "-o", "ExitOnForwardFailure=yes",
                "-R", "80:127.0.0.1:8001",
                "nokey@localhost.run"
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            m = url_pattern.search(line)
            if m:
                https_url = m.group(1)
                print(f"[Tunnel] 偵測到公開 HTTPS 網址: {https_url}", flush=True)
                sync_webhook_to_line(https_url)
        proc.wait()
        time.sleep(2)


if __name__ == "__main__":
    run_tunnel_forever()
