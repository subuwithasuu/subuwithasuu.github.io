---
name: post-news
description: Post today's researched news item (3D video + text) to the user's X account from their own signed-in Chrome, picking by what is trending. Use when the user says post, post to X, post the news, or opens a session to publish.
---

## HOLD (31 Dec 2026): read this first, it overrides everything below and steps 1 to 4 of the scheduled task
X put a notice on the account on 31 Dec: "We've added a temporary label to your account which may impact its reach", because it
"may contain spam or be engaging in other types of inauthentic behaviors". Replies and search results may be hidden.
The owner confirmed the pause on 31 Dec ("Keep it paused"). Until the label is gone and the owner says in chat that X work may start again:
- Do NOT reply, follow, like, post, schedule or delete anything on X from any session. Do not open X in Chrome to work on it.
- Posts already in X's own scheduler (one or two a day, last on 14 Jan 2027) stay as they are.
- Research, the news queue, video specs, Reddit drafts and Pinterest go on as usual. Write new X posts to the queue only.
Reasons: X's automation rules (help.x.com/en/rules-and-policies/x-automation) say an AI reply bot needs X's written approval and that
scripting the X website may end in permanent suspension. Our 37 AI replies got 3 to 7 views each in the ones checked.
When work starts again: no AI-sent replies or follows (the owner replies by hand), no bare "3D version: <link>" second post,
never the same story twice, at most one post a day.

# Post news to X (user's Chrome, no automation of logins)

Account: x.com/Shubk27065. The user stays signed in; never type passwords or codes. Max 2 posts/day, at least 8 h apart,
best US times 10:30 AM ET and 6:30 PM ET. Check `data/state/news_queue.json` for items posted today first.

1. **Pick what is trending.** Open `https://x.com/explore/tabs/trending` (and News tab) in Chrome, read the topics. From the queue
   (`status: ready`, newest day) choose the item closest to a live trend. Nothing fits, or the item is weak (vendor/promo paper,
   no concrete numbers)? Mark it `skipped`, tell the user, and run `.venv/bin/python src/news.py` logic in the next workflow instead
   of posting filler. Research quality is the product: one strong post beats two weak ones.
2. **Text.** Use `x_text` from the queue; improve it only with facts from `page.facts` (never new numbers). Append
   ` 3D version: https://easyproteinkitchen.online/n/<id>/` (check that the URL returns 200). Keep under 280 chars (link counts 23).
3. **Video (new engine, owner 26 Dec 2026).** Write the story as JSON in `data/news/specs/<id>.json`, following
   `../social-motion-studio/AGENTS.md` (facts only from `page.facts`, `page.parts` and the source article). Check it from that folder with
   `node render.mjs --spec "<full path>" --check`, look at the `sheet.jpg` it prints, fix, then get the video with
   `scripts/mac_social.py`'s `render_video(item)`: `~/Library/Application Support/EasySocial/video/<id>.motion.mp4`, already under 10 MB
   and with sound. Copy it into the scratchpad for `file_upload`. Never post an old `<id>.mp4` (35 s page recording): the owner rejected that look.
4. **Compose on `https://x.com/home`** (the inline box at the top; `/compose/post` opens a second empty dialog). `find` the
   "What's happening?" textbox and the file input, click the textbox, type, `file_upload` the video, wait ~5 s, screenshot.
   Counter must not be red. Click Post (screenshot coordinates are 0.6 scale: divide by 0.6).
5. **Verify** on `https://x.com/Shubk27065` (post at top, "5s"). Set the item `status: posted`, `posted_local`, `posted_via: chrome`,
   commit and push `data/state/news_queue.json`. Close any tab you opened.
6. Tell the user what went out, the link, and when the next post is allowed.

## Batch schedule (the normal way: X's own scheduler, posts go out with the Mac off)

UPDATE 25 Dec 2026: owner wants ONE strong post a day (21:00 only, best-scored story with a 3D page); X replies cap raised to 10/day. Older text: 2 posts a day, 8 h apart (21:00 and 05:00 Mac time = 10:30 AM / 6:30 PM ET), planned 2 weeks ahead, no daily session.
1. `git pull`, write the spec JSON for each story that will be scheduled (step 3 above), then `.venv/bin/python scripts/prep_schedule.py --days 14` (renders each motion post, lists stories that still need a spec, writes
   `data/state/news_schedule.json` rows with `slot`, `video`, `text`, status `planned`). It needs the pages deployed (it skips items
   whose page is not live yet; run again later).
