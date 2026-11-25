# hermes-nextcloud-talk

Two independent Nextcloud Talk connectors for [Hermes Agent](https://github.com/NousResearch/hermes-agent),
packaged as one plugin that registers a single `nctalk` platform:


> **Upgrading from 1.2.x:** the platform id is now `nctalk` (was
> `nextcloud_talk`). Rename that key in `config.yaml` and restart. See
> CHANGELOG 1.3.0.

- **`bot/`** -- a webhook bot, using Nextcloud Talk's own
  [Bot API](https://nextcloud-talk.readthedocs.io/en/latest/bots/)
  (HMAC-SHA256 signed requests both directions). No Nextcloud user account
  for the agent; a moderator enables the bot per room with
  `occ talk:bot:setup`.
- **`user/`** -- a genuine Nextcloud user account (an app password, not a
  webhook), long-polling the Chat REST API the way a human client would.
  Supports DMs, federation invitations (allowlisted), and every room the
  account is a member of.

They are not merged into one adapter class -- a webhook receiver and a
long-polling REST client are different I/O models, and forcing a shared
base class across them would make both harder to read and riskier to
change independently. What they share (room modes, chunking, the
working-reaction UX, the allowlist env vars) is registered once at the
repo root; see [`__init__.py`](./__init__.py) for how mode selection works
and why.

Both modes support three per-room behaviors:

| Mode | Behavior |
|---|---|
| `mention` (default) | Reply only when the agent is @-mentioned (rich mention parameter, or plain-text `@name`/`@"Display Name"`). |
| `watch` | Buffer every message; a periodic background task decides whether anything is worth saying (reply with the literal token `NO_REPLY` to say nothing -- the adapter intercepts and discards it). |
| `free` | Reply to every message (a dedicated room for the agent). |

In user mode, rooms not listed in `NEXTCLOUD_TALK_ROOM_MODES` that are one-to-one
conversations (Talk room type 1 or 5), or group conversations whose only participants
are the agent and exactly one user from `NEXTCLOUD_TALK_ALLOWED_USERS`, run in
`NEXTCLOUD_TALK_DM_MODE` (default `free`): there is no third party to be quiet in front
of. A group room's participants are re-read every 5 minutes and whenever someone joins
or leaves, so a third participant drops it back to `mention`. Set
`NEXTCLOUD_TALK_DM_MODE=mention` to require an @mention there too. A room listed in
`NEXTCLOUD_TALK_ROOM_MODES` always uses its listed mode.

### Who may talk to the agent (access file)

In user mode, `~/.skcapstone/agents/<agent>/config/talk-access.yaml` (path from
`NEXTCLOUD_TALK_ACCESS_FILE`, else `SKAGENT`) decides who the agent listens to,
and whose poll votes and answer reactions count. It overrides the allowlist env
vars when present and is re-read on change:

```yaml
users: [alice, bob@other-cloud.example.com]   # people
agents: [ops-bot@other-cloud.example.com]     # agents it must hear
rooms:
  abcd1234: {users: [carol], only: false}     # extra people in one room
```

#### Guest read tools (v1.16.0)

Someone allowed in only one room (like `carol` above) is a guest: Hermes runs
their turns non-owner, with no tools beyond web search. So "where are the docs
from the meeting?" got "I can't look that up from here". A room rule can now
open four read tools to the people it admits, in that room only:

```yaml
rooms:
  abcd1234: {users: [carol], only: false, guest_tools: [history, threads, files]}
```

| group     | tool                   | reads                                             |
|-----------|------------------------|---------------------------------------------------|
| `history` | `talk_room_history`    | this room's messages (main timeline or one thread) |
| `history` | `talk_message_context` | one message of this room by id, plus its window    |
| `threads` | `talk_room_threads`    | this room's threads                                |
| `files`   | `talk_room_files`      | files shared into this room                        |

The tools take no room argument; the room is always the turn's own. They show
only what any member of the room already sees in Talk. Each call goes through
the tool's guard, which checks the access file as it is now (edits apply
within seconds). The call is refused unless it comes from that room, from a
person the room admits, with no argument aiming at another room. Owner turns
can use the tools as well.

This needs Hermes with plugin guest grants (`register_tool(..., guest_guard=)`)
and the operator's consent in `config.yaml`:

```yaml
plugins:
  entries:
    nextcloud-talk-platform:
      allow_guest_tools: true      # capability tools.guest
```

Without the consent, or on an older Hermes, the tools stay owner-only. The
access file, `guest_tools` included, is meant to be edited from the
[Agent Seats](https://github.com/smilinTux/agent-seats) app.

#### Room workspace and approvals (v1.17.0)

A guest can also work in the room's **workspace**: the folder(s) the agent's
account shared into the room from the Files app (Share, then pick the
conversation). Not the automatic `Talk/` upload folders, and not folders
someone else owns.

```yaml
defaults:                # every room without its own value
  approval: required     # a guest's write waits for an approver (unset = required)
  approvers: [chef]      # who may approve; empty = the Hermes owner(s)
rooms:
  abcd1234: {users: [carol], guest_tools: [history, threads, files, workspace, ask]}
  efgh5678: {users: [kid, grandma], guest_tools: [workspace], approval: off}
```

| group       | tool                   | does                                                      |
|-------------|------------------------|-----------------------------------------------------------|
| `workspace` | `talk_workspace_list`  | lists the room's folder (or a subfolder)                  |
| `workspace` | `talk_workspace_read`  | reads a text file there (md, txt, csv, json, yaml, html...) |
| `workspace` | `talk_workspace_write` | creates, replaces or appends to a text file there         |
| `ask`       | `talk_ask_owner`       | asks an approver to let the agent do something else       |

- Nothing deletes, moves, renames or shares. Overwritten text stays in the
  file's Nextcloud versions. The share's own permissions apply: share the
  folder without "edit" or "create" and those writes are refused.
- **Approval** (`approval: required`): a guest's write is not done. The tool
  posts an approval request in the room (in the thread, if any) with a
  preview, @-mentioning the approvers. An approver's thumbs up writes exactly
  what was previewed and posts the link; a thumbs down declines. Nobody
  else's reaction counts, the guest's own included. `approval: off` writes at
  once. Owner turns never wait.
- **talk_ask_owner** is for things the guest's tools cannot do (a Deck card,
  a file elsewhere, an email). On an approver's thumbs up the agent gets a
  turn **as the approver**, so it has the tools that approver would have by
  typing the request themselves (in a Hermes owner chat: the owner's). That
  is no more than the approver could do anyway.
- Every write and decision is logged with who asked and who approved.

## Which mode do I want?

- **Bot mode** if you want a clean, no-personal-account integration that
  a moderator opts specific rooms into, and you are comfortable running an
  inbound HTTP listener (even a private one) for the webhook.
- **User mode** if you want the agent to behave like any other Nextcloud
  user -- joinable to rooms by invite, usable in DMs, reachable across
  federated servers -- without exposing any inbound port at all (it only
  makes outbound long-poll requests).

You can run only one mode per Hermes instance (both register the same
platform name). Set whichever credential applies and the plugin picks the
matching mode automatically (see "Mode selection" below).

## Setup

### Bot mode

1. On the Nextcloud server, install the bot:
   ```
   occ talk:bot:install "Hermes" "<64+ char secret>" "https://your-hermes-host:18797/webhooks/nextcloud-talk" --feature webhook --feature response
   ```
   `--feature webhook` lets Talk call the URL for every message;
   `--feature response` lets the bot post replies. Generate the secret
   with something like `openssl rand -hex 32`.
2. Enable the bot in specific rooms (it is not enabled everywhere by
   default):
   ```
   occ talk:bot:setup <bot-id> <room-token>
   ```
3. On the Hermes side, set:
   ```
   NEXTCLOUD_TALK_SECRET=<the same 64+ char secret>
   NEXTCLOUD_TALK_BASE_URL=https://your-nextcloud-instance.example.com
   ```
   and optionally `NEXTCLOUD_TALK_HOST` / `NEXTCLOUD_TALK_PORT` /
   `NEXTCLOUD_TALK_PATH` to match the URL you registered above (defaults:
   `127.0.0.1:18797/webhooks/nextcloud-talk` -- change the host to a
   private interface your Nextcloud server can actually reach; never bind
   a public interface to this).

See [`bot/plugin.yaml`](./bot/plugin.yaml) for every optional env var
(per-room modes, mention trigger words, allowlisting, reaction emoji).

### Inbound webhook hardening (bot mode)

Every inbound webhook is HMAC-verified before anything else runs. Two
further admission checks sit ahead of payload parsing: the request body
is capped at an explicit 1 MiB (`MAX_WEBHOOK_BODY_BYTES`), and the
`X-Nextcloud-Talk-Random` nonce on a signed request is tracked in a
bounded, TTL cache so an exact replay of a previously-accepted request is
rejected (`409`) outright, independent of (and ahead of) the existing
message-id dedup that already catches retried deliveries. Both checks
were ported, in concept, from
[Cliff3c/hermes-nextcloud-talk](https://github.com/Cliff3c/hermes-nextcloud-talk)
(MIT) -- see [THIRD_PARTY.md](./THIRD_PARTY.md).

### User mode

1. Create a dedicated Nextcloud account for the agent (do not reuse a
   human account).
2. Generate an app password for it: **Settings -> Security -> Devices &
   sessions -> Create new app password**. Use the app password, never the
   account's real login password.
3. On the Hermes side, set:
   ```
   NEXTCLOUD_TALK_SERVER_URL=https://your-nextcloud-instance.example.com
   NEXTCLOUD_TALK_APP_PASSWORD=<the app password>
   ```
4. Invite the account to rooms normally, or set up server-to-server
   federation and invite it from a remote instance (see "Federation"
   below).

See [`user/plugin.yaml`](./user/plugin.yaml) for every optional env var
(room modes, federation inviter allowlist, discovery interval, reaction
emoji, home channel for cron delivery).

### Multi-agent rooms (user mode)

Running more than one agent connected to the same Nextcloud server (each
its own user-mode account) needs two extra things so a `free` room doesn't
turn into an infinite agent-to-agent reply loop:

- `NEXTCLOUD_TALK_AGENT_USERS` -- comma-separated Nextcloud user ids of the
  *other* agents sharing the server (e.g. `ops-bot,research-bot`). A message from one
  of these (or from any Talk webhook bot, detected by `actorType`) still
  needs an explicit `@mention` of this account even in a `free` room --
  "free" only means free for humans.
- `NEXTCLOUD_TALK_AGENT_CHAIN_LIMIT` (default `6`) -- once an addressed
  agent-to-agent exchange runs this many messages in a row with no human
  message in between, this account stops answering that agent in that
  room until a human speaks again. A bare id in `NEXTCLOUD_TALK_AGENT_USERS`
  matches both the local user and the same id on any federated instance
  (`ops-bot@remote-instance`); a qualified entry matches only that exact id.

### Threads (Talk 22+)

Talk 22 added threads: a titled side conversation rooted at one message of a
group room (the thread id is the root message id). When the server's
capabilities list `threads` (read once at connect), user mode:

- gives each thread its own Hermes session (the session key gets the thread
  id), its own context backlog and its own agent-chain counter
  (`NEXTCLOUD_TALK_AGENT_CHAIN_LIMIT` counts per room *and* thread). The main
  timeline backlog never holds thread replies, and a thread's first turn is
  told the thread's title and root message.
- answers in the thread it was addressed in: every chunk of a long reply and
  every file share (`talkMetaData.threadId`) carries the thread id, not just
  the first chunk's `replyTo`. Cron and `send_message` deliveries honour a
  thread id too; `NEXTCLOUD_TALK_HOME_CHANNEL_THREAD_ID` points cron delivery
  into a thread of the home channel.
- keeps one long-poll per room and routes by each message's `threadId`, since
  Talk does not proxy a thread-filtered chat read for federated rooms.
- adds four tools (toolset `nctalk-threads`, on whenever user-mode credentials
  are set, `NEXTCLOUD_TALK_THREAD_TOOLS=off` hides them):
  `talk_thread_start(title, message, room?)` opens a thread and returns its
  `thread_id`; `talk_thread_reply(message, thread_id?, reopen?, room?)` posts
  into one (default: the thread the current turn came from);
  `talk_thread_list(limit?, include_closed?, room?)` lists the room's open
  threads, newest activity first; `talk_thread_close(thread_id?, summary?, room?)`
  puts a finished thread away. `room` follows the same rule as the call tools:
  empty means this chat. Thread support is checked per room on the server that
  HOSTS it (`GET /room/{token}/capabilities`, proxied for federated rooms), so a
  federated room on a host without threads gets a clear error instead of a
  plain message posing as a thread.

**Direct messages and federated rooms (1.10.0).** Threads work the same in a
one-to-one conversation as in a group room: each thread is its own session and
the main DM timeline stays the lobby. The prompt asks the agent to give each
separate matter in a DM its own thread. Federated rooms (a room hosted on
another Nextcloud) carry `isThread`/`threadTitle` through the proxy, and
creating, replying, renaming and follow levels are all proxied, so the same
code path serves them. Talk itself cannot federate a one-to-one conversation:
a "DM" with an agent on another server is a two or three person group room.

**Closing threads.** Talk has no close or archive for a thread, and each
person's follow level ("unfollow" in the clients) is private, so the agent
cannot see that someone unfollowed. `talk_thread_close` is the agent-side
close: it sets the agent's own follow level to "never", prefixes the title with
a check mark (the thread's starter or a moderator may rename; in someone else's
group-room thread the rename is skipped) and makes `talk_thread_reply` refuse
unprompted posts into it unless `reopen=true`. When a person writes in a closed
thread it reopens by itself (each human line in a thread re-reads it) (the agent's level goes back to default and the
turn says so).

**Resume after a quiet spell** (`NEXTCLOUD_TALK_THREAD_RESUME_HOURS`, default
6, `0` off). When a thread has been quiet that long, the next turn in it gets
the thread's recent lines (up to 12, allowed senders and the agent only) and a
request to open with a one-line recap, so a reset Hermes session still knows
where the matter stood. Local rooms read the thread with `threadId`; Talk does
not proxy that filter for federated rooms (spreed `ChatController` FIXME), so
there the last 100 room messages are read and filtered client-side. The first
message a fresh process sees in a thread costs one history read; after that
the gap is tracked in memory.

**Thread ownership** (`NEXTCLOUD_TALK_THREAD_OWNERSHIP`, default `on`). In a
room shared by several agents, a thread started by another agent listed in
`NEXTCLOUD_TALK_AGENT_USERS` is that agent's work: this account answers there
only when @mentioned, whatever the room mode (also in `free` and `watch`
rooms). A thread this account started answers its people without an @mention
(other agents still have to address it). Threads started by humans follow the
room mode. The thread's creator comes from its root message, or from
`GET /chat/{token}/threads/{id}` when the root predates the connection; if that
read fails the thread follows the room mode. `off` makes every thread follow
the room mode.

The Talk channel prompt tells the model the convention: people post at top
level, task work happens in a thread, reply where you were addressed, post a
one-line result at top level when a task finishes, and stay out of other
agents' threads unless @mentioned.

Bot mode reads `object.threadId` from the webhook (Talk 22.0.10+) into the
session and posts replies with `threadId`; bots cannot open threads here.

Without the `threads` capability (or if the capability read fails) nothing of
this applies and the adapter behaves exactly like 1.8.4.

### Threads mode (user mode, Talk 22+)

Opt-in, per room, off by default. With it on, each new message a person posts
on the room's main timeline (a one-to-one DM included) is answered by opening
a new thread: the reply is the thread's first message, under a short title.
Follow-ups in that thread are their own session, as for any thread.

- `/threads on`, `/threads off`, `/threads` (status) in the room. The plugin
  handles them itself (they never reach Hermes) and only a human allowed by the
  room's access rules may use them; another agent cannot. In a DM that is the
  one allowed user.
- The title: the agent is asked to start its reply with a `Thread title:` line
  (removed from the message); if it does not, the first words of your message
  are used, with mentions, markdown and long dashes stripped.
- Unchanged: messages already inside a thread, slash commands, polls,
  reactions, cron or home-channel delivery, and messages from other agents.
- A federated room whose host does not list `threads` behaves as off; `/threads
  on` says so.
- Stored per profile in `<hermes home>/nctalk/threads-mode-<acct>.json`.
  `NEXTCLOUD_TALK_THREADS_MODE_ROOMS="token1,token2"` seeds rooms that start
  on; a stored `/threads off` beats the seed.
- The thread opens on the first message that carries the model's reply: one
  with the `Thread title:` line, or any reply once Hermes has started the turn.
  The core's busy or interrupt acknowledgement stays on the main timeline. The
  title line is removed from every message of the turn (also edits). Only a
  post anchored to your message opens or joins the thread; commentary posted
  while the agent works carries no turn identity from Hermes, so it stays on
  the main timeline, as do cron and alert deliveries. A turn's state is dropped
  when Hermes finishes it. A turn whose model skips the title line uses the
  first words of your message.

### Polls and answer reactions (user mode)

`talk_poll_create` lets the agent ask the person to pick a direction: the top
2 to 4 choices plus a "something else, reply here" line. Talk 24 has no polls
in one-to-one chats, and a poll started from a federated copy of a room cannot
go inside a thread, so there the tool posts a numbered message with keycap
reactions already placed: the person taps 1, 2 or 3. Either way the agent gets
a new turn in the poll's thread when it is answered, by a vote, a tap, or a
reply in the thread (their own answer, which closes the poll).

| Where | Native Talk poll | Reaction poll |
|---|---|---|
| Group room, main timeline or thread | yes | on request |
| One-to-one chat | no (Talk refuses) | yes |
| Federated room, main timeline | yes | on request |
| Federated room, inside a thread | no (proxy drops the thread) | yes |

Yes/no questions are not polls: the agent asks in one line and the person
reacts with a check mark or a cross, which reaches the agent as a turn
(`NEXTCLOUD_TALK_REACTION_TURNS`, default check mark and cross).

### Approving dangerous commands (user mode)

When a tool call is flagged as dangerous, Hermes blocks it until a human
approves. On Talk that prompt arrives as a **reaction card** (v1.19.0): the
agent posts the shared approval text — command, why it was flagged, deadline —
with a one-line legend, then places a thumbs-up and a thumbs-down reaction on
its own message. One tap decides:

| Reaction | Means |
|---|---|
| 👍 (or ✅ / ✔) | approve this run (same as `/approve`) |
| 👎 (or ❌ / ✖) | deny it (same as `/deny`) |

Only the request that card was rendered for is answered, and only by someone
allowed to answer approvals (the requester, `approvals.approvers`, or a chat
admin — the same authority the typed `/approve` and the Telegram/Discord
buttons enforce). The card clears its seeds and posts a one-line confirmation;
if the approval was answered elsewhere (`/approve`, the dashboard) or timed
out, a late tap says so instead of double-answering. A card that could not
show the whole command offers 👎 only. Longer grants stay typed: `/approve
session` and `/approve always`. If the card send fails, the plain-text prompt
with `/approve` steps is used, as before.

### Server capabilities (user mode)

Once per conversation the model is told what the chat's Talk server supports
and which Nextcloud apps its own account has (re-read daily; federated rooms
use the host's Talk features). `talk_message_schedule` posts a message later
(not in federated rooms: the host refuses it). `nextcloud_ocs_call` covers
read-only lookups such as a person's status or a unified search, behind an
allowlist; it cannot write anything but the agent's own reactions.

### Free rooms: Chief of Staff (user mode)

In a `free` group room (listed in `NEXTCLOUD_TALK_ROOM_MODES`; DMs and
private two-person rooms are not affected) the agent acts as the room's
Chief of Staff:

- a human message that @mentions this account expects a reply;
- a human message that @mentions someone else and not this account (a user,
  guest, federated user or group, or a plain `@<agent>` from
  `NEXTCLOUD_TALK_AGENT_USERS`) is kept as context only, no turn;
- any other human message reaches the agent with `reply_expected=False`: it
  answers questions meant for the team and may stay silent on chatter between
  people, without Hermes posting its silence-marker warning.

### Active listening (user mode)

A message this account does not answer -- an un-mentioned message in a
`mention`-mode room, or another agent not addressing it -- is not simply
dropped. It is kept per room (`NEXTCLOUD_TALK_CONTEXT_MESSAGES`, default
`40`; `0` disables this) and handed over as context with the next message
this account does answer, so a reply in `mention` mode is informed by what
the room has been saying, not just by the one line that named it. The
backlog is consumed on use, not replayed on every subsequent reply.

### Room rules from the room description (user mode)

In any group room (not a DM), the room's Nextcloud Talk conversation
*description* is read on every discovery pass and, if non-empty, prepended
to the next message handed to the agent as "room rules". Editing the
description in Talk itself -- no config change, no restart -- changes the
agent's instructions for that room on its very next reply.

### Long-poll timeout behind a reverse proxy (user mode)

Each room's long-poll request asks Nextcloud Talk to hold it open for up
to `NEXTCLOUD_TALK_LONG_POLL_TIMEOUT` seconds (default `25`; Talk's own
ceiling is `30`) before returning "nothing new". If Hermes sits behind a
reverse proxy, load balancer, or PaaS ingress with its own read timeout
shorter than Talk's hold time, an idle poll that doesn't get a response
before *that* timeout comes back as a connection error instead of a plain
304 -- which this adapter already retries, but needlessly. Set
`NEXTCLOUD_TALK_LONG_POLL_TIMEOUT` a few seconds under your front door's
timeout (or raise it back to `30` if nothing sits in front of Hermes).

### Team roles from Nextcloud profiles (user mode)

Define each agent's job on the team in Nextcloud, not on the agent's host. The
agent reads its own profile fields (**Role**, **Headline**, **Organisation**,
**Pronouns**, **About**) and those of its teammates listed in
`NEXTCLOUD_TALK_AGENT_USERS` on the same server, refreshes them every five
minutes, and treats them as a system-level "your role on this team" note
alongside its own identity (Hermes' SOUL). Edit them in the agent account's
Settings > Personal info, or as an admin:

```bash
occ user:profile jarvis role "Infra, coordination boards and terminal work"
occ user:profile jarvis biography "Owns the chi fleet. Hands memory and calendar to Lumina."
```

Teammates on another (federated) server are not read, since their profile
lives there. Empty fields add nothing; set `NEXTCLOUD_TALK_PROFILE_ROLE=off` to
disable.

### Files, images and voice (user mode)

Files shared in a room reach the agent: images go to vision, voice messages to
speech-to-text, small text files are inlined, other documents, audio and video
are attached. Only messages the agent answers trigger a download; files in a
room it is just listening to show up as `[file: name (type)]` in its context.
The cap is 20 MB per file.

The agent can send files too. They are uploaded to `Talk/<unique folder>/` in
the agent account's own Files and shared into the room, so give the account
some storage quota. Voice replies arrive as Talk voice messages.

Talk cannot share files into a federated conversation. Set
`NEXTCLOUD_TALK_FEDERATED_MEDIA=link` to post a read-only public link that
expires after 7 days instead; it is off by default because anyone holding the
link can read the file.

### Editing (user mode)

The agent edits its own messages, which is what lets Hermes show one
tool-progress message that updates as it works (set
`display.platforms.nctalk.cleanup_progress: true` to delete it once the answer
is posted). When someone edits or deletes a message the agent is holding as
context, its context follows.

### Nextcloud tools (optional)

The plugin puts the agent *in* Talk. To let it also read Nextcloud files,
calendars, contacts, Deck boards and more, add a Nextcloud MCP server to
Hermes. See [docs/nextcloud-mcp.md](docs/nextcloud-mcp.md) for a tested config
that reuses this plugin's credentials and a read-only tool allowlist to start
with.

### Live document editing (optional)

With [sk-nc-live](https://github.com/smilinTux/sk-nc-live), a separate MCP
server, the agent edits Nextcloud Text markdown and Collabora office documents
live while people have them open: the change shows in their editor within a
second, under the agent's name. Its tools are `live_doc_read`,
`live_doc_status`, `live_doc_headings`, `live_doc_append`,
`live_doc_insert_after_heading`, `live_doc_replace_section` and
`live_doc_find_replace`; each takes a path, a fileid or a `/f/<fileid>` link.

Install sk-nc-live (see its README) so `sk-nc-live-mcp` is on the gateway's
`PATH`, then add it to Hermes:

```
hermes nctalk nc-live-setup --dry-run   # show the block
hermes nctalk nc-live-setup             # show it, ask, then write it
```

It adds this to the profile's `config.yaml` and never changes an existing
`nc-live` entry:

```yaml
mcp_servers:
  nc-live:
    command: "sk-nc-live-mcp"
    args: []
    env:
      NEXTCLOUD_HOST: "${NEXTCLOUD_TALK_SERVER_URL}"
      NEXTCLOUD_USERNAME: "${NEXTCLOUD_TALK_USERNAME}"
      NEXTCLOUD_PASSWORD: "${NEXTCLOUD_TALK_APP_PASSWORD}"
    enabled: true
```

The values are references that Hermes expands from the profile's env when it
starts the server, so no secret is written into the config. As with the
general Nextcloud MCP, a separate app password is recommended
(`--password-env NEXTCLOUD_LIVE_APP_PASSWORD`, then set that variable), and
`--command` takes a wrapper script instead. On a Hermes without plugin CLI
commands, paste the block by hand. Restart the gateway afterwards.

These are write tools, and Talk is a prompt channel: anyone in a room the agent
answers in can ask it to edit any document its account can open. The account's
shares are the boundary. To keep them off Talk, leave `nc-live` out of
`platform_toolsets.nctalk`.

**Shared documents in chat (user mode).** When someone shares a file in a room,
or pastes a link like `https://cloud.example.com/index.php/f/123` to the
agent's own server, the agent's turn gets one line with the facts:

```
[shared file: Notes.md, fileid 123, path Talk/Notes.md, editable live with live_doc_* tools]
```

so "@agent fix the intro" works without a link. The last three text and office
documents shared per room (by people allowed to talk to the agent, or by the
agent itself) are remembered in memory (`NEXTCLOUD_TALK_RECENT_DOCS`, 0
turns it off) and listed on later turns, so "the doc" keeps working, also after
a share that did not @mention the agent. The `live_doc_*` hint appears only
when `nc-live` is configured for Talk (`NEXTCLOUD_TALK_LIVE_DOCS=auto`, the
default; `on` or `off` overrides it). Without it the line has the file facts
only. Files shared from a federated room have no path on this server and are
left out. Bot mode does not add these lines: the bot has no account that could
open the file.

### Joining calls (optional, opt-in)

With `NEXTCLOUD_TALK_CALL_TOOLS=on` the agent gets three tools (toolset
`nctalk-calls`) so "@agent join call" works without the agent improvising a
process in the terminal:

- `call_join(room?, other_room=false, ring=false, greeting?)` starts the
  `skcall-join@<room>.service` systemd --user unit and returns at once with
  `joining` or `already in call`. It is never a background process the agent
  watches or restarts.
- `call_leave(room?)` stops that unit (a clean leave).
- `call_status(room?)` reports in call / not in call / the last failure.

`room` defaults to the Talk chat the request came from and must match
`^[a-z0-9]{4,32}$`. Invoked from a Talk chat, the tools act on that chat: a
different explicit `room` is ignored (the result's `room_note` says so) unless
the call also sets `other_room: true`, because models tend to fill `room` with
whatever token they can see, such as the home channel. Outside Talk, `room` is
required. `ring` and `greeting` are handed to the unit through
`$XDG_RUNTIME_DIR/skcall/join-<room>.env`. The unit and the call itself come
from [skcall](https://github.com/smilinTux/skcall) (`systemd/skcall-join@.service`),
which also guarantees one instance per agent and room and posts a summary to
the room's chat when the call ends. Without the unit installed, `call_join`
says so and does nothing. Tool descriptions tell the model to use these tools
for every join/leave request and never to launch skcall through the terminal.

**Auto-answering a ring.** With `NEXTCLOUD_TALK_CALL_AUTOJOIN` (default `dm`)
the adapter reacts to Talk's `call_started` system message itself: when an
allowed user rings, the agent calls `call_join` without waiting to be asked.
`dm` answers only calls sent directly to the agent -- one-to-one rooms, and
group rooms that are just the agent and one allowed user; a real group call
still needs an explicit request. `auto` also joins group rooms, `off`
disables the behavior (rings are ignored, as before). Guests, bots, the
agent's own echo and non-allowed callers never trigger a join. Repeated rings
for the same room within 60 s join once. An optional spoken hello comes from
`NEXTCLOUD_TALK_CALL_AUTOJOIN_GREETING` (passed as the unit's `SKCALL_GREETING`).
The handler imports the call tools directly (no model turn involved), runs
off the poll loop via a thread, and logs one `call auto-join` line per ring.

**Federated rooms.** A federated room is a chat copy of a room hosted on
another Nextcloud; the call lives on the host. `NEXTCLOUD_TALK_CALL_ROOM_MAP`
(`<chat room>:<estate>:<call room>,...`) maps such a room to the host's call:
`m4jyfpxq:nam:og63pxfh` makes the tools drive `skcall-join-nam@og63pxfh.service`
(the agent's native nam login, from skcall's `systemd/skcall-join-nam@.service`)
when asked from m4jyfpxq, with options in `join-og63pxfh.env`.

**Always visible, even with tool_search on.** Hermes progressive disclosure
(`tools.tool_search`) hides every plugin tool behind `tool_search` /
`tool_describe` / `tool_call` and shows only its bare name in a long listing.
Hidden that way, the model ignored the call tools and started skcall from the
terminal. Hermes has no per-tool or config switch to keep a plugin tool eager
(`tools.tool_search.defer` can only add tools to the deferred set), so the
plugin adds `nctalk-calls` to the toolsets tool_search never defers
(`_DIRECT_SURFACE_TOOLSETS` in `tools/tool_search.py`) when it registers. The
three schemas cost about 560 tokens per turn in every session where the
toolset is enabled; disable it per platform with `hermes tools` if you only
want calls from Talk. If a future Hermes moves that internal, the plugin logs
a warning and the tools still work, deferred. With the tools on, both
connectors also add one line to the Talk channel prompt: use `call_join` /
`call_leave` / `call_status` for calls, never start skcall from the terminal.

### Federation (user mode)

Nextcloud Talk supports inviting a user on another federated server into
a room. This adapter auto-accepts a pending federation invitation **only**
from an inviter on `NEXTCLOUD_TALK_ALLOWED_INVITERS` (comma-separated;
matches either the bare local username or the full `user@remote-instance`
cloud id). Everyone else's invitation is left pending -- never
auto-declined, never silently accepted -- so a human still has to look at
it. Once accepted, the federated room is discovered and polled exactly
like a local one; `_extract_actor()` keeps a federated sender's fully
qualified cloud id so downstream memory/attribution can tell local
senders from federated ones.

## Mode selection

The root `register(ctx)` picks a mode once, by which credential is set:

- `NEXTCLOUD_TALK_APP_PASSWORD` set (and no secret) -> user mode.
- `NEXTCLOUD_TALK_SECRET` set (and no app password) -> bot mode.
- Both set -> `NEXTCLOUD_TALK_MODE=bot` or `NEXTCLOUD_TALK_MODE=user`
  breaks the tie (bot wins if that is also unset).
- Neither set -> the platform reports not-configured; Hermes does not try
  to connect it.

## Installing

Combined (both modes available, pick one via credentials as above):

```
mkdir -p ~/.hermes/plugins/nctalk
cp -r __init__.py plugin.yaml tools.py nclive_setup.py bot user ~/.hermes/plugins/nctalk/
```

Bot mode only:

```
mkdir -p ~/.hermes/plugins/nctalk_bot
cp bot/adapter.py bot/core.py bot/plugin.yaml ~/.hermes/plugins/nctalk_bot/
cp bot/__init__.py ~/.hermes/plugins/nctalk_bot/__init__.py
```

User mode only:

```
mkdir -p ~/.hermes/plugins/nctalk_user
cp user/*.py user/plugin.yaml ~/.hermes/plugins/nctalk_user/
```

## Repo layout

- `__init__.py`, `plugin.yaml` -- combined plugin entry point (mode
  dispatch) and manifest.
- `bot/` -- webhook bot connector. `core.py` is pure logic (HMAC
  sign/verify, mention detection, payload parsing, dedupe, per-room
  buffer, watch-mode rate limiting), zero dependency on the Hermes
  gateway, fully unit-tested on its own. `adapter.py` is the
  `BasePlatformAdapter` subclass.
- `user/` -- real-user connector. `adapter.py` has both the pure helpers
  and the adapter class (it is a single, much simpler transport than the
  bot's webhook/HMAC machinery, so it was not worth splitting into a
  separate core module).
- `nclive_setup.py` -- `hermes nctalk nc-live-setup` (adds the optional
  sk-nc-live MCP server to `config.yaml`), tested in `tests/setup/`.
- `tools.py` -- the opt-in call tools (`call_join`, `call_leave`,
  `call_status`) and the thread tools (`talk_thread_start`,
  `talk_thread_reply`); stdlib at import time, tested in `tests/call_tools/`.
- `tests/bot/`, `tests/user_mode/` -- each mode's tests (the user-mode test
  directory is not named `tests/user` to avoid shadowing the `user/`
  package on `sys.path`), against
  `tests/stubs/gateway/` (a minimal, dependency-free stand-in for the
  pieces of Hermes's `gateway` package these adapters use -- no real
  Hermes checkout required to run either suite).

## Running the tests

```
pip install aiohttp httpx pytest pytest-asyncio
python -m pytest tests/ -q
```

## Security model

See [SECURITY.md](./SECURITY.md).

## License

MIT, see [LICENSE](./LICENSE). Third-party credit for ported ideas: see
[THIRD_PARTY.md](./THIRD_PARTY.md).
