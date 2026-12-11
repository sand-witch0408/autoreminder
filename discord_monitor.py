#!/usr/bin/env python3
"""
Discord 邀请链接监控：链接一旦生效，立刻发邮件通知，并（在本机运行时）自动打开浏览器。

只用 Python 标准库，不需要 pip install。需要 Python 3.7+。

用法：
    python discord_monitor.py --test    # 先发一封测试邮件，确认邮箱配置没问题
    python discord_monitor.py           # 常驻监控（Ctrl+C 停止），适合自己的电脑/云服务器
    python discord_monitor.py --once    # 只检查一次就退出，适合 GitHub Actions / crontab
"""

import json
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from datetime import datetime
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

# ====================== 配置区（改这里，或用同名环境变量）======================

# 邀请码，即 discord.gg/ 后面那一段
INVITE_CODE = os.getenv("INVITE_CODE", "elysianhorizon")

# 检查间隔（秒）。30 秒比较稳妥；太短可能被 Discord 限流
CHECK_INTERVAL = int(os.getenv("CHECK_INTERVAL", "30"))

# 邮箱 SMTP 设置（常用邮箱见下方说明）
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.qq.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))          # 465 = SSL，587 = STARTTLS
SMTP_USER = os.getenv("SMTP_USER", "你的邮箱@qq.com")     # 发件邮箱
SMTP_PASS = os.getenv("SMTP_PASS", "你的SMTP授权码")       # 注意是"授权码/应用专用密码"，不是登录密码
MAIL_TO = os.getenv("MAIL_TO") or SMTP_USER             # 收件邮箱，多个用英文逗号分隔

# 仅 --once 模式使用：记录上次状态，避免链接开放期间每次检查都重复发邮件
STATE_FILE = os.getenv("STATE_FILE", "state.txt")

# 链接生效时，是否自动在本机浏览器打开（在服务器上运行时会自动无效）
OPEN_BROWSER = os.getenv("OPEN_BROWSER", "1") == "1"

# 常用邮箱 SMTP：
#   QQ 邮箱   smtp.qq.com : 465   （设置 → 账号 → 开启 SMTP → 获取授权码）
#   163 邮箱  smtp.163.com : 465  （设置 → POP3/SMTP/IMAP → 开启 → 授权码）
#   Gmail     smtp.gmail.com : 465 （需开启两步验证，再生成"应用专用密码"）
#   Outlook   smtp.office365.com : 587

# ============================== 以下无需修改 ==============================

INVITE_URL = f"https://discord.gg/{INVITE_CODE}"
API_URL = f"https://discord.com/api/v10/invites/{INVITE_CODE}?with_counts=true&with_expiration=true"
HEADERS = {
    # 不带浏览器 UA 时，Discord 前面的 Cloudflare 可能直接拒绝
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json",
}


def log(msg):
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def check_invite():
    """返回 (状态, 附加数据)。状态：open / closed / ratelimited / error"""
    req = urllib.request.Request(API_URL, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return "open", json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="ignore")
        if e.code == 404:  # Unknown Invite：链接当前无效
            return "closed", None
        if e.code == 429:  # 被限流，按服务器要求等待
            try:
                wait = float(json.loads(body).get("retry_after", 60))
            except Exception:
                wait = float(e.headers.get("Retry-After", 60))
            return "ratelimited", wait
        return "error", f"HTTP {e.code}"
    except Exception as e:  # 网络断开、超时等
        return "error", str(e)


def send_mail(subject, text, html):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(subject, "utf-8")
    msg["From"] = formataddr(("Discord 监控", SMTP_USER))
    recipients = [a.strip() for a in MAIL_TO.split(",") if a.strip()]
    msg["To"] = ", ".join(recipients)
    msg.attach(MIMEText(text, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))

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
            server.quit()  # 部分邮箱（如 QQ）在 quit 时会报错，但邮件已发出，忽略即可
        except Exception:
            pass


