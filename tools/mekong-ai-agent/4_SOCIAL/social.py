# -*- coding: utf-8 -*-
"""Mekong Social Gate v1.0-rc1
ด่านตรวจและเผยแพร่โซเชียล เปิดเฉพาะเครื่องนี้ ใช้ Python มาตรฐานเท่านั้น"""
import datetime as dt, hashlib, http.server, json, mimetypes, os, re, secrets, shutil
import subprocess, sys, threading, urllib.error, urllib.parse, urllib.request, uuid, webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIZ = HERE.parent / "2_BUSINESS"
DRAFTS, MEDIA, HANDOFF, REC = (HERE / n for n in ("drafts", "media", "handoff", "records"))
STATE, LOG, STOP = REC / "state.json", REC / "log.jsonl", HERE / "STOP"
CONFIG, SECRET = HERE / "config.json", HERE / "secrets.local.json"
FB = os.environ.get("MEKONG_FB", "https://graph.facebook.com/v27.0")
FBUP = os.environ.get("MEKONG_FBUP", "https://rupload.facebook.com/video-upload/v27.0")
LINE = os.environ.get("MEKONG_LINE", "https://api.line.me/v2/bot")
LOCK = threading.RLock()
CHANNELS = {"facebook", "line", "tiktok", "youtube"}
BANNED = ["รับประกัน", "การันตี", "ดีที่สุด", "แน่นอน 100", "ได้ผลแน่นอน", "เพิ่มผลผลิตแน่นอน",
          "ถูกที่สุด", "เจ้าเดียว", "ผูกขาด", "รวยแน่", "ไม่มีความเสี่ยง"]
ID_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{2,60}$")
TH = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")


class Definite(Exception):
    """ปลายทางปฏิเสธชัดเจน ไม่มีโพสต์เกิดขึ้น"""


class Unclear(Exception):
    """ไม่รู้ว่าปลายทางรับหรือยัง ห้ามส่งซ้ำเอง"""


def now(): return dt.datetime.now().isoformat(timespec="seconds")
def today(): return dt.date.today().isoformat()


def load(p, default=None):
    try:
        return json.loads(Path(p).read_text("utf-8-sig"))
    except FileNotFoundError:
        return default


def save(p, obj):
    p = Path(p); t = p.with_name(p.name + ".tmp")
    t.write_text(json.dumps(obj, ensure_ascii=False, indent=2), "utf-8")
    os.replace(t, p)


def log(event, **kw):
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"at": now(), "event": event, **kw}, ensure_ascii=False) + "\n")


def config():
    c = {"mode": "test", "max_posts_per_day": 3, "max_line_recipients": 300}
    c.update(load(CONFIG, {}) or {})
    if c["mode"] not in ("test", "draft", "live"): c["mode"] = "test"
    return c


def media_path(name):
    if not name or Path(name).name != name or name.startswith("."): return None
    p = MEDIA / name
    return p if p.is_file() and not p.is_symlink() else None


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()


