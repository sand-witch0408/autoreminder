#!/usr/bin/env python3
"""
Discord 服务器人数变动监控：检测到成员数增加时发邮件提醒，适合 GitHub Actions --once 模式。
"""

import json
import os
import smtplib
import ssl
import sys
import urllib.error
import urllib.request
from datetime import datetime
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

INVITE_CODE = os.getenv("INVITE_CODE", "elysianhorizon")
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.qq.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASS = os.getenv("SMTP_PASS", "")
MAIL_TO = os.getenv("MAIL_TO") or SMTP_USER
STATE_FILE = os.getenv("STATE_FILE", "member_count.txt")

INVITE_URL = f"https://discord.gg/{INVITE_CODE}"
API_URL = f"https://discord.com/api/v10/invites/{INVITE_CODE}?with_counts=true"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def fetch_member_count():
    req = urllib.request.Request(API_URL, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            guild = data.get("guild") or {}
            name = guild.get("name") or INVITE_CODE
            count = data.get("approximate_member_count")
            return name, count
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}") from e


def send_mail(subject, text):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr(("Discord 人数监控", SMTP_USER))
    recipients = [a.strip() for a in MAIL_TO.split(",") if a.strip()]
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(text, "plain", "utf-8"))

    ctx = ssl.create_default_context()
    if SMTP_PORT == 465:
        server = smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ctx, timeout=20)
    else:
        server = smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20)
        server.starttls(context=ctx)
    try:
        server.login(SMTP_USER, SMTP_PASS)
        server.sendmail(SMTP_USER, recipients, msg.as_string())
    finally:
        try:
            server.quit()
        except Exception:
            pass


def main():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            prev_raw = f.read().strip()
        prev_count = int(prev_raw) if prev_raw else None
    except FileNotFoundError:
        prev_count = None

    name, curr_count = fetch_member_count()
    if curr_count is None:
        log("未能获取到成员数量，本次跳过。")
        return

    log(f"服务器：{name} | 当前成员约：{curr_count} | 上次记录：{prev_count}")

    if prev_count is not None and curr_count > prev_count:
        diff = curr_count - prev_count
        body = (
            f"服务器：{name}\n"
            f"检测到新增成员约 +{diff} 人\n"
            f"上次记录：{prev_count} 人 -> 当前约：{curr_count} 人\n"
            f"检测时间：{datetime.now():%Y-%m-%d %H:%M:%S}\n"
            f"链接：{INVITE_URL}"
        )
        send_mail(f"🔔 {name} 成员增加了（+{diff}）", body)
        log("检测到人数增加，邮件已发送。")

    if curr_count != prev_count:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(f"{curr_count}\n")


if __name__ == "__main__":
    if "--once" not in sys.argv:
        log("请使用 --once 参数运行")
        sys.exit(1)
    main()
