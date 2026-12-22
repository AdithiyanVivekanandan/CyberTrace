#!/usr/bin/env python3
"""Cross-checks Python and PostgreSQL on text handling, then evaluates pg_trgm thresholds on synthetic identifiers.
Usage: python3 -I unicode_trgm.py <psql command prefix...>   (prints PASS/FAIL lines and a threshold table)"""
import hashlib, json, random, subprocess, sys, unicodedata

PSQL = sys.argv[1:]

def q(sql):
    return subprocess.run(PSQL + ["-At", "-v", "ON_ERROR_STOP=1", "-c", sql], check=True, capture_output=True, text=True).stdout.strip()

def lit(s):
    return "'" + s.replace("'", "''") + "'"

fails = 0
def check(label, cond):
    global fails
    print(("PASS | " if cond else "FAIL | ") + label)
    fails += 0 if cond else 1

# --- U: code-point offsets, digests, normalisation --------------------------------------------
samples = [
    ("U01 Tamil message", "பணம் அனுப்புங்கள்: scam@okbank உடனே", "scam@okbank"),
    ("U02 mixed Tamil/English", "Sir, இந்த link-ஐ click பண்ணுங்க https://quick-earn.example/task", "https://quick-earn.example/task"),
    ("U03 emoji incl. ZWJ family + skin tone", "👨‍👩‍👧 Join now 👍🏽 pay 9876543210", "9876543210"),
    ("U04 forwarded block", "Forwarded message:\n> UPI: earn.daily@ybl\n> 🙏", "earn.daily@ybl"),
]
for label, text, needle in samples:
    start = text.index(needle); end = start + len(needle)
    row = q(f"SELECT strpos({lit(text)}, {lit(needle)}) - 1, char_length({lit(text)}), substr({lit(text)}, {start+1}, {end-start}), "
            f"encode(sha256(convert_to({lit(text)}, 'UTF8')), 'hex')").split("|")
    ok = (int(row[0]) == start and int(row[1]) == len(text) and row[2] == needle
          and row[3] == hashlib.sha256(text.encode("utf-8")).hexdigest())
    check(f"{label}: code-point offsets [{start},{end}) and SHA-256 agree (Python == PostgreSQL)", ok)
# JS/UTF-16 caveat measured, not assumed
t = samples[2][1]
utf16_start = len(t[: t.index("9876543210")].encode("utf-16-le")) // 2
check(f"U05 UTF-16 offset differs from code-point offset for emoji text ({utf16_start} vs {t.index('9876543210')}): frontend must convert", utf16_start != t.index("9876543210"))
decomposed = unicodedata.normalize("NFD", "கொ")   # Tamil vowel sign composition
pg_nfc = q(f"SELECT normalize({lit(decomposed)}, NFC)")
check("U06 NFC normalisation agrees for Tamil (Python unicodedata == PostgreSQL normalize)", pg_nfc == unicodedata.normalize("NFC", decomposed))

# --- T: trigram thresholds on synthetic identifiers ---------------------------------------------
random.seed(7)
names = ["ravi.kumar", "priya88", "earn.daily", "quicktask", "selvam.k", "meena2024", "tradepro", "jobs.hr", "lakshmi.r", "fastloan"]
banks = ["okaxis", "ybl", "okhdfcbank", "oksbi", "paytm"]
def typo(s):
    i = random.randrange(len(s)); c = random.choice("abcdefghijklmnopqrstuvwxyz0123456789")
    return random.choice([s[:i] + c + s[i+1:], s[:i] + c + s[i:], s[:i] + s[i+1:]])
pairs = []
for n in names:
    for b in banks[:3]:
        base = f"{n}@{b}"
        pairs.append((base, typo(n) + "@" + b, 1))            # same handle, one edit: should match weakly
        pairs.append((base, n + "@" + random.choice([x for x in banks if x != b]), 0))   # same name, other bank: different account
        other = random.choice([x for x in names if x != n])
        pairs.append((base, f"{other}@{b}", 0))                  # other name, same bank
values = ",".join(f"({lit(a)},{lit(b)},{y})" for a, b, y in pairs)
rows = q(f"SELECT similarity(a,b), y FROM (VALUES {values}) v(a,b,y)").splitlines()
scored = [(float(r.split('|')[0]), int(r.split('|')[1])) for r in rows]
print("threshold | true matches found | false matches | precision | recall")
best = None
for th in (0.4, 0.5, 0.6, 0.7):
    tp = sum(1 for s, y in scored if s >= th and y == 1); fp = sum(1 for s, y in scored if s >= th and y == 0)
    pos = sum(y for _, y in scored)
    prec = tp / (tp + fp) if tp + fp else 1.0; rec = tp / pos
    print(f"{th:.1f} | {tp}/{pos} | {fp} | {prec:.2f} | {rec:.2f}")
    if th == 0.6: best = (prec, rec)
check("T01 threshold table computed on %d synthetic pairs (weak matches are review hints, never identity)" % len(pairs), len(scored) == len(pairs))
sys.exit(1 if fails else 0)