def fingerprint(d):
    m = media_path(d.get("media"))
    keep = {k: d.get(k) for k in ("id", "ref", "unit", "channels", "type", "text", "media", "claims",
                                  "media_rights", "people", "ai_generated")}
    keep["media_sha"] = sha(m) if m else ""
    return hashlib.sha256(json.dumps(keep, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def numbers(s):
    s = str(s).translate(TH)
    return {re.sub(r"[,\s-]", "", n).rstrip(".") for n in re.findall(r"\d[\d,.\-]*", s)} - {""}


def probe(p):
    exe = shutil.which("ffprobe")
    if not exe: return None
    try:
        r = subprocess.run([exe, "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:format=duration", "-of", "json", str(p)],
                           capture_output=True, text=True, timeout=30)
        j = json.loads(r.stdout); s = j["streams"][0]
        return s["width"], s["height"], float(j["format"]["duration"])
    except Exception:
        return None


def normalize(d):
    if not isinstance(d, dict): raise ValueError("ใบโพสต์ต้องเป็น JSON หนึ่งชุด")
    if not ID_OK.match(str(d.get("id", ""))): raise ValueError("id ต้องเป็นอังกฤษ ตัวเลข - หรือ _ เท่านั้น")
    ch, cl = d.get("channels"), d.get("claims", [])
    if not isinstance(ch, list) or not all(isinstance(x, str) for x in ch): raise ValueError("channels ต้องเป็นรายการ")
    if not isinstance(cl, list) or not all(isinstance(x, str) for x in cl): raise ValueError("claims ต้องเป็นรายการ")
    return {"id": d["id"], "ref": str(d.get("ref", "")), "unit": str(d.get("unit", "")),
            "channels": list(dict.fromkeys(ch)), "type": str(d.get("type", "text")),
            "text": str(d.get("text", "")).strip(), "media": str(d.get("media") or ""),
            "claims": list(dict.fromkeys(cl)), "media_rights": str(d.get("media_rights", "unknown")),
            "people": str(d.get("people", "unknown")), "ai_generated": d.get("ai_generated") is True}


def check(d):
    """คืน (ข้อที่ต้องแก้, ข้อควรระวัง)"""
    bad, warn = [], []
    units = {u["id"]: u for u in load(BIZ / "units.json", [])}
    facts = {f["id"]: f for f in load(BIZ / "facts.json", [])}
    u = units.get(d["unit"])
    if not u: bad.append("ไม่พบหน่วยธุรกิจ " + (d["unit"] or "(ว่าง)"))
    else:
        if u["status"] not in ("เปิด", "ทดลอง"): bad.append(f"{u['name']} มีสถานะ “{u['status']}” จึงโฆษณาไม่ได้")
        if not u.get("confirmed_by"): bad.append(f"ยังไม่มีคนยืนยันสถานะของ {u['name']}")
    if not d["text"]: bad.append("ยังไม่มีข้อความ")
    if not d["channels"]: bad.append("ยังไม่เลือกช่องทาง")
    for c in d["channels"]:
        if c not in CHANNELS: bad.append("ไม่รู้จักช่องทาง " + c)
    if d["type"] not in ("text", "photo", "reel"): bad.append("type ต้องเป็น text, photo หรือ reel")
    if "line" in d["channels"]:
        if d["type"] != "text": bad.append("LINE ในรุ่นนี้ส่งได้เฉพาะข้อความ ให้แยกใบโพสต์")
        if len(d["text"]) > 5000: bad.append("ข้อความ LINE ยาวเกิน 5,000 ตัวอักษร")
    if {"tiktok", "youtube"} & set(d["channels"]) and d["type"] != "reel": bad.append("TikTok และ YouTube ต้องเป็นวิดีโอ (reel)")
    low = d["text"].lower()
    for w in BANNED:
        if w in low: bad.append(f"มีคำต้องห้าม “{w}”")
    allowed = set()
    for c in d["claims"]:
        f = facts.get(c)
        if not f: bad.append("ไม่พบข้อเท็จจริง " + c); continue
        if not f.get("confirmed_by"): bad.append(f"{c} ยังไม่มีคนยืนยัน")
        if f.get("expires") and f["expires"] < today(): bad.append(f"{c} หมดอายุแล้ว")
        if not f.get("public"): bad.append(f"{c} เป็นข้อมูลภายใน ห้ามเผยแพร่")
        if f.get("unit") not in ("", "ALL", d["unit"]): bad.append(f"{c} เป็นของหน่วยอื่น")
        allowed |= numbers(f["text"])
    extra = sorted(numbers(d["text"]) - allowed)
    if extra: bad.append("ตัวเลขที่ไม่มีในข้อเท็จจริงที่อ้าง: " + ", ".join(extra))
    if not d["claims"]: warn.append("ไม่ได้อ้างข้อเท็จจริง ตรวจว่าเป็นเพียงการเล่าเรื่องทั่วไป")
    if d["type"] in ("photo", "reel"):
        m = media_path(d["media"])
        if not m: bad.append("ไม่พบไฟล์สื่อในโฟลเดอร์ media")
        else:
            ext = m.suffix.lower()
            if d["type"] == "photo" and (ext not in (".jpg", ".jpeg", ".png") or m.stat().st_size > 10_000_000):
                bad.append("ภาพต้องเป็น JPG หรือ PNG ไม่เกิน 10 MB")
            if d["type"] == "reel":
                if ext != ".mp4": bad.append("วิดีโอต้องเป็น MP4")
                else:
                    p = probe(m)
                    if not p: warn.append("ตรวจขนาดวิดีโอไม่ได้ ให้คนตรวจว่าเป็นแนวตั้ง 9:16 ยาว 3–90 วินาที")
                    else:
                        w, h, s = p
                        if abs(w / h - 9 / 16) > .01 or w < 540: bad.append(f"วิดีโอต้องเป็น 9:16 และกว้างอย่างน้อย 540 (ไฟล์นี้ {w}x{h})")
                        if not 3 <= s <= 90: bad.append(f"วิดีโอต้องยาว 3–90 วินาที (ไฟล์นี้ {s:.1f})")
        if d["media_rights"] not in ("own", "licensed"): bad.append("ยังไม่ยืนยันสิทธิ์ใช้สื่อ")
        if d["people"] not in ("none", "consented"): bad.append("ยังไม่ยืนยันว่าบุคคลในภาพยินยอม")
    if d["ai_generated"] and not re.search(r"(?<![a-z])ai(?![a-z])", low) and "เอไอ" not in d["text"]: bad.append("สื่อที่สร้างด้วย AI ต้องเขียนบอกในข้อความ")
    return bad, warn


# ---------- เครือข่าย ----------
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None


OPENER = urllib.request.build_opener(NoRedirect)


def call(method, url, data=None, headers=None, commit=False, timeout=60):
    if commit and STOP.exists(): raise Definite("หยุดฉุกเฉินก่อนเผยแพร่")
    req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    try:
        with OPENER.open(req, timeout=timeout) as r:
            raw = r.read()
        try: return json.loads(raw or b"{}")
        except ValueError: raise (Unclear if commit else Definite)("ปลายทางตอบกลับในรูปแบบที่อ่านไม่ได้")
    except urllib.error.HTTPError as e:
        body = e.read(2000).decode("utf-8", "replace")
        try:
            j = json.loads(body); msg = (j.get("error") or {}).get("message") if isinstance(j.get("error"), dict) else j.get("message")
        except ValueError: msg = ""
        text = f"ปลายทางตอบ {e.code}: {msg or 'ไม่มีรายละเอียด'}"
        for t in (load(SECRET, {}) or {}).values():
            if t and len(str(t)) > 12: text = text.replace(str(t), "***")
        raise (Unclear if commit and e.code >= 500 else Definite)(text[:400])
    except (urllib.error.URLError, OSError) as e:
        raise (Unclear if commit else Definite)("ติดต่อปลายทางไม่ได้: " + type(e).__name__)


def form(d): return urllib.parse.urlencode(d).encode()


def multipart(fields, name, path):
    b = "----mekong" + secrets.token_hex(12); out = []
    for k, v in fields.items():
        out.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    ct = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    out.append(f'--{b}\r\nContent-Disposition: form-data; name="{name}"; filename="upload{path.suffix}"\r\nContent-Type: {ct}\r\n\r\n'.encode())
    out += [path.read_bytes(), f"\r\n--{b}--\r\n".encode()]
    return b"".join(out), "multipart/form-data; boundary=" + b


def send_facebook(d, mode):
    s = load(SECRET, {}) or {}; page, tok = str(s.get("facebook_page_id", "")), s.get("facebook_page_token", "")
    if not page.isdigit() or not tok: raise Definite("ยังไม่ได้ใส่ Page ID หรือโทเค็นของ Facebook")
    auth = {"Authorization": "Bearer " + tok}
    if d["type"] == "reel":
        m = media_path(d["media"])
        r = call("POST", f"{FB}/{page}/video_reels", form({"upload_phase": "start"}), auth)
        vid = str(r.get("video_id", ""))
        if not vid.isdigit(): raise Definite("Facebook ไม่ส่งเลขวิดีโอกลับมา")
        up = call("POST", f"{FBUP}/{vid}", m.read_bytes(),
                  {"Authorization": "OAuth " + tok, "offset": "0", "file_size": str(m.stat().st_size),
                   "Content-Type": "application/octet-stream"}, timeout=600)
        if not up.get("success"): raise Definite("อัปโหลดวิดีโอไม่สำเร็จ")
        f = {"upload_phase": "finish", "video_id": vid, "description": d["text"],
             "video_state": "PUBLISHED" if mode == "live" else "DRAFT"}
        if d["ai_generated"]: f["is_ai_generated"] = "true"
        r = call("POST", f"{FB}/{page}/video_reels", form(f), auth, commit=True)
        if not r.get("success"): raise Unclear("Facebook ไม่ยืนยันผล")
        return vid
    f = {"message": d["text"]}
    if d["type"] == "photo":
        body, ct = multipart({"published": "false"}, "source", media_path(d["media"]))
        r = call("POST", f"{FB}/{page}/photos", body, {**auth, "Content-Type": ct}, timeout=180)
        if not r.get("id"): raise Definite("อัปโหลดภาพไม่สำเร็จ")
        f["attached_media[0]"] = json.dumps({"media_fbid": str(r["id"])})
    if mode == "draft": f.update(published="false", unpublished_content_type="DRAFT")
    r = call("POST", f"{FB}/{page}/feed", form(f), auth, commit=True)
    if not r.get("id"): raise Unclear("Facebook ไม่ส่งเลขโพสต์กลับมา")
    return str(r["id"])


def line_budget():
    tok = (load(SECRET, {}) or {}).get("line_channel_token", "")
    if not tok: raise Definite("ยังไม่ได้ใส่โทเค็นของ LINE")
    auth = {"Authorization": "Bearer " + tok}
    q = call("GET", LINE + "/message/quota", headers=auth)
    used = call("GET", LINE + "/message/quota/consumption", headers=auth).get("totalUsage")
    day = (dt.date.today() - dt.timedelta(days=1)).strftime("%Y%m%d")
    f = call("GET", LINE + "/insight/followers?date=" + day, headers=auth)
    if q.get("type") != "limited" or not isinstance(q.get("value"), int) or not isinstance(used, int):
        raise Definite("อ่านโควตา LINE ไม่ได้ จึงไม่ส่ง")
    if f.get("status") != "ready" or not isinstance(f.get("followers"), int):
        raise Definite("LINE ยังไม่แจ้งจำนวนผู้ติดตาม จึงประเมินค่าใช้จ่ายไม่ได้")
    return auth, f["followers"], q["value"] - used


def send_line(d, retry_key):
    auth, people, left = line_budget()
    cap = int(config()["max_line_recipients"])
    if people > left: raise Definite(f"ผู้รับประมาณ {people} คน แต่โควตาเหลือ {left} จึงไม่ส่งเพื่อกันค่าใช้จ่าย")
    if people > cap: raise Definite(f"ผู้รับประมาณ {people} คน เกินเพดาน {cap} ที่ตั้งไว้")
    call("POST", LINE + "/message/broadcast", json.dumps({"messages": [{"type": "text", "text": d["text"]}]}).encode(),
         {**auth, "Content-Type": "application/json", "X-Line-Retry-Key": retry_key}, commit=True)
    return f"ผู้รับประมาณ {people} คน"


def send_handoff(d, ch):
    out = HANDOFF / f"{d['id']}_{ch}"; out.mkdir(parents=True, exist_ok=True)
    shutil.copy2(media_path(d["media"]), out / d["media"])
    (out / "caption.txt").write_text(d["text"], "utf-8-sig")
    return "handoff/" + out.name


# ---------- งานหลัก ----------
def drafts():
    out = []
    for p in sorted(DRAFTS.glob("*.json")):
        try:
            d = normalize(load(p))
            if p.stem != d["id"]: raise ValueError("ชื่อไฟล์ไม่ตรงกับ id")
            out.append(d)
        except Exception as e:
            out.append({"id": p.stem, "broken": str(e)})
    return out


def get(i):
    if not ID_OK.match(str(i)): raise ValueError("id ไม่ถูกต้อง")
    d = load(DRAFTS / f"{i}.json")
    if d is None: raise ValueError("ไม่พบใบโพสต์")
    return normalize(d)


def locked(st): return any(r["state"] in ("sending", "sent", "draft", "unknown", "handoff") for r in st.get("results", {}).values())


def overview():
    with LOCK:
        st = load(STATE, {}) or {}; rows = []
        for d in drafts():
            if "broken" in d: rows.append(d); continue
            s = st.get(d["id"], {}); bad, warn = check(d); ap = s.get("approval")
            rows.append({**d, "bad": bad, "warn": warn, "locked": locked(s), "results": s.get("results", {}),
                         "tested": s.get("tested", ""), "approval": ap,
                         "approved": bool(ap and ap["hash"] == fingerprint(d))})
        sec = load(SECRET, {}) or {}
        return {"drafts": rows, "units": load(BIZ / "units.json", []), "facts": load(BIZ / "facts.json", []),
                "config": config(), "stopped": STOP.exists(),
                "media": sorted(p.name for p in MEDIA.iterdir() if p.is_file() and not p.name.startswith(".")),
                "has": {"facebook": bool(sec.get("facebook_page_token")), "line": bool(sec.get("line_channel_token"))}}


def who(b):
    n = str(b.get("by", "")).strip()
    if len(n) < 2: raise ValueError("ใส่ชื่อผู้กดก่อน")
    return n[:60]


def act(a, b):
    if a == "stop":  # ไม่รอคิว เพื่อหยุดได้แม้กำลังอัปโหลด
        STOP.write_text(now(), "utf-8"); log("stop"); return "หยุดแล้ว ช่องทางที่ยังไม่เริ่มจะไม่ถูกส่ง"
    with LOCK:
        st = load(STATE, {}) or {}
        if a == "save":
            d = normalize(b.get("draft"))
            if locked(st.get(d["id"], {})): raise ValueError("ใบโพสต์นี้ส่งแล้ว ให้ใช้ id ใหม่")
            if b.get("new") and (DRAFTS / f"{d['id']}.json").exists(): raise ValueError("มี id นี้แล้ว")
            save(DRAFTS / f"{d['id']}.json", d); log("save", id=d["id"]); return "บันทึกแล้ว"
        if a == "confirm":
            kind = b.get("kind")
            if kind not in ("units", "facts"): raise ValueError("ไม่รู้จักรายการ")
            p = BIZ / f"{kind}.json"; items = load(p, []); n = who(b)
            x = next((i for i in items if i["id"] == b.get("id")), None)
            if not x: raise ValueError("ไม่พบรายการ")
            if kind == "facts":
                t = str(b.get("text", "")).strip(); e = str(b.get("expires", "")).strip()
                if not t: raise ValueError("ข้อเท็จจริงว่าง")
                if not re.match(r"^\d{4}-\d\d-\d\d$", e) or e < today(): raise ValueError("เลือกวันหมดอายุที่ยังมาไม่ถึง")
                x["text"], x["expires"] = t, e
            else:
                if b.get("status") not in ("เปิด", "ทดลอง", "แผน", "สนับสนุน", "ปิด"): raise ValueError("สถานะไม่ถูกต้อง")
                x["status"] = b["status"]; x["data_owner"] = str(b.get("data_owner", ""))[:60]
            x["confirmed_by"], x["confirmed_at"] = n, now(); save(p, items)
            log("confirm", kind=kind, id=x["id"], by=n, value=x.get("text") or x["status"]); return "ยืนยันแล้ว"
        if a == "addfact":
            p = BIZ / "facts.json"; items = load(p, []); t = str(b.get("text", "")).strip()
            if not t: raise ValueError("พิมพ์ข้อเท็จจริงก่อน")
            k = max([int(i["id"][2:]) for i in items if re.match(r"^F-\d+$", i["id"])] or [0]) + 1
            items.append({"id": f"F-{k:03d}", "unit": str(b.get("unit", "")), "text": t, "public": True,
                          "confirmed_by": "", "confirmed_at": "", "expires": ""})
            save(p, items); return f"เพิ่ม F-{k:03d} แล้ว รอยืนยัน"
        if a == "resume":
            n = who(b); STOP.unlink(missing_ok=True); log("resume", by=n); return "เปิดให้เผยแพร่ได้อีกครั้ง"
        if a == "mode":
            if b.get("mode") not in ("test", "draft", "live"): raise ValueError("โหมดไม่ถูกต้อง")
            n = who(b); c = config(); c["mode"] = b["mode"]; save(CONFIG, c); log("mode", mode=b["mode"], by=n); return "เปลี่ยนโหมดแล้ว"
        d = get(b.get("id")); s = st.setdefault(d["id"], {})
        if a == "approve":
            n = who(b); bad, _ = check(d)
            if bad: raise ValueError("ยังไม่ผ่านการตรวจ: " + " / ".join(bad))
            if locked(s): raise ValueError("ใบโพสต์นี้ส่งแล้ว")
            s["approval"] = {"by": n, "at": now(), "hash": fingerprint(d)}; s.pop("tested", None)
            save(STATE, st); log("approve", id=d["id"], by=n, hash=s["approval"]["hash"][:16]); return "อนุมัติแล้ว"
        if a == "resolve":
            n = who(b); r = s.get("results", {}).get(b.get("channel"))
            if not r or r["state"] != "unknown": raise ValueError("รายการนี้ไม่ต้องตัดสิน")
            r["state"] = "sent" if b.get("posted") else "failed"; r["note"] = f"{n} ตรวจที่ปลายทางแล้ว"
            save(STATE, st); log("resolve", id=d["id"], channel=b["channel"], by=n, posted=bool(b.get("posted"))); return "บันทึกผลตรวจแล้ว"
        if a != "publish": raise ValueError("ไม่รู้จักคำสั่ง")
        if STOP.exists(): raise ValueError("กดหยุดฉุกเฉินอยู่")
        n = who(b); bad, _ = check(d); ap = s.get("approval"); c = config(); mode = c["mode"]
        if bad: raise ValueError("ยังไม่ผ่านการตรวจ: " + " / ".join(bad))
        if not ap or ap["hash"] != fingerprint(d): raise ValueError("ยังไม่อนุมัติ หรือเนื้อหาเปลี่ยนหลังอนุมัติ")
        if b.get("mode") != mode: raise ValueError("โหมดเปลี่ยนไปแล้ว รีเฟรชหน้าก่อน")
        if mode == "test":
            s["tested"] = now(); save(STATE, st); log("test", id=d["id"], by=n, channels=d["channels"])
            return "ทดสอบผ่าน ไม่มีอะไรถูกส่งออก"
        res = s.setdefault("results", {}); msgs = []
        for ch in d["channels"]:
            if STOP.exists(): msgs.append(f"{ch}: หยุดฉุกเฉิน ไม่ได้ส่ง"); continue
            old = res.get(ch, {}).get("state")
            if old in ("sent", "draft", "handoff"): msgs.append(f"{ch}: ส่งแล้ว ข้าม"); continue
            if old in ("sending", "unknown"): msgs.append(f"{ch}: ต้องให้คนตรวจปลายทางก่อน"); continue
            if ch == "line" and mode == "draft": msgs.append("line: ไม่มีโหมดร่าง ข้าม"); continue
            count = sum(1 for x in st.values() for r in x.get("results", {}).values()
                        if r["state"] in ("sent", "draft", "unknown", "sending") and r["at"][:10] == today())
            if ch in ("facebook", "line") and count >= int(c["max_posts_per_day"]): msgs.append(f"{ch}: ครบเพดานต่อวันแล้ว"); continue
            key = str(uuid.uuid4()); res[ch] = {"state": "sending", "at": now(), "by": n, "note": "", "key": key}
            save(STATE, st)  # บันทึกก่อนส่ง เพื่อไม่ส่งซ้ำหากเครื่องดับ
            try:
                if ch == "facebook": note, state = send_facebook(d, mode), "sent" if mode == "live" else "draft"
                elif ch == "line": note, state = send_line(d, key), "sent"
                else: note, state = send_handoff(d, ch), "handoff"
            except Definite as e: note, state = str(e), "failed"
            except Unclear as e: note, state = str(e) + " — ตรวจที่ปลายทางก่อนส่งใหม่", "unknown"
            except Exception as e: note, state = "ข้อผิดพลาดในเครื่อง: " + type(e).__name__, "unknown"
            res[ch].update(state=state, note=note, at=now()); save(STATE, st)
            log("publish", id=d["id"], channel=ch, mode=mode, state=state, note=note, by=n, approved_by=ap["by"])
            msgs.append(f"{ch}: {state} {note}")
        return " | ".join(msgs)


def recover():
    st = load(STATE, {}) or {}; hit = False
    for s in st.values():
        for r in s.get("results", {}).values():
            if r["state"] == "sending": r.update(state="unknown", note="โปรแกรมหยุดระหว่างส่ง ตรวจที่ปลายทางก่อน"); hit = True
    if hit: save(STATE, st)


def make_server(port=0):
    token = secrets.token_urlsafe(24)

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def ok_host(self): return self.headers.get("Host", "") == f"127.0.0.1:{self.server.server_address[1]}"

        def out(self, code, body, ct="application/json; charset=utf-8"):
            if not isinstance(body, bytes): body = json.dumps(body, ensure_ascii=False).encode()
            self.send_response(code)
            for k, v in (("Content-Type", ct), ("Content-Length", str(len(body))), ("Cache-Control", "no-store"),
                         ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), ("X-Content-Type-Options", "nosniff")):
                self.send_header(k, v)
            self.end_headers(); self.wfile.write(body)

        def do_GET(self):
            u = urllib.parse.urlsplit(self.path); q = urllib.parse.parse_qs(u.query)
            t = self.headers.get("X-Token") or q.get("t", [""])[0]
            if not self.ok_host() or not secrets.compare_digest(t.encode(), token.encode()): return self.out(403, {"error": "ไม่มีสิทธิ์"})
            if u.path == "/": return self.out(200, (HERE / "ui.html").read_bytes(), "text/html; charset=utf-8")
            if u.path == "/api": return self.out(200, overview())
            if u.path == "/media":
                p = media_path(q.get("n", [""])[0])
                if p and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".mp4"): return self.out(200, p.read_bytes(), mimetypes.guess_type(p.name)[0])
            self.out(404, {"error": "ไม่พบ"})

        def do_POST(self):
            if not self.ok_host() or not secrets.compare_digest(self.headers.get("X-Token", "").encode(), token.encode()): return self.out(403, {"error": "ไม่มีสิทธิ์"})
            try:
                n = int(self.headers.get("Content-Length", 0))
                if n > 200_000: raise ValueError("ข้อมูลใหญ่เกินไป")
                b = json.loads(self.rfile.read(n)); self.out(200, {"message": act(b.get("action"), b)})
            except (ValueError, KeyError, TypeError, AttributeError) as e: self.out(400, {"error": str(e)})

    return http.server.ThreadingHTTPServer(("127.0.0.1", port), H), token


def main():
    for p in (DRAFTS, MEDIA, HANDOFF, REC): p.mkdir(exist_ok=True)
    recover(); srv, tok = make_server()
    url = f"http://127.0.0.1:{srv.server_address[1]}/?t={tok}"
    print("\n  Mekong Social Gate\n  " + url + "\n\n  Close this window to stop.\n", flush=True)
    if "--no-browser" not in sys.argv: webbrowser.open(url)
    try: srv.serve_forever()
    except KeyboardInterrupt: pass


if __name__ == "__main__": main()