2. For each `planned` row: on `https://x.com/home` click the "What's happening?" box, type `text`, `file_upload` the `video`,
   click the calendar-clock icon (Schedule post), pick the date in the calendar, type the time in the time box (GMT+5:30),
   click Schedule in the picker, then the Schedule button in the composer. Check "View Scheduled Posts" afterwards. Set the row
   `scheduled`, commit + push `news_schedule.json` and the queue (`status: posted` for item when its time has passed).
   Close the X Premium upsell popup with its X if it appears; never subscribe.
3. **Replace weak posts every session.** Run `git pull`; look at fresh queue items (`bank` not true, `status: ready`, today's day)
   and the trends page. If a fresh item is clearly stronger (new model release or comparison, big biotech/medical result, finance
   company result) than a post scheduled in the next 3 days, delete that scheduled post in X (View Scheduled Posts), schedule the
   fresh one in its slot, and put the replaced item back to `planned` at the end of the schedule. Never leave a gap in the 2-a-day rhythm.
4. Priorities for what is worth posting: new AI model releases and benchmark comparisons, research papers and advances (biotech,
   medicine, health, deep tech), finance companies, results and returns. Finance and medical posts keep the "not advice" line.

## Proven X scheduler recipe (Dec 2026, free account, 1395x824 viewport, empty composer)
Work on `https://x.com/home`; a free account can schedule video posts. Per post, one batch then `file_upload`:
1. click (600,125) area is the textbox; with an EMPTY composer the schedule icon is at (553,134). Click it, wait 1.
2. Calendar (Dec 2026): date rows y=348 (13-19), 388 (20-26), 428 (27-31); columns x=567,605,645,685,723,763,803 (Sun..Sat).
   Click the date, click the HOUR segment (868,218), type `0500A` or `0900P` (digits+A/P fill the segments), click Schedule in picker (935,527).
   Other months: next-month arrow at (807,~268); re-screenshot first.
3. Click (620,125), type the text, run `find "file input"`, then `file_upload` to the ref it returns (usually ref_97) with the video from a path inside the
   scratchpad (uploads from other folders are refused).
4. wait 6 s, click (640,150) in the text, press `cmd+Return` (submits the scheduled post; do NOT click the Schedule button, its position moves),
   zoom the bottom toast "Your post will be sent on ..." to verify. The composer empties, so the next post starts at step 1 without reloading.
5. Verify at the end: schedule icon > "View Scheduled Posts", read the dialog text. Never click blind on x.com/home with a non-empty composer layout.
Drafts persist across reloads: before typing, cmd+a, Delete in the textbox, or the text doubles.
Spacing the 3D explode pages: `parts` (3-5), `kind` (injection|stack), `maker` come from news.py; pages live under /n/<id>/.

## Scheduler recipe update (25 Dec 2026, 1395x824 viewport): use this one
Scheduled threads no longer open for editing when clicked. To move one: schedule a copy in the new slot, check both copies in the scheduled list, then Edit > tick the old one > Delete.
Per post, start at `https://x.com/compose/post` (empty dialog): schedule icon (592,235); next month arrow (846,290); January 2027 grid columns x=605..842, rows y=370 (1-2), 410 (3-9), 450 (10-16);
hour field (914,321), type `0900P`; Schedule in picker (974,629); click text (650,208), type the main text; `find` "file input" and use the ref whose context says "Add another post Schedule"; `file_upload`; wait 7;
"+" at (845,690), type `3D version: <link>`; Schedule (923,689); wait 5. Check the whole list at `/compose/post/unsent/scheduled` at the end.

## SESSION ROUTINE (user's standing order, 18 Dec 2026): run this whenever the user opens a session / Mac is on
1. `git pull`. Read `data/state/news_schedule.json` (what is scheduled) and today's fresh queue items (`bank` not true).
2. **Research now**: scan the user's industries for BIG news of the last 24 h: AI model releases and comparisons, deep tech,
   biotech / medicine / health advances, finance companies, results and returns. Sources: news.py feeds + X Explore trends.
   Judge by importance and what is trending, not by novelty alone.
3. **Big news found?** Post it IMMEDIATELY (not scheduled): build the story with news.py (`--bank` logic or one item), render the
   3D video, post from the user's Chrome. Then take the NEXT scheduled post that has not gone out, delete it in X (View Scheduled
   Posts), and re-schedule that same story at the END of the schedule (the slot after the last one). Never leave a gap in 2/day.
4. **Keep a 2-week buffer**: if fewer than 14 days are scheduled, run `news.yml` with `bank_days`, `scripts/prep_schedule.py`,
   then schedule the new ones with the recipe above.
5. **Vary the posts**: never the same theme twice in a row, and prefer a story with a real number (`bars`, `line` or `metric` beat).
   Do not edit the engine in a routine run; note a design wish for the owner instead.
