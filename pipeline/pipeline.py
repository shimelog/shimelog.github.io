#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""推しの締切 自動更新パイプライン（EBiDAN 10グループの公式サイト＋公式通販 MAILIVIS のメンバー・ユニット別ショップ）

  python3 pipeline.py check PAGE.html WORK   新着・変更のあった告知を WORK/new/*.txt に保存し、一覧を表示
  python3 pipeline.py merge PAGE.html WORK   WORK/extracted.json を告知本文と照合し、PAGE.html を更新

状態（既読の告知とそのハッシュ、掲載中の予定）はすべて PAGE.html の DATA に入っている。
読み取り（告知本文 → 予定の構造化）はこのスクリプトでは行わない。check と merge の間で別途行う。
"""
import sys, os, re, json, html, time, hashlib, unicodedata, urllib.request, urllib.error, urllib.parse
from datetime import datetime, timedelta, timezone

UA = "Mozilla/5.0 (compatible; oshi-schedule-prototype)"
GROUPS = {"超特急": ["カイ", "リョウガ", "タクヤ", "ユーキ", "タカシ", "シューヤ", "マサヒロ", "アロハ", "ハル"],
          "M!LK": ["佐野勇斗", "塩﨑太智", "曽野舜太", "山中柔太朗", "吉田仁人"],
          "SUPER★DRAGON": ["志村玲於", "古川毅", "ジャン海渡", "飯島颯", "伊藤壮吾", "田中洸希", "池田彪馬", "松村和哉", "柴崎楽"],
          "ONE N' ONLY": ["TETTA", "REI", "EIKU", "HAYATO", "NAOYA"],
          "原因は自分にある。": ["大倉空人", "小泉光咲", "桜木雅哉", "長野凌大", "武藤潤", "杢代和人", "吉澤要人"],
          "Lienel": ["芳賀柊斗", "近藤駿太", "高岡ミロ", "森田璃空", "武田創世", "高桑真之"],
          "Sakurashimeji": ["田中雅功", "髙田彪我"],
          "BUDDiiS": ["FUMINORI", "KEVIN", "MORRIE", "SEIYA", "SHOW", "TAKUYA", "FUMIYA", "SHOOT"],
          "ICEx": ["志賀李玖", "山本龍人", "八神遼介", "阿久根温世", "中村旺太郎", "筒井俊旭", "竹野世梛", "千田波空斗"],
          "iiONDO": ["畑駿平", "堀蒼寿", "三村航輝", "宮本琉成", "守本勝倶", "大野遥斗", "三戸琳仁", "髙橋夢人"]}
# 告知で本名など別の表記が使われるメンバー（照合では、どちらかの表記が本文にあればよい）
ALIASES = {"超特急": {"カイ": ["小笠原海"]}, "BUDDiiS": {"FUMINORI": ["小川史記"], "MORRIE": ["森英寿"], "SEIYA": ["岡本聖哉"], "SHOW": ["西田祥"], "TAKUYA": ["大槻拓也"], "FUMIYA": ["高尾楓弥"], "SHOOT": ["森愁斗"]}}
KINDS = {"チケット": ["受付開始", "申込締切", "当落発表", "入金締切", "一般発売", "リセール締切", "配席発表"],
         "リリース・グッズ": ["発売日", "配信開始", "受付開始", "販売開始", "予約締切", "販売締切", "特典締切", "応募締切"],
         "応募・企画": ["応募締切", "当選発表"]}
NG_NOTE = "告知本文と照合できませんでした。公式の告知で確認してください"
KEEP_PAST_DAYS = 7          # 過ぎた予定を残す日数
RECHECK_DAYS = 30           # 既読の告知を再取得して変更を確認する期間（掲載日から）
END_MARKS = ("BACK", "関連記事", "Tweet", "シェア", "一覧ページに戻る")


def now_jst():
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=9)


BROWSER_UA = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1"


class SiteDown(Exception):
    """サイトがメンテナンス画面などを返した（本文が読めない）。読めた扱いにせず、次回の巡回でまた読む"""


def check_down(final_url, body):
    # HMV はこの巡回の環境からだとメンテナンス画面（img.hmv.co.jp/sorry/…）に飛ばされることがある。
    # その画面を本文として読むと「告知が書き換わった」と見なされ、載っている予定が消えるので、取得失敗として扱う
    if re.search(r"/sorry/|/maintenance", final_url or "", re.I) or re.search(r"<title>\s*Maintenance Notice", body[:3000], re.I):
        raise SiteDown(f"メンテナンス画面が返ってきました: {final_url}")


def get(url):
    # 公式サイトによってはブラウザ以外のアクセスを403で断ることがあるので、失敗したら少し待ってブラウザと同じ名乗りでもう一度取りにいく
    last = None
    for ua, wait in ((UA, 0), (BROWSER_UA, 3), (BROWSER_UA, 10)):
        time.sleep(wait)
        try:
            req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept-Language": "ja"})
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read()
                cs = r.headers.get_content_charset()
                final = r.geturl()
            if not cs:                                    # EUC-JP や Shift_JIS のページ（楽天ブックスなど）は meta から文字コードを読む
                m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:3000])
                cs = m.group(1).decode() if m else "utf-8"
            try:
                body = raw.decode(cs, "replace")
            except LookupError:
                body = raw.decode("utf-8", "replace")
            time.sleep(1.0)  # サイトに負荷をかけないよう1秒あける
            check_down(final, body)
            return body
        except SiteDown:
            raise
        except Exception as ex:
            last = ex
    raise last


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s))).strip()


def main_lines(h):
    b = re.sub(r"<(script|style).*?</\1>", "", h, flags=re.S)
    m = re.search(r"<main.*?</main>", b, re.S)
    b = m.group(0) if m else b
    b = re.sub(r"<br\s*/?>|</p>|</div>|</li>|</h\d>|</tr>|</dd>|</dt>", "\n", b)
    t = html.unescape(re.sub(r"<[^>]+>", "", b)).replace("\xa0", " ")
    lines = [re.sub(r"[ \t　]+", " ", l).strip() for l in t.split("\n")]
    lines = [l for l in lines if l]
    for i, l in enumerate(lines):          # ページ末尾の「関連記事」などは本文に含めない
        # 共有ボタンが本文より前にあるサイトもあるので、本文らしい行がいくつか出てからの印だけを終わりとみなす
        if l in END_MARKS and i > 5 and sum(len(x) >= 20 for x in lines[:i]) >= 3:
            return lines[:i]
    return lines


# ---------- 一覧の巡回 ----------
def list_bullettrain():
    base, out = "https://bullettrain.jp", {}
    for path in ("/news/23/", "/news/23/?page=2", "/news/list/23/24"):
        b = re.sub(r"<(script|style).*?</\1>", "", get(base + path), flags=re.S)
        for href, body in re.findall(r'<li[^>]*>\s*<a href="(/news/detail/\d+)">(.*?)</a>\s*</li>', b, re.S):
            cat = re.search(r'class="category">(.*?)<', body, re.S)
            date = re.search(r'class="date">\s*(\d{4})/(\d\d)/(\d\d)', body)
            tit = re.search(r'<div class="tit">(.*?)</div>\s*(?:<p class="date"|</div>|$)', body, re.S)
            span = re.search(r'<div class="tit">.*?<span>(.*?)</span>', body, re.S)
            tags = [clean(t) for t in re.findall(r'class="tag[^"]*">(.*?)<', body)]
            title = clean(span.group(1)) if span else clean(re.sub(r'<div class="tag-wrap">.*?</div>', "", tit.group(1), flags=re.S)) if tit else ""
            e = out.setdefault(base + href, {"group": "超特急", "title": title, "cats": [], "pub": "", "site_tags": tags})
            e["cats"].append(clean(cat.group(1)) if cat else ("TICKET" if "list/23/24" in path else ""))
            if date: e["pub"] = "-".join(date.groups())
    return out


