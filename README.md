# CS498 Stage 3 – Eurovision 2018 Twitter on MongoDB

Team CloudSync. Prototype of the Stage 2 design: MongoDB data model, loader, all six queries, and a local web frontend.

## Files
| File | Purpose |
|---|---|
| `load_twitter.py` | Streams source JSON files, cleans/reshapes tweets, bulk-upserts into MongoDB, builds indexes |
| `queries.py` | Q1–Q6 (also runnable from the command line) |
| `app.py` | Flask frontend: choose a query, run it, view results and run time |
| `test_loader.py` | Self-check of the parser and tweet transform (no DB needed) |
| `load_output.txt` | Console output of the full load (per-file record counts, sizes) |

## Setup
```bash
brew tap mongodb/brew && brew install mongodb-community
brew services start mongodb-community
python3 -m pip install -r requirements.txt
```
Atlas instead of local: `export MONGODB_URI="mongodb+srv://..."` (the full data needs more than the 512 MB free tier).
Database name defaults to `cs498_eurovision` (`MONGODB_DB` to change).

## Data: download, clean, load
1. Download the dataset from Kaggle: https://www.kaggle.com/datasets/patrickjoan/twitter-data-from-2018-eurovision-final and unzip `Eurovision3.json` … `Eurovision10.json` into `data/`.
2. Load files 3–10 in chronological order:
   ```bash
   python3 load_twitter.py --drop data/Eurovision{3,4,5,6,7,8,9,10}.json
   ```
   Quick trial: add `--max-tweets 1000`.

Per-file counts (records read / loaded / malformed / non-tweet) print to the console and are saved in the `load_stats` collection – use these for the data-coverage slide:
```bash
mongosh cs498_eurovision --eval 'db.load_stats.find()'
```

### Dataset and coverage
Files 3–10: 1,291,668 records → 1,217,479 tweet records → **1,217,020 distinct tweets stored (100%)**.
- 74,189 records are Twitter stream delete/limit notices (no tweet id or user) and are skipped.
- 459 tweet records are repeat copies of 382 tweets that appear twice in the source; upsert by id keeps one.
- 0 malformed records.
- Result: 1,217,020 tweets, 448,592 users, 23,079 reply edges; 117 MB data + 50 MB indexes on local MongoDB 9.0 (full load: 2 min 42 s).

Exact per-file numbers are in the `load_stats` collection after loading.

### Cleaning and reshaping (slim model, fits Atlas M0 512 MB)
- Files are NDJSON; the reader also handles concatenated JSON or a JSON array, and streams without loading files into memory.
- Loading makes two passes: a fast regex pass collects ids of tweets that were replied to, then the main pass loads.
- Only fields the six queries need are kept. Dropped: full user profiles, urls, media, mentions, counts,
  and the embedded `retweeted_status` / `quoted_status` originals (never stored as separate tweets).
- Tweet text (`x`) and time (`d`) are kept only for reply-thread tweets (replies and tweets that were replied to),
  the only tweets Q1 displays.
- IDs are 64-bit integers taken from `id_str` (the numeric JSON field can lose precision).
- Time comes from `timestamp_ms` (fallback `created_at`), stored as UTC.
- Text: `extended_tweet.full_text` > `full_text` > `text`.
- Hashtags: `#` removed, case-folded, deduplicated within a tweet.
- `t` (type) is exactly one of retweet `rt` > quote `q` > reply `r` > simple `s` (precedence order).
- `c` = `place.country` only, never guessed from profile location. Empty optional fields are omitted.
- `reply_edges` holds one document per distinct user→user reply to a tweet (self-replies excluded).
- Loads are idempotent upserts keyed by id; use `--drop` for a clean reload.

### Collections
- `tweets`: `{_id, u, t, c?, h?[], p?, x?, d?}` — tweet id, user id, type, country, hashtags, replied-to tweet id, text, time
- `users`: `{_id, name, screen_name, verified}` (last observed profile)
- `reply_edges`: `{_id:"a:b", a, b, n}` — user a replied to a tweet of user b, n times
- `load_stats`: per-file counts

Indexes: `tweets {u,t}` (Q1, Q3, Q6), `tweets {p}` partial (Q1), `tweets {c}` partial (Q2),
`users {screen_name}` (Q1), `users {verified}` partial (Q6).

## Running the queries
```bash
python3 queries.py q1 blcklcfr   # reply threads containing @blcklcfr's tweets
python3 queries.py q2            # country with most tweets
python3 queries.py q3            # most active user
python3 queries.py q4 100        # top 100 hashtags
python3 queries.py q5            # trios with mutual replies between every pair
python3 queries.py q6            # tweet-type % per verified user
```
Execution plans (for the critique slide), e.g.:
```bash
mongosh cs498_eurovision --eval 'db.tweets.find({"user.screen_name":"blcklcfr"}).explain("executionStats")'
```

## Frontend
```bash
python3 app.py
```
Open http://localhost:5050, pick a query, and click **Run**.

## Design changes from Stage 2
- Slim documents to fit the free Atlas tier while keeping every tweet: the full Stage 2 tweet document
  set measured ~460 MB before indexes; the slim set is 117 MB data + 50 MB indexes.
- The author name, screen name and verified flag are no longer embedded in every tweet; they live once in `users`.
- Text/time only for reply-thread tweets.
- Dropped the hashtag multikey index and the reply_edges indexes: no query filters on them, and each costs space.
- Q6 finds verified users first, then groups only their tweets (Stage 2 grouped all users and `$lookup`ed them).
- Q5 builds the mutual-pair adjacency in Python from the ~22k distinct reply edges.
- A reply edge requires replying to a tweet (status id), not just a leading @mention.
