"""Load the Eurovision 2018 Twitter dataset (files 3-10) into MongoDB using a slim document model
that keeps every tweet record but only the fields the six queries need (fits Atlas M0, 512 MB).

Collections:
  tweets       one document per top-level tweet
               {_id: tweet id, u: user id, t: "s"|"r"|"rt"|"q", c?: country, h?: [hashtags],
                p?: replied-to tweet id, x?: text, d?: posted at}
               x and d are stored only for reply-thread tweets (replies and tweets that were replied to),
               the only tweets Q1 displays.
  users        last-observed profile per author {_id: user id, name, screen_name, verified}
  reply_edges  one document per distinct directed user->user reply {_id: "a:b", a, b, n}
  load_stats   per-file record counts (for the data-coverage slide)

IDs are stored as 64-bit integers (Int64), which hold Twitter ids exactly and are smaller than strings.
Optional fields are omitted when empty instead of stored as null.

Usage:
  python load_twitter.py --drop data/Eurovision{3,4,5,6,7,8,9,10}.json [--max-tweets N]
Env: MONGODB_URI (default mongodb://localhost:27017), MONGODB_DB (default cs498_eurovision)
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone

from bson.int64 import Int64
from pymongo import ASCENDING, MongoClient, ReplaceOne, UpdateOne

BATCH = 1000
TYPE_CODES = {"simple": "s", "reply": "r", "retweet": "rt", "quote": "q"}
# first match in a line is the top-level field (it precedes "user" and any nested retweeted_status)
PARENT_RE = re.compile(rb'"in_reply_to_status_id_str": ?"(\d+)"')


def iter_json_objects(path, chunk_size=1 << 20):
    """Stream top-level JSON objects from NDJSON, concatenated JSON, or one big JSON array
    without loading the whole file into memory. Yields None for each malformed record."""
    dec = json.JSONDecoder()
    buf = ""
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        eof = False
        while True:
            if not eof and len(buf) < chunk_size:
                more = f.read(chunk_size)
                eof = not more
                buf += more
            buf = buf.lstrip(" \t\r\n,[]")  # separators of arrays / NDJSON
            if not buf:
                if eof:
                    return
                continue
            try:
                obj, end = dec.raw_decode(buf)
            except json.JSONDecodeError:
                if not eof:
                    # object may span the chunk boundary: read more and retry
                    more = f.read(chunk_size)
                    if more:
                        buf += more
                        continue
                    eof = True
                    continue
                # genuinely malformed: skip to next line and report it
                nl = buf.find("\n")
                buf = "" if nl < 0 else buf[nl + 1:]
                yield None
                continue
            buf = buf[end:]
            yield obj


def collect_parent_ids(paths):
    """Pass 1: ids of every tweet that some tweet replies to (cheap regex scan, no JSON parsing)."""
    parents = set()
    for path in paths:
        with open(path, "rb") as f:
            for line in f:
                m = PARENT_RE.search(line)
                if m:
                    parents.add(int(m.group(1)))
    return parents


def iid(obj, key):
    """64-bit id as Int64, from the *_str field when present (the number field may be a lossy double)."""
    v = obj.get(key + "_str")
    if v is None:
        v = obj.get(key)
    return Int64(int(v)) if v is not None else None


def parse_date(t):
    if t.get("timestamp_ms"):
        return datetime.fromtimestamp(int(t["timestamp_ms"]) / 1000, tz=timezone.utc)
    return datetime.strptime(t["created_at"], "%a %b %d %H:%M:%S %z %Y")


def tweet_type(t):
    # exactly one type per tweet, precedence retweet > quote > reply > simple
    if t.get("retweeted_status"):
        return "retweet"
    if t.get("quoted_status") or t.get("is_quote_status"):
        return "quote"
    if t.get("in_reply_to_status_id") is not None or t.get("in_reply_to_status_id_str"):
        return "reply"
    return "simple"


def transform(t, parent_ids=frozenset()):
    """Raw tweet JSON -> (tweet_doc, user_doc, replied_to_user_id or None). Raises on unusable records."""
    tid = iid(t, "id")
    u = t["user"]
    uid = iid(u, "id")
    if tid is None or uid is None:
        raise ValueError("missing tweet or user id")
    doc = {"_id": tid, "u": uid, "t": TYPE_CODES[tweet_type(t)]}

    country = (t.get("place") or {}).get("country")  # never guessed from profile location
    if country:
        doc["c"] = country

    ext = t.get("extended_tweet") or {}
    tags = []
    for h in (ext.get("entities") or t.get("entities") or {}).get("hashtags", []):
        tag = (h.get("text") or "").lstrip("#").casefold()
        if tag and tag not in tags:  # count each tag once per tweet
            tags.append(tag)
    if tags:
        doc["h"] = tags

    parent = iid(t, "in_reply_to_status_id")
    if parent is not None:
        doc["p"] = parent
    if parent is not None or tid in parent_ids:  # tweet belongs to a reply thread -> Q1 shows it
        doc["x"] = ext.get("full_text") or t.get("full_text") or t.get("text") or ""
        doc["d"] = parse_date(t)

    user_doc = {"_id": uid, "name": u.get("name"), "screen_name": u.get("screen_name"),
                "verified": bool(u.get("verified"))}
    # an edge needs a replied-to TWEET (status id), not just a leading @mention; self-replies excluded
    reply_to = iid(t, "in_reply_to_user_id") if parent is not None else None
    return doc, user_doc, (reply_to if reply_to is not None and reply_to != uid else None)


def create_indexes(db):
    t = db.tweets
    t.create_index([("u", ASCENDING), ("t", ASCENDING)])  # Q1 seed lookup, Q3, Q6
    t.create_index("p", partialFilterExpression={"p": {"$exists": True}})  # Q1 walk down threads
    t.create_index("c", partialFilterExpression={"c": {"$exists": True}})  # Q2
    db.users.create_index("screen_name")  # Q1
    db.users.create_index("verified", partialFilterExpression={"verified": True})  # Q6


def flush(db, tweets, users, edges):
    if tweets:
        db.tweets.bulk_write([ReplaceOne({"_id": d["_id"]}, d, upsert=True) for d in tweets], ordered=False)
    if users:
        db.users.bulk_write([ReplaceOne({"_id": k}, v, upsert=True) for k, v in users.items()], ordered=False)
    if edges:
        db.reply_edges.bulk_write([
            UpdateOne({"_id": k}, {"$setOnInsert": {"a": a, "b": b}, "$inc": {"n": n}}, upsert=True)
            for k, (a, b, n) in edges.items()], ordered=False)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="+", help="source JSON files in chronological order (3..10)")
    ap.add_argument("--drop", action="store_true", help="drop collections first (needed for exact reply counts n)")
    ap.add_argument("--max-tweets", type=int, default=0, help="stop after N tweets (0 = all)")
    args = ap.parse_args()

    db = MongoClient(os.environ.get("MONGODB_URI", "mongodb://localhost:27017"))[
        os.environ.get("MONGODB_DB", "cs498_eurovision")]
    if args.drop:
        for c in ("tweets", "users", "reply_edges", "load_stats"):
            db[c].drop()

    print("pass 1: collecting replied-to tweet ids ...", flush=True)
    parent_ids = collect_parent_ids(args.files)
    print(f"  {len(parent_ids)} replied-to tweet ids", flush=True)

    keys = ("read", "loaded", "malformed", "skipped_not_tweet", "in_threads")
    total = dict.fromkeys(keys, 0)
    for path in args.files:
        stats = dict.fromkeys(keys, 0)
        tweets, users, edges = [], {}, {}
        for raw in iter_json_objects(path):
            stats["read"] += 1
            if raw is None:
                stats["malformed"] += 1
                continue
            if "user" not in raw or ("id" not in raw and "id_str" not in raw):
                stats["skipped_not_tweet"] += 1  # stream API delete/limit notices
                continue
            try:
                doc, user_doc, reply_to = transform(raw, parent_ids)
            except (KeyError, ValueError, TypeError):
                stats["malformed"] += 1
                continue
            tweets.append(doc)
            users[user_doc["_id"]] = user_doc  # last observed profile wins
            if reply_to is not None:
                k = f"{doc['u']}:{reply_to}"
                edges[k] = (doc["u"], reply_to, edges.get(k, (0, 0, 0))[2] + 1)
            stats["loaded"] += 1
            stats["in_threads"] += "x" in doc
            if len(tweets) >= BATCH:
                flush(db, tweets, users, edges)
                tweets, users, edges = [], {}, {}
            if args.max_tweets and total["loaded"] + stats["loaded"] >= args.max_tweets:
                break
        flush(db, tweets, users, edges)
        db.load_stats.replace_one({"_id": os.path.basename(path)}, stats, upsert=True)
        print(os.path.basename(path), stats, flush=True)
        for k in keys:
            total[k] += stats[k]
        if args.max_tweets and total["loaded"] >= args.max_tweets:
            break

    create_indexes(db)
    print("TOTAL", total)
    print("collections:", {c: db[c].estimated_document_count() for c in ("tweets", "users", "reply_edges")})
    s = db.command("dbStats")
    print(f"dataSize {s['dataSize'] / 2**20:.0f} MB, indexSize {s['indexSize'] / 2**20:.0f} MB, "
          f"storageSize {s['storageSize'] / 2**20:.0f} MB")


if __name__ == "__main__":
    sys.exit(main())