def list_milk():
    base, out = "https://sd-milk.com", {}
    for path in ("/contents/news", "/contents/news?page=2", "/contents/news/ticket"):
        h = get(base + path)
        for href, body in re.findall(r'<a href="(/contents/\d+)"[^>]*class="c_contents-list-anchor">(.*?)</a>', h, re.S):
            t = re.search(r"<h2[^>]*>(.*?)</h2>", body, re.S)
            d = re.search(r'datetime="(\d{4}-\d\d-\d\d)', body)
            e = out.setdefault(base + href, {"group": "M!LK", "title": clean(t.group(1)) if t else "", "cats": [], "pub": d.group(1) if d else "", "site_tags": []})
            e["cats"] += [clean(x) for x in re.findall(r'class="tag">(.*?)<', body)]
    return out


def list_links(base, paths, group, link_re):
    """お知らせ一覧から、告知ページへのリンク・掲載日・タイトルを拾う（サイトごとに作りが違うので、リンクの形だけ指定する）"""
    out = {}
    for path in paths:
        h = re.sub(r"<(script|style).*?</\1>", "", get(base + path), flags=re.S)
        for href, body in re.findall(r'<a href="(' + link_re + r')(?:\?[^"]*)?"[^>]*>(.*?)</a>', h, re.S):
            d = re.search(r"(20\d\d)[./-](\d\d)[./-](\d\d)", body)
            t = re.search(r"<h[23][^>]*>(.*?)</h[23]>", body, re.S)
            title = clean(t.group(1)) if t else clean(re.sub(r"20\d\d[./-]\d\d[./-]\d\d|posted|NEW", " ", clean(body)))
            title = re.sub(r"\s*NEW$", "", title)
            if not title:
                continue
            cats = [clean(x) for x in re.findall(r'class="(?:[^"]*(?:label-category|list-tag)[^"]*|tag)">(.*?)<', body)]
            e = out.setdefault(base + href, {"group": group, "title": title, "cats": [], "pub": "-".join(d.groups()) if d else "", "site_tags": []})
            e["cats"] += cats
    return out


def list_lienel():
    return list_links("https://lienel.jp", ("/contents/news", "/contents/news/page/2", "/contents/news/ticket"), "Lienel", r"/contents/\d+")


def list_onenonly():
    return list_links("https://one-n-only.jp", ("/contents/news", "/contents/news/page/2", "/contents/news/ticket"), "ONE N' ONLY", r"/contents/\d+")


def list_genjibu():
    return list_links("https://genjibu.jp", ("/news/1/", "/news/1/?page=2", "/news/11/"), "原因は自分にある。", r"/news/detail/\d+")


def list_buddiis():
    return list_links("https://buddiis.com", ("/contents/news", "/contents/news/page/2", "/contents/news/ticket"), "BUDDiiS", r"/contents/\d+")


def list_icex():
    return list_links("https://icex.jp", ("/contents/news", "/contents/news/page/2", "/contents/news/ticket"), "ICEx", r"/contents/\d+")


def list_sakurashimeji():
    return list_links("https://sakurashimeji.com", ("/news/1/", "/news/1/?page=2"), "Sakurashimeji", r"/news/detail/\d+")


def list_iiondo():
    """iiONDO は一覧にカテゴリとメンバーのタグが付いている（超特急と同じ作り）"""
    base, out = "https://iiondo.com", {}
    for path in ("/news/1/", "/news/1/?page=2", "/news/list/1/4/"):
        b = re.sub(r"<(script|style).*?</\1>", "", get(base + path), flags=re.S)
        for href, body in re.findall(r'<a href="(/news/detail/\d+)">(.*?)</a>', b, re.S):
            cat = re.search(r'class="category">(.*?)<', body, re.S)
            date = re.search(r'class="date">\s*(\d{4})\.(\d\d)\.(\d\d)', body)
            tit = re.search(r'class="tit">(.*?)</p>', body, re.S)
            tags = [clean(t) for t in re.findall(r'class="tag[^"]*">(.*?)<', body)]
            e = out.setdefault(base + href, {"group": "iiONDO", "title": clean(tit.group(1)) if tit else "", "cats": [], "pub": "", "site_tags": []})
            e["cats"] += ([clean(cat.group(1))] if cat else []) + [t for t in tags if t not in GROUPS["iiONDO"] and t != "iiONDO"]
            e["site_tags"] = sorted(set(e["site_tags"]) | {t for t in tags if t in GROUPS["iiONDO"]})
            if date: e["pub"] = "-".join(date.groups())
    return out


def list_superdragon():
    """SUPER★DRAGON は WordPress のフィード（RSS）から拾う。掲載日時は UTC なので日本時間に直す"""
    out = {}
    s = get("https://super-dragon.jp/news/feed/")
    for it in re.findall(r"<item>(.*?)</item>", s, re.S)[:30]:
        link = re.search(r"<link>(.*?)</link>", it)
        t = re.search(r"<title>(.*?)</title>", it, re.S)
        d = re.search(r"<pubDate>(.*?)</pubDate>", it)
        if not link or not t:
            continue
        pub = ""
        if d:
            try:
                pub = (datetime.strptime(d.group(1).strip()[:25], "%a, %d %b %Y %H:%M:%S") + timedelta(hours=9)).strftime("%Y-%m-%d")
            except ValueError:
                pass
        out[link.group(1).strip()] = {"group": "SUPER★DRAGON", "title": clean(re.sub(r"<!\[CDATA\[|\]\]>", "", t.group(1))), "cats": [], "pub": pub, "site_tags": []}
    return out


# MAILIVIS（スターダスト公式通販）のショップのうち、超特急・M!LK に関係するもの（ほかのグループは list_mailivis の後半で全体のお知らせから拾う）。メンバー個人やユニットのショップは members を付ける
MAILIVIS_SHOPS = {
    "3-chahan": ("超特急", ["シューヤ", "マサヒロ"]),
    "3-takamatsu-aloha": ("超特急", ["アロハ"]),
    "6-matsuo-takashi": ("超特急", ["タカシ"]),
    "1-kusakawa-takuya": ("超特急", ["タクヤ"]),
    "5-hideout404": ("超特急", ["リョウガ", "ユーキ"]),
    "6-milk": ("M!LK", []),
    "2-sano-hayato": ("M!LK", ["佐野勇斗"]),
    "2-sono-shunta": ("M!LK", ["曽野舜太"]),
    "7-yamanaka-jyutaro": ("M!LK", ["山中柔太朗"]),
}


PARTIAL_ERRORS = []


