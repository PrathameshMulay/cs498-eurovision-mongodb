"""Local frontend: pick one of the six queries, run it against MongoDB, and view the results.
Start: python app.py  ->  http://localhost:5050
"""
from flask import Flask, render_template_string, request

import queries

app = Flask(__name__)

# question text (from the assignment) and how each query executes in MongoDB, shown above the results
INFO = {
    "q1": ("Display the reply threads of tweets posted by a user, in the order they were posted.",
           "users {screen_name} index → $graphLookup up the p chain to each thread start → $graphLookup down via the p index"),
    "q2": ("From which country have the tweets been most actively posted?",
           "$match c exists (partial index) → $group by country → $sort → $limit"),
    "q3": ("Which user has posted the most tweets?",
           "$group by user over all 1.2M tweets → $sort → $limit 1 → $lookup users"),
    "q4": ("How many tweets are associated with each hashtag? Top 100.",
           "$match h exists → $unwind hashtags → $group → $sort → $limit"),
    "q5": ("Trios of users A, B, C where every pair has replied to each other's tweets.",
           "read distinct reply_edges → keep reciprocated pairs → intersect neighbour sets (A < B < C)"),
    "q6": ("For each verified user, the percentage of simple tweets, replies, retweets and quotes.",
           "users {verified} partial index → $match tweets of those users → $group by user and type"),
}
TYPE_NAMES = ("simple", "reply", "retweet", "quote")

