"""Self-check for the parser/transform (no MongoDB needed): python test_loader.py"""
import json, os, tempfile
from load_twitter import iter_json_objects, transform, collect_parent_ids

def tw(i, **kw):
    t = {"id": i, "id_str": str(i), "timestamp_ms": "1526140734000", "text": "hi #Eurovision #EUROVISION",
         "in_reply_to_status_id_str": None,
         "user": {"id_str": "11", "name": "A", "screen_name": "a", "verified": True},
         "entities": {"hashtags": [{"text": "Eurovision"}, {"text": "EUROVISION"}]}}
    t.update(kw); return t

objs = [tw(1), tw(2, in_reply_to_status_id_str="1", in_reply_to_user_id_str="22"),
        tw(3, retweeted_status={"id_str": "9"}), tw(4, is_quote_status=True, quoted_status={"id_str": "8"}),
        tw(5, in_reply_to_user_id_str="22")]  # leading @mention only: no replied-to tweet
for name, body in {"ndjson": "\n".join(map(json.dumps, objs)) + "\n{bad json\n",
                   "array": json.dumps(objs), "concat": "".join(map(json.dumps, objs))}.items():
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as f:
        f.write(body)
    got = list(iter_json_objects(f.name, chunk_size=50))  # tiny chunks force boundary handling
    if name == "ndjson":
        assert collect_parent_ids([f.name]) == {1}
    os.unlink(f.name)
    assert [o["id"] for o in got if o] == [1, 2, 3, 4, 5], (name, got)
    assert got.count(None) == (1 if name == "ndjson" else 0), name

out = [transform(o, parent_ids={1}) for o in objs]
docs = [d for d, _, _ in out]
assert [d["t"] for d in docs] == ["s", "r", "rt", "q", "s"]
assert docs[0]["h"] == ["eurovision"] and docs[0]["_id"] == 1
assert "x" in docs[0] and "x" in docs[1] and "x" not in docs[2]  # only thread tweets keep text
assert docs[1]["p"] == 1 and docs[1]["d"].year == 2018 and "c" not in docs[1]
assert [r for _, _, r in out] == [None, 22, None, None, None]  # edge only for a real reply
assert out[0][1] == {"_id": 11, "name": "A", "screen_name": "a", "verified": True}
print("ok")
