---
name: post-news
description: Post today's researched news item (3D video + text) to the user's X account from their own signed-in Chrome, picking by what is trending. Use when the user says post, post to X, post the news, or opens a session to publish.
---

# Post news to X (user's Chrome, no automation of logins)

Account: x.com/Shubk27065. The user stays signed in; never type passwords or codes. Max 2 posts/day, at least 8 h apart,
best US times 10:30 AM ET and 6:30 PM ET. Check `data/state/news_queue.json` for items posted today first.

1. **Pick what is trending.** Open `https://x.com/explore/tabs/trending` (and News tab) in Chrome, read the topics. From the queue
   (`status: ready`, newest day) choose the item closest to a live trend. Nothing fits, or the item is weak (vendor/promo paper,
   no concrete numbers)? Mark it `skipped`, tell the user, and run `.venv/bin/python src/news.py` logic in the next workflow instead
   of posting filler. Research quality is the product: one strong post beats two weak ones.
2. **Text.** Use `x_text` from the queue; improve it only with facts from `page.facts` (never new numbers). Append
   ` 3D version: https://easyproteinkitchen.online/n/<id>/` (check that the URL returns 200). Keep under 280 chars (link counts 23).
3. **Video.** `~/Library/Application Support/EasySocial/video/<id>.mp4` (render with `scripts/mac_social.py`'s `render_video(item)` if
   missing; needs the live page). The file_upload tool limit is 10 MB, so compress first:
   `ffmpeg -y -i in.mp4 -vf scale=720:-2 -c:v libx264 -crf 30 -pix_fmt yuv420p -movflags +faststart out.mp4` into the scratchpad.
4. **Compose on `https://x.com/home`** (the inline box at the top; `/compose/post` opens a second empty dialog). `find` the
   "What's happening?" textbox and the file input, click the textbox, type, `file_upload` the video, wait ~5 s, screenshot.
   Counter must not be red. Click Post (screenshot coordinates are 0.6 scale: divide by 0.6).
5. **Verify** on `https://x.com/Shubk27065` (post at top, "5s"). Set the item `status: posted`, `posted_local`, `posted_via: chrome`,
   commit and push `data/state/news_queue.json`. Close any tab you opened.
6. Tell the user what went out, the link, and when the next post is allowed.