6. LinkedIn comes only after X runs smoothly (needs the user's LinkedIn app Client ID).

## LinkedIn (same routine, own file)

Profile (no Page; account has 0 connections so no developer app). Plan file: `data/state/li_schedule.json` (1 post/day 18:00 IST = 7:30 AM ET, text = `li_text` + 3D link, video from the X batch).
Recipe in Claude in Chrome: `linkedin.com/feed/?shareActive=true` -> Video button -> `find` file input -> `file_upload` (separate call, scratchpad `up/<id>.mp4`) -> Next -> click text box, type text -> clock icon -> Date/Time (time field is a dropdown: click, `find` "6:00 PM", scroll_to, click) -> Confirm -> Schedule button. Close composer with Discard, never Save draft.
Session routine = X routine: research -> big news posts NOW (no schedule) -> displaced scheduled post goes to the END of the LinkedIn schedule -> keep 2 weeks ahead. Same stories, different words (LinkedIn text, 7:30 AM ET).
Connections: Connect (LinkedIn) / Follow (X) to field-relevant people only, 10-15 and 15-20 a day max, no notes, by hand in Chrome, never bulk.
LinkedIn limit (18 Dec): the account hit "You've reached today's posting limit. Verify now..." after 5 scheduled posts. Only the user can verify (ID). Schedule 5/day max; after each Schedule click wait 10 s and screenshot for the "Post scheduled" toast BEFORE navigating (navigating early silently drops the post).
LinkedIn is PARKED (identity verification asked, 18 Dec): do not touch it until the user says "verify". X follows: search `x.com/search?q=<one word>&f=user`, `find` the Follow buttons, click one by one with a wait; log in data/state/connect_log.json.

## Swap the old scheduled videos (STOPPED by the owner on 26 Dec 2026)
Scheduled threads cannot be opened for editing any more, so a swap = schedule a new copy in the same slot, check it is in the list, then delete the OLD copy.
List: `data/state/video_swap.json`, rows with `new_copy` (true = the new copy is already in X), `old_deleted`, `done`. Earliest slot first, skip passed slots.
STOPPED (owner, 26 Dec 2026: "Keep the old ones"): delete no old scheduled post and make no more new copies. The 20 other posts go out with their old videos.
Two slots (27 Dec 05:00 and 21:00) hold the same post twice, old and new video: do not delete either one unless the owner says which.
Posts scheduled from now on still get the new videos (step 3 at the top). The 20 finished videos stay in the EasySocial/video folder.
DAILY LIMIT: on 26 Dec at about 10:55 X said "You have reached your daily limit for this action. Please add a phone to your account to remove the limit."
Stop at once when it appears, never retry or work around it; continue the next day. A new big-news post has priority over swaps.
Recipe (1200 px wide window; the height changes by about 20 px when Chrome shows a bar, these points work for both): `x.com/compose/post`, wait 4; schedule icon (494,197);
date (Dec 27..31 = x 508,547,587,626,666, y 492; January: next-month arrow (748,252), screenshot first); hour field (815,282), type `0900P`; Schedule in picker (877,591);
click text (450,169), type the main text; screenshot: the text must be in the box before going on; `find` "file-input" and use the one next to "Add another post Schedule";
`file_upload` from the scratchpad; wait 15; "+" (748,651), type `3D version: <link>`; Schedule (826,651); wait 3 and look for the toast "Your post will be sent on ...".

## Move the link into a self-reply (reach fix, 19 Dec 2026)
X shows link posts to fewer people. Priority 0b after the video swap: for each row in `data/state/link_reply.json` with `done:false`, earliest slot first (skip passed slots, up to 6 per run):
open `https://x.com/compose/post/unsent/scheduled`, `find` the item button by its "Will send on <date> at <time>" label, click it; click in the text (700,228), `cmd+a`, type `main` (no link);
`find` "Add another post" and click it, type `3D version: <link>` (focus moves to the new box); `find` button exact label "Schedule" and click it; wait 4 s. The list shows "1 more post" on the item when it worked.
Set `done:true` and push. New posts scheduled from now on: main text only plus a second post "3D version: <link>" (Add another post) - never the link in the first post.


## Reddit drafts (owner approved 19 Dec 2026)
Claude cannot open Reddit (Claude in Chrome blocks reddit.com; do NOT use other tools or scripts to reach it). So: write drafts into data/reddit/drafts.md (newest on top, ids R1, R2, ...), the owner pastes them by hand. Max 2 posts + 5 comments a day, 90/10 value-to-promo, no links early, facts only from our researched stories (same accuracy rules as X), never politics. When the owner reports "posted/skipped <id>" and later its upvotes/comments, append {id, subreddit, date, status, upvotes, comments} to data/state/reddit_log.json and every 15 days note which subreddits and topics did best and shift drafts toward them.
