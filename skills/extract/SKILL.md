---
name: extract
description: Find every chess game in a stream VOD and cut each one into its own video with no move missing; short games are joined until a video reaches about 20 minutes. Makes a thumbnail per video (facecam, board, big text). Use when someone wants the chess games, the individual games or "every game" cut out of a chess stream or VOD file.
when_to_use: 'Requests like: cut the games out of my chess stream, one video per game from this VOD, extract the chess games, make game videos and thumbnails from my stream.'
argument-hint: '<VOD file>'
# No blanket permission for commands: Claude Code asks before each one.
---

# Cut the chess games out of a stream VOD

The `chessvod` engine reads the board in the video, finds where each game starts and ends, and
cuts. You check its work, group and name the videos, and design the thumbnails.

The rule that matters most: **no move of a game may be missing.** When in doubt, keep a few
seconds more. Extra seconds are fine; a missing move is not.

Run every command from the folder the VOD is in. Results go to `chess-output/<VOD name>/`.

## 1. Check the setup (first time only)

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod doctor
```

If ffmpeg is missing, tell the user the install command it prints and stop.

## 2. Find the games

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod scan "<file>"
```

It reads the board at every keyframe (about every 2 seconds), which takes a few minutes for a long
VOD; tell the user it's working. Then it pins down each game's first and last move to a quarter
of a second. A game starts with the starting position; it ends when the starting position comes
back, pieces reappear (analysis, a popup) or the board is gone for good. Each cut runs from 6 s
before the first move to 15 s after the last (less if the next thing starts sooner).

It prints one line per game and saves `games.json` and a check picture per game in `checks/`.

## 3. Check every game

Look at each `checks/NN.jpg` with the Read tool. Left: the frame just before the first move. Right:
the frame just after the last move.

- Left must show the **starting position** (both sides on their back two ranks). If a move has
  already been played there, the cut starts too late.
- Right must show a **finished game**: the final position, often with a result banner or the
  next screen coming up. If the game is clearly still going on, the cut ends too early.
- A "game" that isn't one of the streamer's games (an analysis board, a puzzle, someone else's
  game on screen) doesn't belong in the list.

To fix one, edit `games.json`: each game's `cut` is `[start, end]` in seconds of the VOD. Move a
start earlier or an end later; never cut into the game. Remove games that aren't games. Tell
the user what you changed and why.

## 4. Plan the videos

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod plan "<file>"
```

A game of 15 minutes or more becomes a video of its own. Shorter games in a row are joined until
they reach 20 minutes. Short games that don't get there, before a long game or at the end of the
stream, are left out. Use `--short` and `--target` (minutes) if the user wants other limits.

Show the user the plan: video, which games, length, and what's left out.

## 5. Cut

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod cut "<file>"
```

Writes `videos/01.mp4`, `02.mp4`, ... and an `NN.txt` beside each, with chapters for videos of
several games. Cutting copies the streams: fast, no quality loss, and each cut starts at the
keyframe just before its start, so it can only begin a little earlier. `--reencode` cuts on the
exact frame instead (slower).

## 6. Thumbnails

For each video:

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod frames "<file>" <n>
```

Look at `videos/NN-frames.jpg`: up to six candidate frames, labelled A to F with their time. Pick
one where the board shows the game's key moment and the face is expressive. Then write the text:
two to five punchy words in the user's language, true to the game (the result, the blunder, the
mate, the comeback); optionally a second, yellow line with `--accent`.

```
uv run --project "${CLAUDE_PLUGIN_ROOT}" chessvod thumb "<file>" <n> --at <seconds> --text "..." --accent "..."
```

Look at `videos/NN-thumb.jpg`. The facecam sits left, the board right, the text above the facecam.
If the text is hard to read, the face is cut off or the board is unclear, pick another frame or
shorten the text and run it again.

## 7. Titles

Add a title and a short description at the top of each `NN.txt`, in the user's language, above
the chapters. Keep them honest to what happens in the games.

## 8. Hand it over

Show a short table: video, games, length, title, thumbnail text. Give the folder path. Offer
changes in plain terms ("swap the thumbnail of video 2", "split video 1", "leave out game 4"):
edit `games.json` or `videos.json` and run the step again; nothing is scanned twice unless the
user asks.