PAGE = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Eurovision Tweet Explorer</title>
<style>
:root{--bg:#f6f7fb;--panel:#fff;--ink:#1b1f2a;--muted:#5d6475;--line:#e3e6ee;--accent:#4f46e5;--accent-soft:#eef0ff;
 --warn-bg:#fff7e6;--warn:#8a5a00;--c1:#4f46e5;--c2:#0ea5a4;--c3:#f59e0b;--c4:#e11d74;--bar:#c7cbf9}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#0f1117;--panel:#181b24;--ink:#e8eaf0;--muted:#9aa1b2;
 --line:#2a2f3c;--accent:#8b85ff;--accent-soft:#232647;--warn-bg:#2f2610;--warn:#f3c86b;--c1:#8b85ff;--c2:#2dd4bf;--c3:#fbbf24;--c4:#f472b6;--bar:#3b3f7a}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
header{background:linear-gradient(120deg,#2b1a6b,#4f46e5 55%,#e11d74);color:#fff;padding:22px 24px}
header h1{margin:0;font-size:22px;letter-spacing:.2px} header p{margin:4px 0 12px;opacity:.85}
.chips{display:flex;gap:8px;flex-wrap:wrap}
.chip{background:rgba(255,255,255,.16);border-radius:999px;padding:4px 12px;font-size:13px}
.chip b{font-variant-numeric:tabular-nums}
.wrap{display:grid;grid-template-columns:270px 1fr;gap:20px;max-width:1280px;margin:20px auto;padding:0 16px}
nav{display:flex;flex-direction:column;gap:6px}
nav a{display:flex;gap:10px;align-items:flex-start;padding:10px 12px;border-radius:10px;color:var(--ink);text-decoration:none;border:1px solid transparent}
nav a:hover{background:var(--panel);border-color:var(--line)}
nav a.on{background:var(--panel);border-color:var(--accent);box-shadow:0 1px 3px rgba(0,0,0,.06)}
.num{flex:none;width:28px;height:28px;border-radius:8px;display:grid;place-items:center;background:var(--accent-soft);color:var(--accent);font-weight:700;font-size:13px}
nav small{display:block;color:var(--muted);font-size:12.5px;line-height:1.35}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:20px}
.card+.card{margin-top:16px}
h2{margin:0 0 4px;font-size:19px} .q{color:var(--muted);margin:0 0 12px}
.how{font:12.5px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace;background:var(--accent-soft);color:var(--ink);padding:8px 10px;border-radius:8px}
form{display:flex;gap:10px;align-items:end;flex-wrap:wrap;margin-top:14px}
label{font-size:12.5px;color:var(--muted);display:flex;flex-direction:column;gap:4px}
input{font:inherit;padding:7px 10px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink)}
button{font:inherit;font-weight:600;padding:8px 18px;border:0;border-radius:8px;background:var(--accent);color:#fff;cursor:pointer}
button:focus-visible,a:focus-visible,input:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.meta{display:flex;gap:14px;color:var(--muted);font-size:13px;margin-bottom:14px;flex-wrap:wrap}
.meta b{color:var(--ink)}
.err{background:#fde8ec;color:#9b1239;padding:10px 12px;border-radius:8px}
.note{background:var(--warn-bg);color:var(--warn);padding:8px 12px;border-radius:8px;font-size:13.5px;margin-bottom:12px}
.bars{display:grid;grid-template-columns:auto 1fr auto;gap:6px 12px;align-items:center}
.bars .lbl{font-weight:500;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:240px}
.bars .rk{color:var(--muted);font-size:12px;margin-right:6px}
.track{height:14px;border-radius:7px;background:var(--line);overflow:hidden}
.fill{height:100%;background:var(--accent);border-radius:7px}
.val{font-variant-numeric:tabular-nums;font-size:13.5px;text-align:right}
.hero{display:flex;gap:18px;align-items:center}
.avatar{flex:none;width:44px;height:44px;border-radius:50%;display:grid;place-items:center;color:#fff;font-weight:700;background:var(--c1)}
.hero .avatar{width:72px;height:72px;font-size:28px}
.big{font-size:40px;font-weight:800;line-height:1;font-variant-numeric:tabular-nums}
.thread{border-left:3px solid var(--accent);margin-left:20px;padding-left:20px;display:flex;flex-direction:column;gap:12px}
.tweet{display:flex;gap:12px;position:relative}
.tweet:before{content:"";position:absolute;left:-28px;top:16px;width:13px;height:13px;border-radius:50%;background:var(--panel);border:3px solid var(--accent)}
.bubble{background:var(--bg);border:1px solid var(--line);border-radius:12px;padding:10px 14px;flex:1;min-width:0}
.bubble .who{font-weight:600} .bubble .who span,.sub{color:var(--muted);font-weight:400;font-size:13px}
.bubble p{margin:4px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}
.ids{font:12px ui-monospace,Menlo,monospace;color:var(--muted);margin-top:6px}
.trios{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:12px}
.trio{border:1px solid var(--line);border-radius:12px;padding:14px;display:flex;flex-direction:column;gap:10px;background:var(--bg)}
.person{display:flex;gap:10px;align-items:center}.person .avatar{width:34px;height:34px;font-size:14px}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:13px;margin-bottom:10px}
.sw{display:inline-block;width:11px;height:11px;border-radius:3px;margin-right:5px;vertical-align:-1px}
.t1{background:var(--c1)}.t2{background:var(--c2)}.t3{background:var(--c3)}.t4{background:var(--c4)}
table{border-collapse:collapse;width:100%;font-size:13.5px}
th,td{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:middle}
th{font-size:12px;text-transform:uppercase;letter-spacing:.4px;color:var(--muted);position:sticky;top:0;background:var(--panel)}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.stack{display:flex;height:14px;border-radius:7px;overflow:hidden;min-width:180px;background:var(--line)}
.scroll{max-height:620px;overflow:auto;border:1px solid var(--line);border-radius:10px}
.empty{color:var(--muted);padding:20px;text-align:center}
main{min-width:0} .how{overflow-wrap:anywhere}
@media (max-width:820px){.wrap{grid-template-columns:1fr}nav{flex-direction:row;overflow-x:auto}nav a{min-width:190px}nav small{display:none}}
</style></head><body>
<header>
 <h1>Eurovision 2018 Tweet Explorer</h1>
 <p>CS 498 Data Management in the Cloud · Team CloudSync · MongoDB</p>
 <div class="chips">
  <span class="chip">database <b>{{ db }}</b></span>
  <span class="chip"><b>{{ '{:,}'.format(counts.tweets) }}</b> tweets</span>
  <span class="chip"><b>{{ '{:,}'.format(counts.users) }}</b> users</span>
  <span class="chip"><b>{{ '{:,}'.format(counts.reply_edges) }}</b> reply edges</span>
 </div>
</header>
<div class="wrap">
<nav aria-label="Queries">
{% for k, (label, _) in qs.items() %}
 <a href="?q={{k}}" class="{{ 'on' if k==q }}"><span class="num">{{ k[1] }}</span>
  <span>{{ label.split('. ',1)[1] }}<small>{{ info[k][0] }}</small></span></a>
{% endfor %}
</nav>
<main>
<section class="card">
 <h2>{{ qs[q][0] }}</h2>
 <p class="q">{{ info[q][0] }}</p>
 <div class="how">{{ info[q][1] }}</div>
 <form method="get">
  <input type="hidden" name="q" value="{{ q }}">
  {% if q == 'q1' %}<label>Screen name<input name="screen_name" value="{{ screen_name }}"></label>{% endif %}
  {% if q == 'q4' %}<label>Top N<input name="limit" value="{{ limit }}" size="5" inputmode="numeric"></label>{% endif %}
  <button>Run query</button>
 </form>
</section>

{% if error %}<section class="card"><div class="err">{{ error }}</div></section>{% endif %}
{% if rows is not none %}
<section class="card">
 <div class="meta"><span><b>{{ '{:,}'.format(rows|length) }}</b> rows</span><span>ran in <b>{{ '%.0f'|format(ms) }} ms</b></span></div>
 {% if not rows %}<div class="empty">No results.</div>

 {% elif q == 'q1' %}
  {% for root, tweets in rows|groupby('thread') %}
   <h3 style="margin:6px 0 10px;font-size:15px">Thread starting at tweet {{ root }} <span class="sub">· {{ tweets|length }} tweets</span></h3>
   {% if tweets[0].thread_start_missing %}<div class="note">The tweet this thread replies to is not in files 3–10, so the thread starts mid-conversation.</div>{% endif %}
   <div class="thread">
   {% for t in tweets|sort(attribute='time') %}
    <div class="tweet"><div class="bubble">
     <div class="who">{{ t.name }} <span>@{{ t.screen_name }} · {{ t.time.strftime('%b %d, %Y %H:%M:%S') if t.time }} UTC</span></div>
     <p>{{ t.text }}</p>
     <div class="ids">id {{ t.tweet_id }}{% if t.in_reply_to_id %} · in reply to {{ t.in_reply_to_id }}{% endif %}</div>
    </div></div>
   {% endfor %}
   </div>
  {% endfor %}

 {% elif q in ('q2', 'q4') %}
  {% set ranked = rows|selectattr('rank', 'number')|list %}
  {% set top = ranked[0].tweets if ranked else 1 %}
  {% for r in rows if r.rank is not number %}<div class="note">{{ '{:,}'.format(r.tweets) }} tweets have no place.country and are not ranked.</div>{% endfor %}
  <div class="bars">
  {% for r in ranked %}
   <div class="lbl"><span class="rk">#{{ r.rank }}</span>{{ r.country or r.hashtag }}</div>
   <div class="track"><div class="fill" style="width:{{ (100 * r.tweets / top)|round(1) }}%"></div></div>
   <div class="val">{{ '{:,}'.format(r.tweets) }}</div>
  {% endfor %}
  </div>

 {% elif q == 'q3' %}
  {% set r = rows[0] %}
  <div class="hero"><div class="avatar">{{ (r.name or '?')[0] }}</div>
   <div><div style="font-size:20px;font-weight:700">{{ r.name }}</div>
   <div class="sub">@{{ r.screen_name }} · user id {{ r.user_id }}</div></div>
   <div style="margin-left:auto;text-align:right"><div class="big">{{ '{:,}'.format(r.tweets) }}</div><div class="sub">tweets posted</div></div>
  </div>

 {% elif q == 'q5' %}
  <div class="trios">
  {% for r in rows %}
   <div class="trio"><div class="sub">Trio {{ loop.index }} · every pair replied both ways</div>
   {% for p in (r.user_a, r.user_b, r.user_c) %}
    <div class="person"><div class="avatar" style="background:var(--c{{ loop.index }})">{{ p[0] }}</div><div>{{ p }}</div></div>
   {% endfor %}</div>
  {% endfor %}
  </div>

 {% elif q == 'q6' %}
  <div class="legend">{% for n in types %}<span><i class="sw t{{ loop.index }}"></i>{{ n }}</span>{% endfor %}</div>
  <label style="margin-bottom:10px">Filter by name or screen name<input id="f" placeholder="e.g. eurovision" oninput="filt(this.value)"></label>
  <div class="scroll"><table><thead><tr><th>User</th><th style="text-align:right">Tweets</th><th>Mix</th>
   {% for n in types %}<th style="text-align:right">{{ n }} %</th>{% endfor %}</tr></thead><tbody id="tb">
  {% for r in rows %}
   <tr data-k="{{ (r.name ~ ' ' ~ r.screen_name)|lower }}"><td>{{ r.name }} <div class="sub">@{{ r.screen_name }}</div></td><td class="n">{{ r.tweets }}</td>
    <td><div class="stack" title="{% for n in types %}{{ n }} {{ r[n ~ '_%'] }}%  {% endfor %}">{% for n in types %}<div class="t{{ loop.index }}" style="width:{{ r[n ~ '_%'] }}%"></div>{% endfor %}</div></td>
    {% for n in types %}<td class="n">{{ r[n ~ '_%'] }}</td>{% endfor %}</tr>
  {% endfor %}</tbody></table></div>
  <script>function filt(v){v=v.toLowerCase();for(const r of document.getElementById('tb').rows)r.hidden=!r.dataset.k.includes(v)}</script>

 {% else %}
  <div class="scroll"><table><tr>{% for c in rows[0] %}<th>{{ c }}</th>{% endfor %}</tr>
  {% for r in rows %}<tr>{% for v in r.values() %}<td>{{ v }}</td>{% endfor %}</tr>{% endfor %}</table></div>
 {% endif %}
</section>
{% endif %}
</main></div>
</body></html>
"""


@app.get("/")
def index():
    q = request.args.get("q")
    screen_name = request.args.get("screen_name", "blcklcfr").strip().lstrip("@")
    limit = request.args.get("limit", "100")
    rows, ms, error = None, 0, None
    if q in queries.QUERIES:
        args = {"q1": (screen_name,), "q4": (int(limit) if limit.isdigit() else 100,)}.get(q, ())
        try:
            rows, ms = queries.run(q, *args)
        except Exception as e:  # show DB errors in the page instead of a 500
            error = f"{type(e).__name__}: {e}"
    counts = {c: queries.db[c].estimated_document_count() for c in ("tweets", "users", "reply_edges")}
    return render_template_string(PAGE, qs=queries.QUERIES, info=INFO, types=TYPE_NAMES, q=q or "q1",
                                  rows=rows, ms=ms, error=error, screen_name=screen_name, limit=limit,
                                  counts=counts, db=queries.db.name)


if __name__ == "__main__":
    app.run(debug=True, port=5050)
