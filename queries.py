"""The six analysis queries over the slim cs498_eurovision database (see load_twitter.py for the model).

Each function returns a list of dicts (rows) so the CLI and the Flask frontend share them.
CLI: python queries.py q1 [screen_name] | q2 | q3 | q4 [limit] | q5 | q6
"""
import os
import sys
import time
from collections import defaultdict
from itertools import combinations

from pymongo import MongoClient

db = MongoClient(os.environ.get("MONGODB_URI", "mongodb://localhost:27017"))[
    os.environ.get("MONGODB_DB", "cs498_eurovision")]
TYPES = {"s": "simple", "r": "reply", "rt": "retweet", "q": "quote"}


def _users(ids):
    return {u["_id"]: u for u in db.users.find({"_id": {"$in": list(ids)}}, {"name": 1, "screen_name": 1})}


def q1_reply_threads(screen_name="blcklcfr"):
    """Q1: the reply threads containing tweets posted by screen_name, each in posting order."""
    uids = [u["_id"] for u in db.users.find({"screen_name": screen_name}, {"_id": 1})]
    if not uids:
        return []
    # 1) the user's thread tweets (only thread tweets have text "x"); walk UP to the top ancestor present
    seeds = db.tweets.aggregate([
        {"$match": {"u": {"$in": uids}, "x": {"$exists": True}}},
        {"$graphLookup": {"from": "tweets", "startWith": "$p", "connectFromField": "p",
                          "connectToField": "_id", "as": "up"}},
        {"$project": {"p": 1, "up._id": 1, "up.p": 1}},
    ])
    roots = {}  # root id -> True if the tweet it replies to is not in the dataset (thread incomplete)
    for s in seeds:
        chain = s["up"] + [s]
        ids = {a["_id"] for a in chain}
        top = next(a for a in chain if a.get("p") not in ids)
        roots[top["_id"]] = top.get("p") is not None
    if not roots:
        return []
    # 2) walk DOWN from each root along the indexed reply pointer p
    thread_of = {}
    for t in db.tweets.aggregate([
        {"$match": {"_id": {"$in": list(roots)}}},
        {"$graphLookup": {"from": "tweets", "startWith": "$_id", "connectFromField": "_id",
                          "connectToField": "p", "as": "down"}},
        {"$project": {"ids": {"$concatArrays": [["$_id"], "$down._id"]}}},
    ]):
        for i in t["ids"]:
            thread_of.setdefault(i, t["_id"])
    docs = list(db.tweets.find({"_id": {"$in": list(thread_of)}}, {"u": 1, "p": 1, "x": 1, "d": 1}))
    names = _users(d["u"] for d in docs)
    rows = [{"thread": str(thread_of[d["_id"]]), "thread_start_missing": roots[thread_of[d["_id"]]],
             "time": d.get("d"), "tweet_id": str(d["_id"]),
             "in_reply_to_id": str(d["p"]) if d.get("p") else None,
             "name": names.get(d["u"], {}).get("name"),
             "screen_name": names.get(d["u"], {}).get("screen_name"), "text": d.get("x")} for d in docs]
    rows.sort(key=lambda r: (r["thread"], r["time"], int(r["tweet_id"])))  # tweet ids grow with time
    return rows


def q2_top_country():
    """Q2: countries (place.country) by number of tweets; tweets without a place reported separately."""
    rows = db.tweets.aggregate([
        {"$match": {"c": {"$exists": True}}},
        {"$group": {"_id": "$c", "tweets": {"$sum": 1}}},
        {"$sort": {"tweets": -1, "_id": 1}}, {"$limit": 10},
    ])
    out = [{"rank": i + 1, "country": r["_id"], "tweets": r["tweets"]} for i, r in enumerate(rows)]
    out.append({"rank": "-", "country": "(no place.country)", "tweets": db.tweets.count_documents({"c": {"$exists": False}})})
    return out


