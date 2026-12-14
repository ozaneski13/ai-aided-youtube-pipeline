# YouTube Data API v3: what the uploader relies on (read 2026-12-06)

Official pages re-read on 2026-12-06 before the uploader was written. None of them showed a "last updated" date.
Only facts the uploader uses are kept; each line says where it was read.

## videos.insert (developers.google.com/youtube/v3/docs/videos/insert)
- Upload: `POST https://youtube.googleapis.com/upload/youtube/v3/videos` with the media. A metadata-only request fails with 400.
- Resumable protocol (guides/using_resumable_upload_protocol): `POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=...`,
  headers `Content-Type: application/json; charset=UTF-8`, `X-Upload-Content-Length`, `X-Upload-Content-Type`; the `Location`
  header of the 200 answer is the session URI; `PUT` the bytes there; 201 on success; 500/502/503/504 are resumable;
  an expired session answers 404; chunks must be multiples of 256 KB.
- `part` is required; writable parts include `snippet` and `status`.
- Quota: 1 unit per call in its own "Video Uploads" bucket, default 100 uploads per day and 100 per minute per project.
- Scopes: any of `youtube`, `youtubepartner`, `youtube.force-ssl`, `youtube.upload`.
- Media: `video/*` or `application/octet-stream`, up to 256 GiB.
- `notifySubscribers`: default `true`.
- Defaults if omitted: title = `Slug` header or "unknown"; default category; **`status.privacyStatus` = `public`**.
- The page says nothing about Shorts.

## Video resource (docs/videos)
- `status.privacyStatus`: `public`, `unlisted`, `private`. Omitted on insert: `public`.
- `status.publishAt` (ISO 8601): only if the video is `private` and has never been published. A time in the past publishes at once.
- `status.containsSyntheticMedia` (boolean): settable on insert and update; echoed in write responses, not returned by `videos.list`.
- `status.selfDeclaredMadeForKids` (boolean): settable on insert and update.
- `status.embeddable`: true by default on upload.
- `snippet.title`: at most 100 characters, no `<` or `>`.
- `snippet.description`: at most 5,000 characters, no `<` or `>`.
- `snippet.tags[]`: total at most 500 characters counted with separators (a tag with spaces counts 2 more); tags over 100
  characters, single-character tags and duplicates are dropped silently.
- `snippet.defaultLanguage` (title/description language), `snippet.defaultAudioLanguage` (spoken language).

## playlistItems.insert (docs/playlistItems/insert)
- `POST https://youtube.googleapis.com/youtube/v3/playlistItems`, `part` must include `snippet`.
- Body: `snippet.playlistId`, `snippet.resourceId` = {`kind`: `youtube#video`, `videoId`}; `snippet.position` optional (manual sorting only).
- Quota: 50 units. Scopes: `youtube`, `youtubepartner`, `youtube.force-ssl` (**not** `youtube.upload`).

## thumbnails.set (docs/thumbnails/set)
- `POST https://youtube.googleapis.com/upload/youtube/v3/thumbnails/set?videoId=...`, empty body, the image is the media.
- `image/jpeg`, `image/png` or `application/octet-stream`; at most 50 MiB (2 MiB for the Movies category).
- Quota: 50 units.
- Works for Shorts, but only after `processingDetails.processingStatus` is `succeeded`, otherwise the cover "might not be applied".
- Whether the channel must be verified for custom thumbnails: not stated on the page.

## Quota (determine_quota_cost)
- Default: 100 `search.list`, 100 `videos.insert`, and 10,000 units per day for everything else.
- Reset at midnight Pacific Time.
- Costs used here: `videos.insert` 1 (own bucket), `playlistItems.insert` 50, `thumbnails.set` 50, `videos.update` 50,
  `videos.list` 1, `playlistItems.list` 1.

## Revision history entries that matter
- 2026-11-03: `thumbnails.set` accepts custom covers for Shorts after processing.
- 2026-11-02: videos from unverified API projects are no longer locked to private. Default privacy stays `public`;
  "certain uploads might default to private" by account settings.
- 2026-09-14: thumbnail size limit 2 MB to 50 MB.
- 2026-06-01: `videos.insert` moved to its own quota bucket.
- 2025-12-04: the quota calculator's cost of an upload went from about 1,600 units to about 100.

## What this means for one episode (my arithmetic)
- One upload: 1 unit in the upload bucket, plus 50 (cover) + 50 (playlist) + 50 (one `videos.update` to put the
  next-episode link into the previous episode's description) = 150 units in the 10,000 bucket.
- 3 episodes a day: 3 uploads of 100 and 450 units of 10,000. 9 a day (3 languages): 9 of 100 and 1,350 units.
- Every upload sends `private` + `publishAt` explicitly, because the default is public.

## Not verified here
- That an upload is recognised as a Short (the pages do not say how; the plan's first real test upload checks it).
- How long processing takes before the cover can be set.
- Whether `youtube.upload` alone is enough: it is not for playlists, so the uploader asks for `youtube.force-ssl`.