def list_mailivis():
    """各ショップのトピック（販売のお知らせ）一覧。掲載から RECHECK_DAYS 日を過ぎたものは対象にしない"""
    base, out = "https://mailivis.jp", {}
    oldest = (now_jst() - timedelta(days=RECHECK_DAYS)).strftime("%Y-%m-%d")
    for code, (group, members) in MAILIVIS_SHOPS.items():
        try:
            h = get(f"{base}/shop/topic/topicdetaillist.aspx?genre={code}")
        except urllib.error.HTTPError as ex:
            if ex.code != 404:                 # トピックが1件もないショップは 404 を返す
                PARTIAL_ERRORS.append(f"MAILIVIS {code}: {ex}")
            continue
        except Exception as ex:
            PARTIAL_ERRORS.append(f"MAILIVIS {code}: {ex}")
            continue
        m = re.search(r"<main.*?</main>", h, re.S)
        for href, body in re.findall(r'<a href="(/shop/t/t\d+/)">(.*?)</a>', m.group(0) if m else h, re.S):
            t = re.search(r'block-top-topic--heading">(.*?)</p>', body, re.S)
            d = re.search(r'txt-date">\s*(\d{4})\.(\d\d)\.(\d\d)', body)
            pub = "-".join(d.groups()) if d else ""
            if pub and pub < oldest:
                continue
            e = out.setdefault(base + href, {"group": group, "title": clean(t.group(1)) if t else "", "cats": ["MAILIVIS"], "pub": pub, "site_tags": []})
            e["site_tags"] = sorted(set(e["site_tags"]) | set(members))
    # 上のショップ一覧にないメンバー（ほかの8グループのソロ・ユニットなど）は、MAILIVIS 全体のお知らせ一覧から名前で拾う
    try:
        h = get(f"{base}/shop/topic/topicdetaillist.aspx?category=0")
    except Exception as ex:
        PARTIAL_ERRORS.append(f"MAILIVIS 全体のお知らせ: {ex}")
        return out
    for href, body in re.findall(r'<a href="(/shop/t/t\d+/)">(.*?)</a>', h, re.S):
        g = re.search(r'txt-genre">(.*?)</p>', body, re.S)
        t = re.search(r'block-top-topic--heading">(.*?)</p>', body, re.S)
        d = re.search(r'txt-date">\s*(\d{4})\.(\d\d)\.(\d\d)', body)
        pub = "-".join(d.groups()) if d else ""
        if pub and pub < oldest:
            continue
        hit = mailivis_match(clean(g.group(1)) if g else "", clean(t.group(1)) if t else "")
        if not hit:
            continue
        group, members = hit
        e = out.setdefault(base + href, {"group": group, "title": clean(t.group(1)) if t else "", "cats": ["MAILIVIS"], "pub": pub, "site_tags": []})
        e["site_tags"] = sorted(set(e["site_tags"]) | set(members))
    return out


# MAILIVIS のお知らせを EBiDAN 10グループに振り分ける。ショップ名（txt-genre）が名前と一致するか、見出しにグループ名か漢字のフルネームがあるもの
MAILIVIS_EXTRA = {"ハイドアウト404": ("超特急", ["リョウガ", "ユーキ"]), "チャーはん": ("超特急", ["シューヤ", "マサヒロ"]), "超チャーはん": ("超特急", ["シューヤ", "マサヒロ"]),
                  "スパドラ": ("SUPER★DRAGON", []), "ゲンジブ": ("原因は自分にある。", []), "原因は自分にある": ("原因は自分にある。", [])}


def mailivis_match(genre, heading):
    n = lambda x: unicodedata.normalize("NFKC", x).strip()
    genre, heading = n(genre), n(heading)
    names = {}
    for g, ms in GROUPS.items():
        names[n(g)] = (g, [])
        for m in ms:
            names[n(m)] = (g, [m])
            for a in ALIASES.get(g, {}).get(m, []):
                names[n(a)] = (g, [m])
    for k, v in MAILIVIS_EXTRA.items():
        names[n(k)] = v
    if genre in names:
        return names[genre]
    for k, v in names.items():
        # カタカナや英字だけの短い名前（カイ・SHOW など）は別の言葉に紛れるので、見出しでは使わない
        long_name = len(k) >= 3 and not re.fullmatch(r"[ァ-ヶー]+|[A-Za-z ]+", k)
        if (not v[1] or long_name) and k in heading:
            return v
    return None


# ---------- e+（イープラス）: グループ公式に出ない、メンバー個人の舞台などのチケット受付 ----------
EPLUS_REVIEW_UNTIL = "2026-12-16"   # この日までは e+ から拾った予定を全部「確認待ち」にする（新しい情報源なので持ち主が目で確かめる）
EPLUS_STATUS_DONE = {"1", "5"}      # 1=予定枚数終了 5=受付終了


def eplus_search(kw):
    h = get("https://eplus.jp/sf/search?keyword=" + urllib.parse.quote(kw))
    for js in re.findall(r"<script[^>]*>(.*?)</script>", h, re.S):
        if '"record_list"' in js:
            return json.loads(js.strip())["data"]["record_list"]
    return []


def list_eplus():
    """グループ名とメンバー名（漢字の名前・本名）で e+ を検索し、受付中・受付前の受付を、公演ごとに1つの「告知」にまとめる"""
    now = now_jst().strftime("%Y%m%d%H%M%S")
    who = {}   # 出演者欄に出てくる書き方 → (グループ, メンバー or None)
    for g, ms in GROUPS.items():
        who[f"({g})"] = (g, None)
        for m in ms:
            for n in [m] + ALIASES.get(g, {}).get(m, []):
                if not re.fullmatch(r"[ァ-ヶー]+|[A-Za-z ]+", n):    # カタカナ・英字だけの短い名前は別人と紛れるので使わない
                    who[n] = (g, m)
    words = list(GROUPS) + sorted({n for n, (g, m) in who.items() if m})
    out = {}
    for kw in words:
        try:
            recs = eplus_search(kw)
        except Exception as ex:
            PARTIAL_ERRORS.append(f"e+ 検索「{kw}」: {ex}"); continue
        for x in recs:
            title = clean(((x.get("kanren_kogyo_sub") or {}).get("kogyo_name_1") or "").replace("\xa0", " "))
            code = (x.get("kanren_kogyo_sub") or {}).get("kogyo_code", "") + (x.get("kanren_kogyo_sub") or {}).get("kogyo_sub_code", "")
            if not title or not code:
                continue
            venue = clean((x.get("kanren_venue") or {}).get("venue_name") or "")
            for u in x.get("kanren_uketsuke_koen_list") or []:
                cast = html.unescape(u.get("shutsuensha") or "")
                hits = {(g, m) for n, (g, m) in who.items() if n in cast}
                if not hits or u.get("uketsuke_status") in EPLUS_STATUS_DONE or (u.get("uketsuke_end_datetime") or "") < now:
                    continue
                how = (u.get("hambai_hoho_label") or "").strip()
                if "当日" in how:          # 公演前日まで毎日変わる当日引換券は載せない
                    continue
                method = "抽選" if how in ("プレオーダー", "抽選") else "先着" if "先着" in how else how
                for g in {g for g, m in hits}:
                    url = f"https://eplus.jp/sf/detail/{code}#{CAL[g][0]}"
                    e = out.setdefault(url, {"group": g, "title": title, "cats": ["e+"], "pub": "", "site_tags": [], "body": {}, "cast": cast})
                    e["site_tags"] = sorted(set(e["site_tags"]) | {m for gg, m in hits if gg == g and m})
                    f = lambda t: f"{t[0:4]}年{int(t[4:6])}月{int(t[6:8])}日 {t[8:10]}:{t[10:12]}"
                    line = f"{html.unescape(u.get('uketsuke_name_pc') or '')}（{method}）受付期間：{f(u['uketsuke_start_datetime'])}〜{f(u['uketsuke_end_datetime'])}"
                    e["body"].setdefault(line, set()).add(f"{x.get('koenbi_term', '')[:4]}年{int(x.get('koenbi_term', '00000101')[4:6])}月{int(x.get('koenbi_term', '00000101')[6:8])}日 {venue}")
    for e in out.values():
        lines = [f"e+（イープラス）のチケット受付情報", f"公演名：{e['title']}", "出演：" + re.sub(r"\s+", " ", e.pop("cast"))[:400]]
        for line, days in sorted(e["body"].items()):
            lines += [line, "対象公演：" + "、".join(sorted(days))]
        e["body"] = lines
    return out