def notify_open(data):
    guild = (data or {}).get("guild") or {}
    name = guild.get("name") or INVITE_CODE
    members = (data or {}).get("approximate_member_count")
    online = (data or {}).get("approximate_presence_count")
    expires = (data or {}).get("expires_at")

    lines = [f"服务器：{name}"]
    if members is not None:
        lines.append(f"成员约 {members} 人，在线约 {online} 人")
    if expires:
        lines.append(f"邀请将于 {expires} 过期")
    lines.append(f"检测时间：{datetime.now():%Y-%m-%d %H:%M:%S}")
    lines.append("")
    lines.append(f"点击加入：{INVITE_URL}")
    text = "\n".join(lines)

    html_info = "<br>".join(l for l in lines[:-2])
    html = (
        f"<div style='font-family:sans-serif;font-size:16px'>"
        f"<p><b>🟢 Discord 邀请链接已开放！</b></p>"
        f"<p>{html_info}</p>"
        f"<p><a href='{INVITE_URL}' style='display:inline-block;padding:12px 24px;"
        f"background:#5865F2;color:#fff;border-radius:6px;text-decoration:none;"
        f"font-size:18px'>立即加入 →</a></p>"
        f"<p style='color:#888'>{INVITE_URL}</p></div>"
    )
    send_mail(f"🟢 Discord 链接开放了：{name}", text, html)


def run_once():
    """检查一次就退出。靠 STATE_FILE 记住上次状态，只在"关闭 → 开放"时发邮件。"""
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            prev = f.read().strip()
    except FileNotFoundError:
        prev = ""

    status, data = check_invite()
    log(f"当前状态：{status}（上次记录：{prev or '无'}）")

    new_state = prev
    if status == "open":
        if prev != "open":
            notify_open(data)  # 发送失败会抛异常，状态不更新，下次运行会重试
            log("🟢 链接已开放，邮件已发送。")
        new_state = "open"
    elif status == "closed":
        new_state = "closed"
    elif status == "ratelimited":
        log(f"被限流（建议等待 {data:.0f} 秒），本次跳过")
    else:
        log(f"检查出错：{data}，本次跳过")

    if new_state != prev:  # 只有状态变化才写文件，避免产生无意义的提交
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            f.write(new_state + "\n")


def main():
    if "--once" in sys.argv:
        run_once()
        return

    if "--test" in sys.argv:
        log("发送测试邮件……")
        send_mail(
            "Discord 监控：测试邮件",
            f"邮箱配置正常。监控目标：{INVITE_URL}",
            f"<p>邮箱配置正常。监控目标：<a href='{INVITE_URL}'>{INVITE_URL}</a></p>",
        )
        log("测试邮件已发送，请检查收件箱（也看看垃圾邮件箱）。")
        return

    log(f"开始监控 {INVITE_URL}，每 {CHECK_INTERVAL} 秒检查一次")
    notified = False
    last_heartbeat = time.time()

    while True:
        status, data = check_invite()

        if status == "open":
            if not notified:
                log("🟢 链接已开放！正在发送邮件……")
                if OPEN_BROWSER:
                    try:
                        webbrowser.open(INVITE_URL)
                    except Exception:
                        pass
                try:
                    notify_open(data)
                    notified = True  # 同一次开放期间只通知一次
                    log("邮件已发送。")
                except Exception as e:
                    log(f"邮件发送失败：{e}（下一轮会重试）")

        elif status == "closed":
            if notified:
                log("链接已再次关闭，继续等待下一次开放。")
            notified = False

        elif status == "ratelimited":
            log(f"被限流，等待 {data:.0f} 秒")
            time.sleep(data + 1)
            continue

        else:
            log(f"检查出错：{data}")

        if time.time() - last_heartbeat > 1800:  # 每 30 分钟报一次平安
            log(f"仍在监控中（当前状态：{status}）")
            last_heartbeat = time.time()

        time.sleep(CHECK_INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("已停止。")