def q3_top_user():
    """Q3: the user who posted the most top-level tweets (retweet actions count; nested originals don't)."""
    rows = db.tweets.aggregate([
        {"$group": {"_id": "$u", "tweets": {"$sum": 1}}},
        {"$sort": {"tweets": -1, "_id": 1}}, {"$limit": 1},
        {"$lookup": {"from": "users", "localField": "_id", "foreignField": "_id", "as": "p"}},
        {"$unwind": {"path": "$p", "preserveNullAndEmptyArrays": True}},
    ], allowDiskUse=True)
    return [{"user_id": str(r["_id"]), "name": r.get("p", {}).get("name"),
             "screen_name": r.get("p", {}).get("screen_name"), "tweets": r["tweets"]} for r in rows]


def q4_top_hashtags(limit=100):
    """Q4: top hashtags by number of tweets containing them (case-folded, counted once per tweet)."""
    rows = db.tweets.aggregate([
        {"$match": {"h": {"$exists": True}}},
        {"$unwind": "$h"},
        {"$group": {"_id": "$h", "tweets": {"$sum": 1}}},
        {"$sort": {"tweets": -1, "_id": 1}}, {"$limit": int(limit)},
    ], allowDiskUse=True)
    return [{"rank": i + 1, "hashtag": "#" + r["_id"], "tweets": r["tweets"]} for i, r in enumerate(rows)]


def q5_mutual_trios():
    """Q5: user trios (A,B,C) where every pair replied to each other's tweets in both directions."""
    # shortcut: all distinct reply edges (~22k) in a Python set; switch to a $lookup/$merge
    # of mutual pairs inside MongoDB if the edge count ever outgrows memory.
    edges = {(e["a"], e["b"]) for e in db.reply_edges.find({}, {"a": 1, "b": 1, "_id": 0})}
    mutual = defaultdict(set)
    for a, b in edges:
        if a < b and (b, a) in edges:
            mutual[a].add(b)
            mutual[b].add(a)
    trios = [(a, b, c) for a in sorted(mutual)
             for b, c in combinations(sorted(n for n in mutual[a] if n > a), 2) if c in mutual[b]]
    names = _users({x for t in trios for x in t})
    lbl = lambda i: f"{names.get(i, {}).get('name')} (@{names.get(i, {}).get('screen_name')})"
    return [{"user_a": lbl(a), "user_b": lbl(b), "user_c": lbl(c)} for a, b, c in trios]


def q6_verified_type_mix():
    """Q6: % of simple / reply / retweet / quote tweets for each verified user."""
    # filter the ~3.7k verified users first (partial index) instead of grouping all 450k users
    verified = {u["_id"]: u for u in db.users.find({"verified": True}, {"name": 1, "screen_name": 1})}
    counts = defaultdict(lambda: dict.fromkeys(TYPES, 0))
    for r in db.tweets.aggregate([
        {"$match": {"u": {"$in": list(verified)}}},
        {"$group": {"_id": {"u": "$u", "t": "$t"}, "n": {"$sum": 1}}},
    ]):
        counts[r["_id"]["u"]][r["_id"]["t"]] = r["n"]
    rows = []
    for uid, c in counts.items():
        total = sum(c.values())
        row = {"name": verified[uid].get("name"), "screen_name": verified[uid].get("screen_name"), "tweets": total}
        row.update({f"{name}_%": round(100 * c[code] / total, 2) for code, name in TYPES.items()})
        rows.append(row)
    rows.sort(key=lambda r: (-r["tweets"], r["screen_name"] or ""))
    return rows


QUERIES = {
    "q1": ("Q1. Reply threads of a user's tweets", q1_reply_threads),
    "q2": ("Q2. Country with the most tweets", q2_top_country),
    "q3": ("Q3. User who posted the most tweets", q3_top_user),
    "q4": ("Q4. Top 100 hashtags", q4_top_hashtags),
    "q5": ("Q5. Trios of users with mutual replies between every pair", q5_mutual_trios),
    "q6": ("Q6. Tweet-type mix for each verified user", q6_verified_type_mix),
}


def run(key, *args):
    t0 = time.perf_counter()
    rows = QUERIES[key][1](*args)
    return rows, (time.perf_counter() - t0) * 1000


if __name__ == "__main__":
    key = sys.argv[1] if len(sys.argv) > 1 else "q2"
    rows, ms = run(key, *sys.argv[2:])
    for r in rows[:50]:
        print(r)
    print(f"{len(rows)} rows in {ms:.0f} ms")