def skip(e):
    """締切や発売日が載る見込みのない告知は読まない"""
    cats = set(c for c in e["cats"] if c)
    if e["group"] == "M!LK" and "sd-milk.com" in e.get("url", ""):
        return bool(cats) and cats <= {"MEDIA"}
    if cats and cats <= {"MEDIA", "RADIO", "TV", "MAGAZINE", "MOVIE", "BIRTHDAY"}:
        return True
    return bool(re.search(r"MOVIE更新|WALLPAPER|BLOG更新|ブログ更新|発送完了|発送について|会員証|メンテナンス|放送決定|掲載決定|オンエア", e["title"]))


# ---------- ページ内の DATA ----------
DATA_RE = re.compile(r"const DATA = (.*?);\nconst WD", re.S)


PAGE_MARK = '<meta name="shimelog-page" content="1">'


def unwrap(h):
    if PAGE_MARK in h and h.lstrip().lower().startswith("<!doctype html>"):
        return h                                   # GitHub Pages 版：完全なHTML文書のまま扱う
    """Artifact から取得し直したページは公開時の枠（<!doctype html>…<body> と </body></html>）で包まれている。
    そのまま再公開すると枠が二重になるので、元のソース（<title> で始まる）だけを取り出す"""
    if h.lstrip().startswith("<title>"):
        return h.strip() + "\n"
    m = re.match(r"\s*<!doctype html><html><head>.*?</head><body>\n?", h, re.S | re.I)
    e = re.search(r"\n?</body></html>\s*$", h, re.I)
    if not m or not e or not h[m.end():].lstrip().startswith("<title>"):
        sys.exit("ページの枠の形式が想定と違います。二重に包んでしまうおそれがあるので中止します。公開はしないでください。")
    return h[m.end():e.start()].strip() + "\n"


def load_page(path):
    h = unwrap(open(path, encoding="utf-8").read())
    m = DATA_RE.search(h)
    if not m:
        sys.exit("PAGE.html に DATA が見つかりません。ページの構造が変わっています。中止します。")
    return h, json.loads(m.group(1).replace("<\\/", "</"))


def save_page(path, h, data):
    m = DATA_RE.search(h)
    js = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    out = h[:m.start(1)] + js + h[m.end(1):]
    if PAGE_MARK in h:
        if not out.lower().startswith("<!doctype html>") or "</html>" not in out:
            sys.exit("出力するページの形式が不正です。中止します。公開はしないでください。")
    elif not out.startswith("<title>") or "<!doctype" in out.lower() or "</body>" in out.lower():
        sys.exit("出力するページの形式が不正です。中止します。公開はしないでください。")
    open(path, "w", encoding="utf-8").write(out)


SLUG = {"bullettrain.jp": "bt", "sd-milk.com": "mk", "mailivis.jp": "mv", "super-dragon.jp": "sd", "one-n-only.jp": "oo", "genjibu.jp": "gj", "lienel.jp": "ln",
        "sakurashimeji.com": "ss", "buddiis.com": "bd", "icex.jp": "ic", "iiondo.com": "io"}


def slug(url):
    pre = next((v for k, v in SLUG.items() if k in url), "xx")
    return pre + "-" + url.rstrip("/").split("/")[-1]


def body_hash(lines):
    return hashlib.sha1("\n".join(lines).encode("utf-8")).hexdigest()[:16]



# ---------- 本文中のリンク先 ----------
# 公式の告知本文には「詳細はこちら」として特設ページ・LP・通販・チケットサイトへのリンクだけがあり、
# 締切や当落の日程はリンク先にしか書かれていないことがある。新着・更新の告知と、締切がまだ先の告知は、
# 本文中のリンク先も読んで本文の後ろにつなげる（関係のない内容は読み取りの段階で捨てる）。
LINK_SKIP = re.compile(r"//(?:[^/]*\.)?(?:x\.com|twitter\.com|instagram\.com|youtube\.com|youtu\.be|tiktok\.com|facebook\.com|line\.me|lin\.ee|"
                       r"apps\.apple\.com|play\.google\.com|spotify\.com|music\.apple\.com|music\.amazon\.|linkco\.re|lnk\.to|google\.[a-z.]+/maps|goo\.gl|maps\.app|"
                       r"threads\.net|weibo\.c(?:om|n)|bilibili\.com|ameblo\.jp|note\.com)(?:/|$)|//(?:support|faq|help|books\.faq)\.", re.I)
LINK_FILE_SKIP = re.compile(r"\.(?:pdf|jpe?g|png|gif|webp|svg|zip|mp4|mp3)(?:[?#]|$)", re.I)
LINK_NAV_SKIP = re.compile(r"/(?:privacy|policy|terms|kiyaku|contact|contacthmv|inquiry|faq|help|login|logout|signin|signup|join|entry/member|mypage|cart|sitemap|company|recruit)(?:[/.?]|$)", re.I)
MAX_LINKS = 8          # 1つの告知から読むリンク先の数
MAX_SUB_LINKS = 3      # リンク先（公式サイト以外）の同じフォルダ内でさらに読むページの数
MAX_LINK_FETCH = 160   # 1回の巡回でリンク先を取得する上限（巡回時間を延ばしすぎないため）
LINK_RESERVE = 90      # 新着・更新の告知のために残しておく取得数（締切が先の告知の読み直しはこの手前で止める）
LINK_STATE = {"fetched": 0, "cache": {}}
LINK_SEARCH_SKIP = re.compile(r"/search(?:[/?]|$)|[?&](?:performer|keyword|kw|q)=", re.I)   # 検索結果のページ（出演者検索など）は読まない
# チケット販売サイトの「公演ごとのページ」。受付期間はここにしか書かれていないことが多いので、最優先で読む
TICKET_DETAIL = re.compile(r"livepocket\.jp/e/|t\.pia\.jp/pia/(?:event|ticketInformation)|l-tike\.com/(?:order|concert|st1)|eplus\.jp/sf/detail|tixplus\.jp/feature/|teket\.jp/\d+/\d+|ticket\.rakuten\.co\.jp/", re.I)
TICKET_HOST = re.compile(r"(?:^|\.)(?:livepocket\.jp|pia\.jp|l-tike\.com|eplus\.jp|teket\.jp|ticket\.rakuten\.co\.jp)$", re.I)


def body_links(h, base):
    """本文部分（main／ヘッダー・ナビ・フッター以外）にあるリンクを、出てきた順に返す"""
    b = re.sub(r"<(script|style).*?</\1>", "", h, flags=re.S)
    m = re.search(r"<main.*?</main>", b, re.S)
    b = m.group(0) if m else b
    b = re.sub(r"<(header|nav|footer|aside)\b.*?</\1>", "", b, flags=re.S | re.I)
    bh = urllib.parse.urlparse(base).netloc
    out = []
    for attrs, href, inner in re.findall(r"<a\s([^>]*?)href=[\"']([^\"']+)[\"']([^>]*>.*?)</a>", b, re.I | re.S):
        if re.fullmatch(r"\s*(?:次へ|前へ|次の記事|前の記事|一覧|一覧へ|一覧ページに戻る|一覧に戻る|戻る|BACK|NEXT|PREV|TOP)\s*", clean(inner.split(">", 1)[-1]), re.I):
            continue                                   # 前後の記事・一覧へのボタン
        if re.search(r"class=[\"'][^\"']*(?:nav|pager|pagination|breadcrumb|share|sns|related)", attrs + inner.split(">", 1)[0], re.I):
            continue
        u = urllib.parse.urljoin(base, html.unescape(href).strip()).split("#")[0]
        if not u.startswith("http") or u.rstrip("/") == base.rstrip("/"):
            continue
        if LINK_SKIP.search(u) or LINK_FILE_SKIP.search(u) or LINK_NAV_SKIP.search(u) or LINK_SEARCH_SKIP.search(u):
            continue
        pu = urllib.parse.urlparse(u)
        if TICKET_HOST.search(bh) and pu.netloc == bh and not TICKET_DETAIL.search(u):
            continue                                   # チケットサイト内のお知らせ・特集などは読まない（公演ページだけ読む）
        if pu.netloc == bh and not re.search(r"\d", pu.path + pu.query) and not re.search(r"/(?:pages|special|feature|lp|campaign|event)s?/", pu.path, re.I):
            continue                                   # 同じサイトのトップや一覧（/news など）はナビなので読まない（特設ページは読む）
        if u not in out:
            out.append(u)
    out.sort(key=lambda u: 0 if TICKET_DETAIL.search(u) else 1)   # 受付期間が書かれた公演ページを先に読む（上限で読み残さないため）
    return out


def get_quick(url):
    """リンク先用。巡回時間を延ばさないよう、ブラウザと同じ名乗りで1回だけ短い待ち時間で取りにいく"""
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept-Language": "ja"})
        with urllib.request.urlopen(req, timeout=12) as r:
            raw = r.read(3_000_000)
            cs = r.headers.get_content_charset()
            final = r.geturl()
    finally:
        LINK_STATE["secs"] = LINK_STATE.get("secs", 0) + time.time() - t0
        time.sleep(1.0)
    if not cs:
        m = re.search(rb'charset=["\']?([A-Za-z0-9_-]+)', raw[:3000])
        cs = m.group(1).decode() if m else "utf-8"
    try:
        body = raw.decode(cs, "replace")
    except LookupError:
        body = raw.decode("utf-8", "replace")
    check_down(final, body)
    return body


def fetch_linked(u):
    if u in LINK_STATE["cache"]:
        return LINK_STATE["cache"][u]
    if LINK_STATE["fetched"] >= MAX_LINK_FETCH:
        return None
    LINK_STATE["fetched"] += 1
    try:
        h = re.sub(r"<!--.*?-->", "", get_quick(u), flags=re.S)    # コメントアウトされて画面に出ていない部分は読まない
        r = (h, main_lines(h)[:400])
    except SiteDown:
        LINK_STATE.setdefault("down", set()).add(urllib.parse.urlparse(u).netloc)
        return None                                    # リンク先がメンテナンス中なら、この告知のリンク確認は次回に回す（今の予定を消さない）
    except Exception:
        r = ("", [])
    LINK_STATE["cache"][u] = r
    return r


def linked_sections(url, h):
    """本文中のリンク先を読む。公式サイト以外のリンク先は、同じフォルダ内のページをもう1段だけ読む。
    戻り値は [(URL, 行のリスト)]。取得上限に達したら None（今回はリンク先の確認を見送る）"""
    secs, seen = [], {url}
    host = urllib.parse.urlparse(url).netloc
    for u in body_links(h, url)[:MAX_LINKS]:
        if u in seen: continue
        seen.add(u)
        r = fetch_linked(u)
        if r is None: return None
        hh, ls = r
        if not ls: continue
        secs.append((u, ls))
        pu = urllib.parse.urlparse(u)
        if pu.netloc == host: continue                 # 同じ公式サイト内のリンクは1段だけ
        folder = pu.path.rsplit("/", 1)[0] + "/"
        subs = [x for x in body_links(hh, u) if urllib.parse.urlparse(x).netloc == pu.netloc and urllib.parse.urlparse(x).path.startswith(folder)]
        for u2 in subs[:MAX_SUB_LINKS]:
            if u2 in seen: continue
            seen.add(u2)
            r2 = fetch_linked(u2)
            if r2 is None: return None
            if r2[1]: secs.append((u2, r2[1]))
    return secs


def flatten_links(secs):
    out = []
    for u, ls in secs:
        out += [f"----- リンク先: {u} -----"] + ls
    return out


# ---------- check ----------
def cmd_check(page, work):
    _, data = load_page(page)
    known = data.get("articles", {})
    os.makedirs(os.path.join(work, "new"), exist_ok=True)
    listing, errors, down = {}, [], []
    # 1つのサイトが落ちていても、ほかのサイトの更新は続ける
    sources = (("超特急公式サイト", list_bullettrain), ("M!LK公式サイト", list_milk), ("SUPER★DRAGON公式サイト", list_superdragon),
               ("ONE N' ONLY公式サイト", list_onenonly), ("原因は自分にある。公式サイト", list_genjibu), ("Lienel公式サイト", list_lienel),
               ("Sakurashimeji公式サイト", list_sakurashimeji), ("BUDDiiS公式サイト", list_buddiis), ("ICEx公式サイト", list_icex),
               ("iiONDO公式サイト", list_iiondo), ("MAILIVIS", list_mailivis), ("e+", list_eplus))
    for name, fn in sources:
        try:
            listing.update(fn())
        except Exception as ex:
            errors.append(f"{name} の一覧を取得できませんでした（今回はこのサイトを飛ばします）: {ex}")
            down.append(name)
    errors += PARTIAL_ERRORS
    if len(down) == len(sources):
        sys.exit("どのサイトの一覧も取得できませんでした。中止します。公開はしないでください。")
    today = now_jst()
    upcoming_urls = {e["url"] for e in data["events"] if e["at"] >= today.strftime("%Y-%m-%dT%H:%M")}
    # 一覧から消えた古い告知や、手で追加した特設ページ・LPでも、締切がまだ先の予定があるものは毎回読み直す
    # （あとから2次受付などが追記されることがあるため）
    NO_REFETCH = re.compile(r"instagram\.com|eplus\.jp|l-tike\.com|x\.com|twitter\.com")
    for u in sorted(upcoming_urls - set(listing)):
        if NO_REFETCH.search(u) or (known.get(u) or {}).get("hash") == "manual":
            continue
        evs = [e for e in data["events"] if e["url"] == u]
        listing[u] = {"group": evs[0]["group"], "title": evs[0]["title"], "pub": "", "cats": [],
                      "site_tags": sorted({m for e in evs for m in e.get("members") or []}), "extra": True}
    seen, todo = {}, []
    for url, e in listing.items():
        k = known.get(url)
        e["url"] = url
        if not e.get("extra") and skip(e):
            continue
        recent = not e["pub"] or e["pub"] >= (today - timedelta(days=RECHECK_DAYS)).strftime("%Y-%m-%d")
        if not k and not recent:
            continue                               # 掲載から時間のたった未読の告知（グループ追加直後など）は読まない
        if k and not recent and url not in upcoming_urls:
            seen[url] = {x: k.get(x) for x in ("hash", "lhash", "lchk")}; continue   # 古い既読の告知は再取得しない
        try:
            raw = None if e.get("body") else get(url)
            lines = e["body"] if e.get("body") else main_lines(raw)
        except Exception as ex:
            errors.append(f"{url}: {ex}"); continue
        hsh = body_hash(lines)
        today_s = today.strftime("%Y-%m-%d")
        if e.get("extra") and not k:
            seen[url] = {"hash": hsh}; continue           # 初めて記録する手追加のページは、今の内容を基準にするだけ
        changed = not k or k.get("hash") != hsh
        # リンク先は、新着・本文が変わった告知は毎回、締切がまだ先の告知は1日1回読み直す
        want_links = raw is not None and (changed or (url in upcoming_urls and k.get("lchk") != today_s
                                                       and LINK_STATE["fetched"] < MAX_LINK_FETCH - LINK_RESERVE))
        secs = linked_sections(url, raw) if want_links else None
        if secs is None:
            lh, lchk, link_lines = (k or {}).get("lhash"), (k or {}).get("lchk"), None
        else:
            link_lines = flatten_links(secs)
            lh, lchk = body_hash(link_lines), today_s
        if changed and want_links and secs is None:
            # リンク先の取得上限に達したため、リンク先なしで読み取らせると予定が欠ける。今回は見送り、次回リンク先ごと読む
            if k: seen[url] = {x: k.get(x) for x in ("hash", "lhash", "lchk")}
            why = "リンク先のサイトがメンテナンス画面を返したため" if LINK_STATE.get("down") else "リンク先の取得上限に達したため"
            errors.append(f"{url}: {why}、次回の巡回で読み取ります")
            continue
        seen[url] = {"hash": hsh, "lhash": lh, "lchk": lchk}
        # これまでリンク先を記録していなかった告知は、今回の内容を基準として記録するだけにする（総点検は別に行う）
        links_changed = bool(k) and "lhash" in k and secs is not None and k.get("lhash") != lh
        if not changed and not links_changed:
            continue
        if link_lines is None:
            link_lines = []
        tags = e["site_tags"]
        if e["group"] == "iiONDO" and not tags:              # 一覧にタグがないときは詳細ページ冒頭のタグを使う
            tags = [m for m in GROUPS["iiONDO"] if m in lines[:12]]
        if e["group"] == "超特急" and "bullettrain.jp" in url:  # 詳細ページ冒頭（掲載日より上）にサイトが付けたメンバーのタグがある
            idx = next((i for i, l in enumerate(lines[:12]) if re.fullmatch(r"20\d\d/\d\d/\d\d", l)), 0)
            tags = [m for m in GROUPS["超特急"] if m in lines[:idx]] or [m for m in GROUPS["超特急"] if m in tags]
        fn = os.path.join(work, "new", slug(url) + ".txt")
        with open(fn, "w", encoding="utf-8") as f:
            f.write(f"URL: {url}\nグループ: {e['group']}\n掲載日: {e['pub']}\nカテゴリ: {', '.join(sorted(set(c for c in e['cats'] if c)))}\n"
                    f"サイトが付けたメンバーのタグ: {', '.join(tags) or 'なし'}\n状態: {'変更あり（前回読んだ内容から更新された）' if k else '新着'}\n"
                    f"タイトル: {e['title']}\n"
                    + (f"リンク先: 本文中のリンク先 {sum(1 for l in link_lines if l.startswith('----- リンク先:'))}ページを本文の後ろにつないでいる{'（今回はリンク先だけが更新された）' if not changed else ''}\n" if link_lines else "")
                    + "----- 本文 -----\n" + "\n".join(lines + link_lines) + "\n")
        todo.append({"url": url, "file": fn, "group": e["group"], "title": e["title"], "chars": sum(map(len, lines))})
    if LINK_STATE["fetched"] >= MAX_LINK_FETCH:
        errors.append(f"リンク先の取得が上限（{MAX_LINK_FETCH}ページ）に達したため、一部の告知のリンク先は次回に回しました")
    json.dump({"seen": seen, "todo": todo, "errors": errors, "checked_at": today.strftime("%Y-%m-%dT%H:%M")},
              open(os.path.join(work, "check.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"一覧にある告知 {len(listing)}件 / 読み取りが必要 {len(todo)}件 / 取得エラー {len(errors)}件")
    print(f"（かかった時間 {int((now_jst() - today).total_seconds() // 60)}分 / リンク先の取得 {LINK_STATE['fetched']}ページ・{int(LINK_STATE.get('secs', 0))}秒）")
    for t in todo: print(f"  {t['file']}  ({t['chars']}字) {t['group']} {t['title'][:50]}")
    for er in errors: print("  取得エラー:", er)
    if not todo: print("NO_NEW")


# ---------- 照合 ----------
Z = str.maketrans("０１２３４５６７８９：／～", "0123456789:/〜")


def norm(s):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", s).translate(Z))


def dt_in_source(iso, text, need_time=True):
    """抽出した日時が本文に実在するか。月日（＋時刻）が書かれていることを確認する"""
    d = datetime.strptime(iso, "%Y-%m-%dT%H:%M")
    cands = [(d.month, d.day, d.hour, d.minute)]
    p = d - timedelta(days=1)
    cands.append((p.month, p.day, d.hour + 24, d.minute))      # 「26:00」表記
    AM = r"(?:あさ|朝|午前|AM|am)?"
    PM = r"(?:よる|夜|午後|PM|pm|夕方)"
    NODATE = r"(?:(?!\d{1,2}\s*[月/]\s*\d)[^\n]|\n){0,160}?"   # 別の日付をはさまない範囲（次の行の「受付時間 09:00〜」なども拾う）
    for mo, da, h, mi in cands:
        date = rf"(?<!\d)0?{mo}\s*[月/.]\s*0?{da}(?!\d)日?"
        if not need_time:
            if re.search(date, text): return True
            break
        times = [rf"{AM}\s*0?{h}\s*[:：時]\s*{mi:02d}"]
        if mi == 0: times.append(rf"{AM}\s*0?{h}\s*時(?!\s*\d)")
        if 13 <= h <= 23:                                     # 「よる8:00」「午後8時」
            times.append(rf"{PM}\s*0?{h - 12}\s*[:：時]\s*{mi:02d}")
            if mi == 0: times.append(rf"{PM}\s*0?{h - 12}\s*時(?!\s*\d)")
        for t in times:
            if re.search(date + r"\s*(?:[（(][^）)]{1,4}[）)])?\s*" + t, text): return True
            if re.search(date + NODATE + t, text): return True
    # 「公演日前日11:59まで」：翌日が本文にある日付（公演日）で、「前日11:59」と書かれている
    n = d + timedelta(days=1)
    if need_time and re.search(rf"前日\s*0?{d.hour}\s*[:：]\s*{d.minute:02d}", text) \
            and re.search(rf"(?<!\d)0?{n.month}\s*[月/.]\s*0?{n.day}(?!\d)", text):
        return True
    return False


def validate(ev, group, text, tags):
    probs = []
    ntext = norm(text)
    cat = ev.get("cat")
    if cat not in KINDS or ev.get("kind") not in KINDS[cat]: probs.append(f"kind/cat が不正: {ev.get('kind')}/{cat}")
    try:
        datetime.strptime(ev["at"], "%Y-%m-%dT%H:%M")
        if ev.get("start"): datetime.strptime(ev["start"], "%Y-%m-%dT%H:%M")
    except Exception:
        return ["at/start の形式が不正"], True
    if not dt_in_source(ev["at"], text, need_time=not ev.get("allday")): probs.append(f"日時 {ev['at']} が本文にない")
    if ev.get("start") and not dt_in_source(ev["start"], text): probs.append(f"開始 {ev['start']} が本文にない")
    if ev.get("method"):
        if ev["method"] not in ("先着", "抽選"): probs.append(f"method が不正: {ev['method']}")
        elif ev["method"] not in text: probs.append(f"「{ev['method']}」の記載が本文にない")
    for m in ev.get("members", []):
        if m not in GROUPS[group]: probs.append(f"メンバー名が不正: {m}")
        elif m not in tags and m not in text and not any(a in text for a in ALIASES.get(group, {}).get(m, [])): probs.append(f"メンバー {m} が本文にない")
    for q in ev.get("checks", []):
        if norm(q) not in ntext: probs.append(f"照合語句が本文にない: {q}")
    for g in ev.get("tokuten") or []:
        for r in g["rows"]:
            for q in r.get("check", []):
                if norm(q) not in ntext: probs.append(f"特典の照合語句が本文にない: {q}")
    return probs, False


# ---------- カレンダー（購読用 .ics） ----------
SITE = "https://shimelog.github.io"
CAL = {
    "超特急": ("bt", {"カイ": "kai", "リョウガ": "ryoga", "タクヤ": "takuya", "ユーキ": "yuki", "タカシ": "takashi", "シューヤ": "shuya", "マサヒロ": "masahiro", "アロハ": "aloha", "ハル": "haru"}),
    "M!LK": ("milk", {"佐野勇斗": "sano", "塩﨑太智": "shiozaki", "曽野舜太": "sono", "山中柔太朗": "yamanaka", "吉田仁人": "yoshida"}),
    "SUPER★DRAGON": ("sd", {"志村玲於": "shimura", "古川毅": "furukawa", "ジャン海渡": "jean", "飯島颯": "iijima", "伊藤壮吾": "ito", "田中洸希": "tanaka", "池田彪馬": "ikeda", "松村和哉": "matsumura", "柴崎楽": "shibasaki"}),
    "ONE N' ONLY": ("oo", {"TETTA": "tetta", "REI": "rei", "EIKU": "eiku", "HAYATO": "hayato", "NAOYA": "naoya"}),
    "原因は自分にある。": ("genjibu", {"大倉空人": "okura", "小泉光咲": "koizumi", "桜木雅哉": "sakuragi", "長野凌大": "nagano", "武藤潤": "muto", "杢代和人": "mokudai", "吉澤要人": "yoshizawa"}),
    "Lienel": ("lienel", {"芳賀柊斗": "haga", "近藤駿太": "kondo", "高岡ミロ": "takaoka", "森田璃空": "morita", "武田創世": "takeda", "高桑真之": "takakuwa"}),
    "Sakurashimeji": ("sakurashimeji", {"田中雅功": "tanaka", "髙田彪我": "takada"}),
    "BUDDiiS": ("buddiis", {"FUMINORI": "fuminori", "KEVIN": "kevin", "MORRIE": "morrie", "SEIYA": "seiya", "SHOW": "show", "TAKUYA": "takuya", "FUMIYA": "fumiya", "SHOOT": "shoot"}),
    "ICEx": ("icex", {"志賀李玖": "shiga", "山本龍人": "yamamoto", "八神遼介": "yagami", "阿久根温世": "akune", "中村旺太郎": "nakamura", "筒井俊旭": "tsutsui", "竹野世梛": "takeno", "千田波空斗": "chida"}),
    "iiONDO": ("iiondo", {"畑駿平": "hata", "堀蒼寿": "hori", "三村航輝": "mimura", "宮本琉成": "miyamoto", "守本勝倶": "morimoto", "大野遥斗": "ohno", "三戸琳仁": "sando", "髙橋夢人": "takahashi"}),
}
STARTS_K = ("受付開始", "一般発売", "販売開始")


def ics_text(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def ics_fold(line):
    b = line.encode("utf-8")
    if len(b) <= 74:
        return line
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode("utf-8")) > 73:
            out.append(cur); cur = ch
        else:
            cur += ch
    out.append(cur)
    return "\r\n ".join(out)


def ics_event(e, stamp):
    at = datetime.strptime(e["at"], "%Y-%m-%dT%H:%M")
    uid = hashlib.sha1((e["url"] + "|" + e["kind"] + "|" + e["at"] + "|" + e.get("label", "")).encode("utf-8")).hexdigest()[:20] + "@shimelog"
    who = e["group"] + ("（" + "・".join(e["members"]) + "）" if e.get("members") else "")
    tail = "・" + e["method"] if e.get("method") else ""
    lines = ["BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + stamp]
    if e.get("allday"):
        lines += ["DTSTART;VALUE=DATE:" + at.strftime("%Y%m%d"), "DTEND;VALUE=DATE:" + (at + timedelta(days=1)).strftime("%Y%m%d")]
    else:
        utc = at - timedelta(hours=9)
        st, en = (utc, utc + timedelta(minutes=30)) if e["kind"] in STARTS_K else (utc - timedelta(minutes=30), utc)
        lines += ["DTSTART:" + st.strftime("%Y%m%dT%H%M%SZ"), "DTEND:" + en.strftime("%Y%m%dT%H%M%SZ")]
    summary = f"【{e['kind']}{tail}】{who} {e.get('short') or e['title']}"
    desc = "\n".join(x for x in [e["title"], e.get("label", ""), e.get("event", ""), e.get("info", ""), e.get("note", ""), "公式の告知：" + e["url"], "しめろぐ（非公式）：" + SITE] if x)
    lines += ["SUMMARY:" + ics_text(summary), "DESCRIPTION:" + ics_text(desc), "URL:" + e["url"]]
    if not e.get("allday") and (e["kind"] in STARTS_K or "締切" in e["kind"]):
        lines += ["BEGIN:VALARM", "ACTION:DISPLAY", "DESCRIPTION:" + ics_text(summary), "TRIGGER:-PT1H", "END:VALARM"]
    lines.append("END:VEVENT")
    return lines


def write_calendars(page, events, today):
    d = os.path.join(os.path.dirname(os.path.abspath(page)), "cal")
    os.makedirs(d, exist_ok=True)
    stamp = (today - timedelta(hours=9)).strftime("%Y%m%dT%H%M%SZ")
    feeds = {}
    for g, (gs, ms) in CAL.items():
        ge = [e for e in events if e["group"] == g]
        feeds[gs] = (f"しめろぐ｜{g}（全員）", ge)
        for m, msl in ms.items():
            feeds[f"{gs}-{msl}"] = (f"しめろぐ｜{g}（{m}）", [e for e in ge if not e.get("members") or m in e["members"]])
    for name, (cal_name, evs) in feeds.items():
        lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//shimelog//JA", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
                 "X-WR-CALNAME:" + ics_text(cal_name), "X-WR-TIMEZONE:Asia/Tokyo", "X-WR-CALDESC:" + ics_text("公式の告知から拾った締切（非公式）。申し込む前に必ず公式の告知を確認してください。"),
                 "REFRESH-INTERVAL;VALUE=DURATION:PT6H", "X-PUBLISHED-TTL:PT6H"]
        for e in evs:
            lines += ics_event(e, stamp)
        lines.append("END:VCALENDAR")
        with open(os.path.join(d, name + ".ics"), "w", encoding="utf-8", newline="") as f:
            f.write("\r\n".join(ics_fold(l) for l in lines) + "\r\n")
    return len(feeds)


# ---------- merge ----------
def cmd_merge(page, work):
    h, data = load_page(page)
    chk = json.load(open(os.path.join(work, "check.json"), encoding="utf-8"))
    xp = os.path.join(work, "extracted.json")
    ext = json.load(open(xp, encoding="utf-8")) if os.path.exists(xp) else {}
    articles = data.get("articles", {})
    events = data["events"]
    pending = data.get("pending", [])      # 照合できなかった予定。サイトには載せず、持ち主の確認を待つ
    today = now_jst()
    report = {"added": 0, "ng": [], "missing": [], "dropped": []}
    done_urls = set()
    for t in chk["todo"]:
        url = t["url"]
        if url not in ext:
            report["missing"].append(url); continue          # 読み取り結果がない告知は既読にせず、次回また対象にする
        src = open(t["file"], encoding="utf-8").read()
        # 「⽉」「⽇」（部首の字）などの見た目が同じ別の文字は、照合の前にふつうの字にそろえる
        text = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", src.split("----- 本文 -----", 1)[1]).translate(Z))
        # 「2026 年 11 月 13 日」のように数字と年月日の間に空白がある書き方もそろえる
        text = re.sub(r"(?<=\d) (?=[年月日時:/])|(?<=[年月日/:]) (?=\d)", "", text)
        tags = [x.strip() for x in re.search(r"サイトが付けたメンバーのタグ: (.*)", src).group(1).split(",")]
        old_links = {(g["edition"], r["store"]): r["url"] for e in events if e["url"] == url for g in e.get("tokuten") or [] for r in g["rows"] if r.get("url")}
        new, held = [], []
        for ev in ext[url].get("events", []):
            probs, fatal = validate(ev, t["group"], text, tags)
            if fatal:
                report["dropped"].append(f"{url}: {probs}"); continue
            if probs: report["ng"].append(f"{url} {ev.get('kind')} {ev.get('at')}: " + " / ".join(probs))
            o = {"group": t["group"], "cat": ev["cat"], "title": ev["title"], "short": (ev.get("short") or "")[:20], "kind": ev["kind"], "at": ev["at"], "start": ev.get("start") or None,
                 "allday": bool(ev.get("allday")), "method": ev.get("method") if ev.get("method") in ("先着", "抽選") else "", "label": ev.get("label", ""), "event": ev.get("event", ""), "info": ev.get("info", ""),
                 "note": "", "url": url, "members": [m for m in ev.get("members", []) if m in GROUPS[t["group"]]]}
            if ev.get("tokuten"):
                o["tokuten"] = [{"edition": g["edition"], "rows": [dict({"store": r["store"], "text": r["text"]}, **({"url": old_links[(g["edition"], r["store"])]} if (g["edition"], r["store"]) in old_links else {})) for r in g["rows"]]} for g in ev["tokuten"]]
            if probs:
                o["problems"] = probs
                held.append(o)
            else:
                new.append(o)
        if "eplus.jp" in url:
            # 公式サイトから入っている予定と同じもの（グループ・種類・日時が同じ）は二重にしない
            same = {(e["group"], e["kind"], e["at"]) for e in events if "eplus.jp" not in e["url"]}
            new = [o for o in new if (o["group"], o["kind"], o["at"]) not in same]
            held = [o for o in held if (o["group"], o["kind"], o["at"]) not in same]
            if today.strftime("%Y-%m-%d") <= EPLUS_REVIEW_UNTIL:
                for o in new: o["problems"] = ["e+ から自動で拾った予定（最初の1週間は確認待ち）"]
                held, new = held + new, []
        # 持ち主が確認待ちから掲載（approve）した予定は、読み取り直しで同じもの（URL・種類・日時）が出たらそのまま載せる。
        # 捨てた（reject）予定は、また出てきても確認待ちに戻さない
        ok_keys, ng_keys = set(data.get("approved", [])), set(data.get("rejected", []))
        for o in [o for o in held if pkey(o) in ok_keys]:
            o.pop("problems", None); held.remove(o); new.append(o)
        held = [o for o in held if pkey(o) not in ng_keys]
        # 持ち主がスクショなどで確認して手で追加した予定（note に「持ち主確認」）は、読み取り直しで消さない
        nk = {(n["kind"], n["at"], n.get("label", "")) for n in new}
        keep = [e for e in events if e["url"] == url and "持ち主確認" in (e.get("note") or "") and (e["kind"], e["at"], e.get("label", "")) not in nk]
        events = [e for e in events if e["url"] != url] + new + keep
        pending = [e for e in pending if e["url"] != url] + held
        report["added"] += len(new)
        done_urls.add(url)
    # 同じリンク先（HMV の特設ページなど）を複数の告知が載せていると、同じ予定が告知の数だけできる。
    # 同じグループ・種類・日時・受付名・呼び名の予定は、先にあったもの1件だけ残す
    seen_keys, uniq = set(), []
    for e in events:
        key = (e["group"], e["kind"], e["at"], e.get("label", ""), e.get("short", ""), tuple(e.get("members") or []))
        if key in seen_keys:
            continue
        seen_keys.add(key); uniq.append(e)
    report["dedup"] = len(events) - len(uniq)
    events = uniq
    # 既読の記録を更新（読み取りできなかった告知は記録しない）
    for url, hsh in chk["seen"].items():
        if url in report["missing"]: continue
        rec = dict(hsh) if isinstance(hsh, dict) else {"hash": hsh}
        rec = {k2: v for k2, v in rec.items() if v is not None}
        articles[url] = dict(rec, listed=today.strftime("%Y-%m-%d"))
    limit = (today - timedelta(days=KEEP_PAST_DAYS)).strftime("%Y-%m-%dT%H:%M")
    events = sorted((e for e in events if e["at"] >= limit), key=lambda e: (e["at"], e["group"]))
    pending = sorted((e for e in pending if e["at"] >= today.strftime("%Y-%m-%dT%H:%M")), key=lambda e: e["at"])
    live = {e["url"] for e in events} | {e["url"] for e in pending}
    old = (today - timedelta(days=45)).strftime("%Y-%m-%d")
    articles = {u: a for u, a in articles.items() if a.get("listed", "") >= old or u in live}
    for k in ("approved", "rejected"):             # 日時が過ぎた記録は消す
        data[k] = [x for x in data.get(k, []) if x.split("|")[2] >= limit]
    data.update(events=events, pending=pending, articles=articles, groups=GROUPS, fetched_at=today.strftime("%Y-%m-%dT%H:%M"))
    if PAGE_MARK in h:
        data["cal"] = {g: {"slug": gs, "members": ms} for g, (gs, ms) in CAL.items()}
    save_page(page, h, data)
    if PAGE_MARK in h:
        print(f"カレンダー {write_calendars(page, events, today)}件を書き出しました")
    print(f"読み取った告知 {len(done_urls)}件 / 追加・更新した予定 {report['added']}件 / 掲載中の予定 {len(events)}件 / 取得日時 {data['fetched_at']}")
    if pending: print(f"確認待ち（照合できずサイトに載せていない予定） {len(pending)}件")
    for k, label in (("ng", "照合NG（サイトには載せず確認待ちにした）"), ("dropped", "形式不正で不掲載"), ("missing", "読み取り結果なし（次回に再試行）")):
        for x in report[k]: print(f"  {label}: {x}")
    for er in chk.get("errors", []): print("  取得エラー:", er)


# ---------- 確認待ちの予定 ----------
def pkey(e):
    """確認待ちから掲載・却下した予定を見分けるための鍵（URL・種類・日時）"""
    return f"{e['url']}|{e['kind']}|{e['at']}"


def cmd_pending(page, action="list", idx=None):
    """pending PAGE                 確認待ちの一覧
       pending PAGE approve N       N番をサイトに載せる（カレンダーも書き直す）
       pending PAGE reject N        N番を捨てる"""
    h, data = load_page(page)
    pend = data.get("pending", [])
    if action == "list":
        for i, e in enumerate(pend):
            print(f"[{i}] {e['group']} {e['kind']} {e['at']} {e.get('short') or e['title']} | {e.get('label', '')} | {e['url']}")
            for p in e.get("problems", []): print("     照合NG:", p)
        if not pend: print("確認待ちはありません")
        return
    e = pend.pop(int(idx))
    e.pop("problems", None)
    if action == "approve":
        data["events"] = sorted(data["events"] + [e], key=lambda x: (x["at"], x["group"]))
    key = "approved" if action == "approve" else "rejected"   # 読み取り直しで同じ予定が出たときのために覚えておく
    data[key] = sorted(set(data.get(key, [])) | {pkey(e)})
    data["pending"] = pend
    save_page(page, h, data)
    if action == "approve" and PAGE_MARK in h:
        write_calendars(page, data["events"], now_jst())
    print(("掲載しました: " if action == "approve" else "捨てました: ") + f"{e['group']} {e['kind']} {e['at']} {e['url']}")


if __name__ == "__main__":
    if len(sys.argv) >= 3 and sys.argv[1] == "pending":
        cmd_pending(*sys.argv[2:5]); sys.exit()
    if len(sys.argv) != 4 or sys.argv[1] not in ("check", "merge"):
        sys.exit(__doc__)
    (cmd_check if sys.argv[1] == "check" else cmd_merge)(sys.argv[2], sys.argv[3])
